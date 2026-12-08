"""Synthetic-only PostgreSQL separation of identity inspection and inert execution.

No authentication authority, binding, journal access, clinical admission, or
transactional patient operations. Not a production role configuration.
"""
import json
import os
import secrets

from psycopg2 import sql
from sql_inert_role import (
    ADMIN, ADMIN_PW, BACKEND, DB, ROOT, check, checks, connect, denied,
    manage, port, query, require, service_ip,
)

INSPECTOR = "iamina_inspection_fixture"
EXECUTOR = "iamina_execution_fixture"
ROLES = (INSPECTOR, EXECUTOR)


def run():
    require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("CI") == "true", "CI only")
    require(not (ROOT / ".env").exists() and not (BACKEND / ".env").exists(), "Unexpected .env")
    require(1024 <= port <= 65535 and service_ip.version == 4 and service_ip.is_private
            and not service_ip.is_loopback, "Invalid service")
    passwords = {role: secrets.token_hex(24) for role in ROLES}
    admin = connect("postgres", ADMIN, ADMIN_PW)
    try:
        addr, p, db, user, version = query(admin, "SELECT host(inet_server_addr()),inet_server_port(),current_database(),current_user,current_setting('server_version_num')")[0]
        check("isolated_pg16", addr == str(service_ip) and p == 5432 and db == "postgres"
              and user == ADMIN and 160000 <= int(version) < 170000)
        require(query(admin, "SELECT count(*) FROM pg_database WHERE datname=%s", (DB,))[0][0] == 0, "Database exists")
        query(admin, sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(DB)))
        query(admin, sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(DB)))
        for role in ROLES:
            require(query(admin, "SELECT count(*) FROM pg_roles WHERE rolname=%s", (role,))[0][0] == 0, "Role exists")
            query(admin, sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD %s").format(sql.Identifier(role)), (passwords[role],))
            query(admin, sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(DB), sql.Identifier(role)))
    finally:
        admin.close()

    manage(ADMIN, ADMIN_PW, "migrate", "--noinput")
    manage(ADMIN, ADMIN_PW, "migrate", "--check")
    manage(ADMIN, ADMIN_PW, "makemigrations", "--check", "--dry-run")
    manage(ADMIN, ADMIN_PW, "shell", "-c",
           "from django.contrib.auth.models import User; "
           "User.objects.create_user(username='fixture_identity_alpha',is_active=True); "
           "User.objects.create_user(username='fixture_identity_beta',is_active=False)")
    check("real_schema_migrated", True)
    owner = connect(DB, ADMIN, ADMIN_PW)
    try:
        query(owner, "REVOKE ALL ON SCHEMA public FROM PUBLIC")
        for role in ROLES:
            query(owner, sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(role)))
        # Identity metadata for this synthetic fixture only. No binding or
        # authentication decision, no access to patient profiles or sessions.
        query(owner, sql.SQL("GRANT SELECT(id,is_active) ON public.auth_user TO {}").format(sql.Identifier(INSPECTOR)))
        before = query(owner, "SELECT id,is_active FROM public.auth_user ORDER BY id")
        check("synthetic_identity_fixture", len(before) == 2 and {row[1] for row in before} == {True, False})
        for role, peer, label in ((INSPECTOR, EXECUTOR, "inspection"), (EXECUTOR, INSPECTOR, "execution")):
            c = connect(DB, role, passwords[role])
            try:
                check(label + "_principal", query(c, "SELECT session_user,current_user,current_database()")[0] == (role, role, DB))
                check(label + "_no_elevated_attributes", query(c, "SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname=current_user")[0] == (False,) * 5)
                check(label + "_no_membership", query(c, "SELECT count(*) FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=current_user)")[0][0] == 0)
                check(label + "_connect_only", query(c, "SELECT has_database_privilege(current_user,current_database(),'CONNECT'),has_database_privilege(current_user,current_database(),'CREATE'),has_database_privilege(current_user,current_database(),'TEMP')")[0] == (True, False, False))
                check(label + "_no_table_grants", query(c, """SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema'
                    AND c.relkind IN ('r','p','v','m','f') AND
                    EXISTS (SELECT 1 FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER']) AS p(priv)
                            WHERE has_table_privilege(current_user,c.oid,p.priv))""")[0][0] == 0)
                columns = query(c, """SELECT n.nspname,c.relname,a.attname,p.priv
                    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    JOIN pg_attribute a ON a.attrelid=c.oid
                    CROSS JOIN unnest(ARRAY['SELECT','INSERT','UPDATE','REFERENCES']) AS p(priv)
                    WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema'
                    AND c.relkind IN ('r','p','v','m','f') AND a.attnum>0 AND NOT a.attisdropped
                    AND has_column_privilege(current_user,c.oid,a.attnum,p.priv)
                    ORDER BY 1,2,3,4""")
                expected = {("public", "auth_user", "id", "SELECT"), ("public", "auth_user", "is_active", "SELECT")} if role == INSPECTOR else set()
                check(label + "_exact_column_privileges", set(columns) == expected)
                check(label + "_no_sequence_grants", query(c, """SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema' AND c.relkind='S'
                    AND EXISTS (SELECT 1 FROM unnest(ARRAY['USAGE','SELECT','UPDATE']) AS p(priv)
                                WHERE has_sequence_privilege(current_user,c.oid,p.priv))""")[0][0] == 0)
                check(label + "_no_callable_definer", query(c, """SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                    WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema' AND p.prosecdef
                    AND has_function_privilege(current_user,p.oid,'EXECUTE')""")[0][0] == 0)
                denied(c, label + "_peer_role_denied", sql.SQL("SET ROLE {}").format(sql.Identifier(peer)))
                denied(c, label + "_admin_role_denied", sql.SQL("SET ROLE {}").format(sql.Identifier(ADMIN)))
                denied(c, label + "_profile_denied", "SELECT id FROM public.core_basepatientprofile")
                denied(c, label + "_session_denied", "SELECT session_key FROM public.django_session")
                denied(c, label + "_journal_denied", "SELECT id FROM public.diabetes_logentry")
                denied(c, label + "_identity_update_denied", "UPDATE public.auth_user SET is_active=false")
                if role == INSPECTOR:
                    check("inspection_minimal_read", query(c, "SELECT id,is_active FROM public.auth_user ORDER BY id") == before)
                    denied(c, "inspection_full_identity_denied", "SELECT * FROM public.auth_user")
                else:
                    denied(c, "execution_identity_read_denied", "SELECT id,is_active FROM public.auth_user")
                check(label + "_principal_unchanged", query(c, "SELECT session_user,current_user")[0] == (role,role))
            finally:
                c.close()
        check("fixture_unchanged", query(owner, "SELECT id,is_active FROM public.auth_user ORDER BY id") == before)
    finally:
        owner.close()
    print(json.dumps({"count": len(checks), "checks": checks, "clinical_admission": False,
                      "binding_issued": False, "journal_access": False, "process_isolation_proven": False}, sort_keys=True))
    print("RESTRICTIVE_SQL_SEPARATION_PASS")


if __name__ == "__main__":
    run()
