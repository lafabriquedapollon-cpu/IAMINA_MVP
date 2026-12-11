"""Non-authorizing E1.6 QA oracle. Only synthetic version metadata in two disposable PG16 services.
No tokens, HTTP, vault, product grant, real keys or patient data."""
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

import django
django.setup()
from django.contrib.auth import get_user_model
from django.db import connection
from core.models import BasePatientProfile
from core.native_auth import revoke_native_tokens

SOURCE = "iamina_e16_source"
WITNESS = "iamina_e16_witness"
RESTORE = "iamina_e16_restored"
PORTS = {SOURCE: 5432, RESTORE: 5432, WITNESS: 55432}
PASSWORDS = {5432: "e16-source-fixture-only", 55432: "e16-witness-fixture-only"}
CHECKS = []

def check(name, condition):
    if not condition:
        raise AssertionError(name)
    CHECKS.append(name)
    print("PASS", name, flush=True)

def cli(db, program, *args):
    port = PORTS[db]
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PG")}
    env.update(PGHOST="127.0.0.1", PGPORT=str(port), PGUSER="postgres",
               PGPASSWORD=PASSWORDS[port], PGDATABASE=db, PGCONNECT_TIMEOUT="3",
               PGOPTIONS="-c statement_timeout=10000")
    return subprocess.run([program, *map(str, args)], env=env, text=True,
                          capture_output=True, check=True, timeout=60).stdout.strip()

def sql(db, query):
    return cli(db, "psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-c", query)

def version(user):
    return BasePatientProfile.objects.get(patient=user).auth_token_version

def advance(subject, value):
    assert type(subject) is int and subject > 0 and type(value) is int and value >= 0
    return sql(WITNESS, f"""INSERT INTO qa_freshness(subject,version) VALUES ({subject},{value})
       ON CONFLICT(subject) DO UPDATE SET version=EXCLUDED.version
       WHERE EXCLUDED.version>qa_freshness.version RETURNING version""")

def observe(subject, projected):
    # An oracle for version metadata only. Even MATCH is NOT authorization.
    try:
        raw = sql(WITNESS, f"SELECT version FROM qa_freshness WHERE subject={int(subject)}")
        if not raw.isdigit():
            return "UNAVAILABLE"
        if type(projected) is not int or projected < 0:
            return "INVALID"
        return "MATCH_METADATA_ONLY" if int(raw) == projected else "MISMATCH"
    except (subprocess.SubprocessError, ValueError, OSError):
        return "UNAVAILABLE"

