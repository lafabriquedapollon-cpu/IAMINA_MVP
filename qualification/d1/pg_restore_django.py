"""Qualification only: restore the actual migrated IAMINA schema in a disposable CI service.

No clinical data, HTTP server, external database, production credentials or admission.
The earlier independent two-table restore proof remains unchanged.
"""
import difflib
import hashlib
import ipaddress
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

import psycopg2
from psycopg2 import sql

from pg_restore_fixture import normalize_schema, destination_guard, require

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
SOURCE = "iamina_restore_source"
DEST = "iamina_restore_target"
OWNER = "fixture_admin"
PASSWORD = "fixture-ci-only"
BIN = Path("/usr/lib/postgresql/16/bin")
SYSTEM_SCHEMAS = "n.nspname <> 'information_schema' AND n.nspname NOT LIKE 'pg_%'"
TABLES = f"SELECT n.nspname,c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE {SYSTEM_SCHEMAS} AND c.relkind IN ('r','p') ORDER BY 1,2"
SEQUENCES = f"SELECT n.nspname,c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE {SYSTEM_SCHEMAS} AND c.relkind='S' ORDER BY 1,2"
RELATIONS = f"SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE {SYSTEM_SCHEMAS} AND c.relkind IN ('r','p','S','v','m','f')"


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def json_digest(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")))


# PostgreSQL deparses a cast of an array of unbounded varchar literals
# differently after round-trip. Canonicalize only the exact observed
# grammar, on the twelve named objects; preserve every literal and all
# surrounding SQL. Every other character of the DDL remains significant.
ROUNDTRIP_OBJECTS = frozenset(["core_d1_session_scope_valid","core_d1_inventory_negative_only","d1_wa_ceremony_purpose_valid","core_d3_intent_known_feature","after_visit_anchor_source_safe","after_visit_fact_kind_safe","comp_review_snapshot_density_safe","comp_review_snapshot_status_safe","proactive_personal_response_action_safe","proactive_personal_response_relevance_safe","proactive_personal_response_state_safe","uniq_patient_meal_episode_role"])
CAST_ARRAY = re.compile(r"\(ARRAY\[((?:'[A-Za-z0-9_.-]+'::character varying)(?:, '[A-Za-z0-9_.-]+'::character varying)*)\]\)::text\[\]")


def canonical_ddl(value):
    changed = []
    lines = []
    for line in value.splitlines():
        match = re.match(r"\s*(?:CONSTRAINT|CREATE UNIQUE INDEX) ([a-z0-9_]+)\b", line)
        if match and match.group(1) in ROUNDTRIP_OBJECTS:
            def convert(m):
                changed.append(match.group(1))
                return "ARRAY[" + ", ".join("(" + item + ")::text" for item in m.group(1).split(", ")) + "]"
            line = CAST_ARRAY.sub(convert, line)
        lines.append(line)
    require(len(changed) == len(set(changed)), "Multiple rewrites for a single object")
    return "\n".join(lines), sorted(changed)


def ddl_oracle_self_test():
    prefix = "    CONSTRAINT core_d1_session_scope_valid CHECK (((scope)::text = ANY ("
    left = prefix + "(ARRAY['probe'::character varying, 'vault_hold'::character varying])::text[]))),"
    right = prefix + "ARRAY[('probe'::character varying)::text, ('vault_hold'::character varying)::text]))),"
    baseline = canonical_ddl(left)[0]
    require(baseline == canonical_ddl(right)[0], "Expected literal cast equivalence")
    require(baseline != canonical_ddl(right.replace("'vault_hold'", "'other'"))[0], "Changed literal must fail")
    require(baseline != canonical_ddl(right.replace("ANY", "ALL"))[0], "Changed operator must fail")
    require(baseline != canonical_ddl(right.replace("scope)::text", "other)::text"))[0], "Changed column must fail")
    require(baseline != canonical_ddl(right.replace("CONSTRAINT core_d1_session_scope_valid", "CONSTRAINT another"))[0], "Changed object must fail")
    unknown = left.replace("core_d1_session_scope_valid", "unlisted")
    require(canonical_ddl(unknown) == (unknown, []), "Unlisted objects must not be normalized")
    print("DDL_ORACLE_SELF_TEST_PASS 6/6", flush=True)


def run():
    require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("CI") == "true", "CI-only fixture")
    require(not (ROOT / ".env").exists() and not (BACKEND / ".env").exists(), "Unexpected .env")
    port = int(os.environ["IAMINA_FIXTURE_PORT"])
    require(1024 <= port <= 65535, "Invalid isolated service port")
    service_ip = ipaddress.ip_address(os.environ["FIXTURE_SERVER_ADDR"])
    require(service_ip.version == 4 and service_ip.is_private and not service_ip.is_loopback, "Invalid container address")
    for n in ("pg_dump", "pg_restore"):
        require((BIN / n).is_file(), "PostgreSQL 16 tools missing")
    base_env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "VIRTUAL_ENV") if k in os.environ}
    pg_env = dict(base_env, PGHOST="127.0.0.1", PGPORT=str(port), PGUSER=OWNER,
                  PGPASSWORD=PASSWORD, PGCONNECT_TIMEOUT="5", PGDATABASE="postgres")
    django_env = dict(base_env,
        DJANGO_SETTINGS_MODULE="amina.settings", SECRET_KEY="ci-restore-synthetic-only",
        DEBUG="False", ALLOWED_HOSTS="localhost,127.0.0.1,testserver",
        CORS_ALLOWED_ORIGINS="http://127.0.0.1:8000", IAMINA_D1_HTTP_MODE="quarantine",
        ENABLE_DJANGO_ADMIN="False", FIREBASE_CREDENTIALS_PATH="", ENABLE_FIREBASE_MIGRATION="False",
        REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", GOOGLE_API_KEY="",
        GROQ_API_KEY="", OPENAI_API_KEY="", ANTHROPIC_API_KEY="", KIMI_API_KEY="",
        LLM_PROVIDER="fallback", USE_KIMI="False", MEDICAL_PILOT_MODE="False",
        LLM_MEDICAL_STREAMING="False", NARRATION_PROTECTED_PROVIDER_SHADOW="False",
        NARRATION_PROTECTED_PROVIDER_INTERNAL_LIVE="False", ALLOW_INSULIN_ADVICE="False",
        ALLOW_DIAGNOSIS="False")
    ddl_oracle_self_test()
    checks = []

    def check(name, condition):
        require(condition, name)
        checks.append(name)
        print("PASS", name, flush=True)

    def connect(db):
        require(db in ("postgres", SOURCE, DEST), "Unexpected database")
        c = psycopg2.connect(host="127.0.0.1", port=port, user=OWNER, password=PASSWORD,
                            dbname=db, connect_timeout=5)
        c.autocommit = True
        return c

    def read(db, statement, args=None):
        c = connect(db)
        try:
            with c.cursor() as cur:
                cur.execute(statement, args)
                return cur.fetchall()
        finally:
            c.close()

    def admin_create(db):
        require(db in (SOURCE, DEST), "Unexpected destination")
        c = connect("postgres")
        try:
            with c.cursor() as cur:
                cur.execute("SELECT count(*) FROM pg_database WHERE datname=%s", (db,))
                require(cur.fetchone()[0] == 0, "Database already exists; refusing")
                cur.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(db)))
        finally:
            c.close()

    def pg(name, *args):
        return subprocess.run([str(BIN / name), *map(str, args)], env=pg_env,
                              cwd=ROOT, check=True, capture_output=True, text=True,
                              timeout=180).stdout

    def manage(db, *args):
        require(db in (SOURCE, DEST), "Unexpected Django database")
        env = dict(django_env, DATABASE_URL=f"postgresql://{OWNER}:{PASSWORD}@127.0.0.1:{port}/{db}")
        return subprocess.run([sys.executable, "manage.py", *args], cwd=BACKEND,
                              env=env, check=True, timeout=240)

    def snapshot(db):
        c = connect(db)
        try:
            with c.cursor() as cur:
                cur.execute(TABLES)
                tables = cur.fetchall()
                result = {}
                for ns, name in tables:
                    table = sql.Identifier(ns, name)
                    cur.execute(sql.SQL('SELECT row_to_json(t)::text FROM {} AS t ORDER BY row_to_json(t)::text COLLATE "C"').format(table))
                    h = hashlib.sha256()
                    count = 0
                    for (value,) in cur:
                        h.update(value.encode("utf-8"))
                        h.update(b"\n")
                        count += 1
                    result[f"{ns}.{name}"] = {"count": count, "sha256": h.hexdigest()}
                cur.execute(SEQUENCES)
                seqs = cur.fetchall()
                seq_state = {}
                for ns, name in seqs:
                    cur.execute(sql.SQL("SELECT last_value,is_called FROM {}").format(sql.Identifier(ns, name)))
                    seq_state[f"{ns}.{name}"] = list(cur.fetchone())
                return result, seq_state
        finally:
            c.close()

    addr, server_port, db, role, version = read("postgres", "SELECT host(inet_server_addr()),inet_server_port(),current_database(),current_user,current_setting('server_version_num')")[0]
    check("isolated_service_identity", addr == str(service_ip) and server_port == 5432 and db == "postgres" and role == OWNER and 160000 <= int(version) < 170000)
    check("dump_tools_pg16", pg("pg_dump", "--version").startswith("pg_dump (PostgreSQL) 16."))
    admin_create(SOURCE)
    admin_create(DEST)
    check("fresh_source_and_destination", read(SOURCE, RELATIONS)[0][0] == 0 and read(DEST, RELATIONS)[0][0] == 0)
    manage(SOURCE, "check")
    manage(SOURCE, "migrate", "--noinput")
    manage(SOURCE, "migrate", "--check")
    manage(SOURCE, "makemigrations", "--check", "--dry-run")
    check("actual_django_migrations", True)
    # Deliberately no user credentials or clinical records. Exercise a real ORM
    # relation using two fixture groups and existing migration-created permissions.
    manage(SOURCE, "shell", "-c",
        "from django.contrib.auth.models import Group, Permission; "
        "p=list(Permission.objects.order_by('pk')[:2]); assert len(p)==2; "
        "a=Group.objects.create(name='restore_fixture_alpha'); "
        "b=Group.objects.create(name='restore_fixture_beta'); "
        "a.permissions.add(p[0]); b.permissions.add(*p)")
    source_tables, source_sequences = snapshot(SOURCE)
    required = {"public.django_migrations", "public.auth_group", "public.auth_permission", "public.auth_group_permissions"}
    check("real_schema_inventory", required.issubset(source_tables) and len(source_tables) >= 20 and len(source_sequences) >= 1)
    check("synthetic_relation_fixture", source_tables["public.auth_group"]["count"] == 2 and source_tables["public.auth_group_permissions"]["count"] == 3)
    check("migration_records_present", source_tables["public.django_migrations"]["count"] > 0)
    source_schema = normalize_schema(pg("pg_dump", "--schema-only", "--no-owner", "--no-privileges", "-d", SOURCE))
    with tempfile.TemporaryDirectory(prefix="iamina-django-restore-") as tmp:
        archive = Path(tmp) / "schema.dump"
        pg("pg_dump", "-Fc", "--no-owner", "--no-privileges", "-f", archive, "-d", SOURCE)
        archive_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        check("archive_nonempty", archive.stat().st_size > 0)
        # Apply the previously qualified empty-destination guard to a real migrated source.
        try:
            destination_guard(read(SOURCE, RELATIONS)[0][0])
        except RuntimeError:
            check("occupied_destination_refused", snapshot(SOURCE) == (source_tables, source_sequences))
        else:
            raise RuntimeError("Occupied destination incorrectly accepted")
        destination_guard(read(DEST, RELATIONS)[0][0])
        pg("pg_restore", "--exit-on-error", "--single-transaction", "--no-owner", "--no-privileges", "-d", DEST, archive)
        restored_schema = normalize_schema(pg("pg_dump", "--schema-only", "--no-owner", "--no-privileges", "-d", DEST))
        dest_tables, dest_sequences = snapshot(DEST)
        # Report independent integrity results even when the textual DDL oracle fails.
        check("all_table_inventory_and_rows_exact", source_tables == dest_tables)
        check("all_sequence_state_exact", source_sequences == dest_sequences)
        check("source_unchanged", snapshot(SOURCE) == (source_tables, source_sequences))
        if source_schema != restored_schema:
            print("DDL_SOURCE_SHA256", digest(source_schema), flush=True)
            print("DDL_RESTORED_SHA256", digest(restored_schema), flush=True)
            delta = list(difflib.unified_diff(source_schema.splitlines(), restored_schema.splitlines(),
                                          fromfile="synthetic_source", tofile="synthetic_restore", n=3))
            print("DDL_DIFF_LINES", len(delta), flush=True)
            for line in delta[:180]:
                print("DDL_DIFF", line[:500], flush=True)
        source_canonical, source_rewrites = canonical_ddl(source_schema)
        restored_canonical, restored_rewrites = canonical_ddl(restored_schema)
        print("DDL_CAST_REWRITES", json.dumps({"source": source_rewrites, "restored": restored_rewrites}), flush=True)
        check("schema_equivalent_exact_after_literal_cast_canonicalization", source_canonical == restored_canonical)
        manage(DEST, "check")
        manage(DEST, "migrate", "--check")
        manage(DEST, "makemigrations", "--check", "--dry-run")
        check("restored_django_migrations_and_drift", True)
        # Ensure Django can read the actual restored fixture relation, not just SQL.
        manage(DEST, "shell", "-c",
            "from django.contrib.auth.models import Group; "
            "assert Group.objects.get(name='restore_fixture_alpha').permissions.count()==1; "
            "assert Group.objects.get(name='restore_fixture_beta').permissions.count()==2; "
            "print('RESTORED_ORM_RELATIONS_PASS')")
        check("restored_orm_relations", True)
        check("restored_state_unchanged_by_checks", snapshot(DEST) == (dest_tables, dest_sequences))
        print(json.dumps({"checks": checks, "count": len(checks), "server_version": version,
              "tables": len(source_tables), "sequences": len(source_sequences),
              "total_rows": sum(v["count"] for v in source_tables.values()),
              "migrations": source_tables["public.django_migrations"]["count"],
              "schema_source_raw_sha256": digest(source_schema), "schema_restored_raw_sha256": digest(restored_schema), "schema_canonical_sha256": digest(source_canonical), "table_inventory_sha256": json_digest(source_tables),
              "sequence_inventory_sha256": json_digest(source_sequences), "archive_sha256": archive_sha}, sort_keys=True))
    print("DJANGO_SCHEMA_RESTORE_PASS")


if __name__ == "__main__":
    run()