def run():
    assert connection.vendor == "postgresql"
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    assert connection.settings_dict["NAME"] == SOURCE
    assert int(connection.settings_dict["PORT"]) == 5432
    connection.ensure_connection()
    check("source_pg16", 160000 <= connection.pg_version < 170000)
    check("witness_pg16", 160000 <= int(sql(WITNESS, "SHOW server_version_num")) < 170000)
    check("separate_database_clusters", sql(SOURCE, "SELECT system_identifier FROM pg_control_system()")
          != sql(WITNESS, "SELECT system_identifier FROM pg_control_system()"))
    check("disposable_empty_source", not get_user_model().objects.exists())
    check("empty_witness", sql(WITNESS, "SELECT count(*) FROM pg_tables WHERE schemaname='public'") == "0")
    sql(WITNESS, "CREATE TABLE qa_freshness(subject bigint PRIMARY KEY, version bigint NOT NULL CHECK(version>=0))")
    a = get_user_model().objects.create_user(username="qa-e16-a")
    b = get_user_model().objects.create_user(username="qa-e16-b")
    BasePatientProfile.objects.get_or_create(patient=a)
    BasePatientProfile.objects.get_or_create(patient=b)
    va, vb = version(a), version(b)
    check("initial_fence_metadata", advance(a.pk, va) == str(va) and advance(b.pk, vb) == str(vb))
    check("metadata_match_only", observe(a.pk, va) == "MATCH_METADATA_ONLY")
    check("missing_subject_refused", observe(max(a.pk,b.pk)+10000, va) == "UNAVAILABLE")
    check("invalid_version_refused", observe(a.pk, True) == "INVALID")
    with tempfile.TemporaryDirectory(prefix="iamina-e16-qa-") as d:
        archive = Path(d)/"source.dump"
        cli(SOURCE, "pg_dump", "-Fc", "--no-owner", "--no-privileges", "-f", archive)
        check("backup_created", archive.stat().st_size > 0)
        print("SYNTHETIC_ARCHIVE_SHA256", hashlib.sha256(archive.read_bytes()).hexdigest())
        # Fence first; a failed/uncompleted source update must leave mismatch, never lower the fence.
        check("fence_advanced_first", advance(a.pk, va+1) == str(va+1))
        check("interrupted_update_refused", observe(a.pk, version(a)) == "MISMATCH")
        check("django_revocation_exact", revoke_native_tokens(a) == va+1 and version(a) == va+1)
        check("other_subject_unchanged", version(b) == vb and observe(b.pk, vb) == "MATCH_METADATA_ONLY")
        check("current_metadata_consistent", observe(a.pk, version(a)) == "MATCH_METADATA_ONLY")
        check("old_version_refused", observe(a.pk, va) == "MISMATCH")
        check("unattested_future_refused", observe(a.pk, va+2) == "MISMATCH")
        check("witness_regression_refused", advance(a.pk, va) == "" and observe(a.pk, va+1) == "MATCH_METADATA_ONLY")
        check("witness_replay_no_mutation", advance(a.pk, va+1) == "")
        connection.close()
        check("fresh_connection_version", version(a) == va+1 and observe(a.pk, version(a)) == "MATCH_METADATA_ONLY")
        cli(SOURCE, "createdb", RESTORE)
        check("restore_destination_empty", sql(RESTORE, "SELECT count(*) FROM pg_tables WHERE schemaname='public'") == "0")
        cli(RESTORE, "pg_restore", "--exit-on-error", "--single-transaction", "--no-owner", "--no-privileges", "-d", RESTORE, archive)
        table = connection.ops.quote_name(BasePatientProfile._meta.db_table)
        column = connection.ops.quote_name(BasePatientProfile._meta.get_field("auth_token_version").column)
        owner = connection.ops.quote_name(BasePatientProfile._meta.get_field("patient").column)
        restored_a = int(sql(RESTORE, f"SELECT {column} FROM {table} WHERE {owner}={a.pk}"))
        restored_b = int(sql(RESTORE, f"SELECT {column} FROM {table} WHERE {owner}={b.pk}"))
        check("actual_old_backup_restored", restored_a == va and restored_b == vb)
        check("restored_revoked_subject_refused", observe(a.pk, restored_a) == "MISMATCH")
        check("unaffected_restored_subject", observe(b.pk, restored_b) == "MATCH_METADATA_ONLY")
        check("source_remains_new", version(a) == va+1)
        # Witness unavailable: fixture table renamed in this isolated witness only.
        sql(WITNESS, "ALTER TABLE qa_freshness RENAME TO qa_freshness_unavailable")
        try:
            check("witness_unavailable_refused", observe(a.pk, version(a)) == "UNAVAILABLE")
        finally:
            sql(WITNESS, "ALTER TABLE qa_freshness_unavailable RENAME TO qa_freshness")
        check("witness_recovery_retains_fence", observe(a.pk, restored_a) == "MISMATCH")
        # Counterexample only: equal stale versions cannot detect joint rollback.
        print("LIMITATION: joint rollback of source and witness is not detectable by equality alone")
        print("LIMITATION: separate service containers share one runner; no independent disaster or production trust proof")
        print("LIMITATION: cross-domain atomicity and live enforcement NOT qualified")
    print(f"E16_METADATA_QA_PASS {len(CHECKS)}/{len(CHECKS)}", flush=True)

if __name__ == "__main__":
    run()
