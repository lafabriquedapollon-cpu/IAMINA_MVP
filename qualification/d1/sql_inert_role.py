"""CI-only proof of an inert, least-privilege Django database connection.
Not a product role, not an admission authority, not an HTTP or logout test.
"""
import ipaddress
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

import psycopg2
from psycopg2 import sql

from pg_restore_fixture import require

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
DB = "iamina_quarantine_fixture"
ROLE = "iamina_inert_fixture"
ADMIN = "fixture_admin"
ADMIN_PW = "fixture-ci-only"
port = int(os.environ["IAMINA_FIXTURE_PORT"])
service_ip = ipaddress.ip_address(os.environ["FIXTURE_SERVER_ADDR"])
checks = []


def check(name, condition):
    require(condition, name)
    checks.append(name)
    print("PASS", name, flush=True)


def connect(db, user, password):
    require(db in ("postgres", DB), "Unexpected database")
    c = psycopg2.connect(host="127.0.0.1", port=port, user=user, password=password,
                        dbname=db, connect_timeout=5)
    c.autocommit = True
    return c


def query(c, statement, params=None):
    with c.cursor() as cur:
        cur.execute(statement, params)
        return cur.fetchall() if cur.description else None


def denied(c, name, statement, params=None):
    try:
        query(c, statement, params)
    except psycopg2.Error as exc:
        check(name, exc.pgcode == "42501")
    else:
        raise RuntimeError(name + ": unexpectedly permitted")


def manage(user, password, *args):
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "VIRTUAL_ENV") if k in os.environ}
    env.update(DJANGO_SETTINGS_MODULE="amina.settings", SECRET_KEY="ci-inert-fixture-only",
        DEBUG="False", ALLOWED_HOSTS="localhost,127.0.0.1,testserver",
        CORS_ALLOWED_ORIGINS="http://127.0.0.1:8000", IAMINA_D1_HTTP_MODE="quarantine",
        ENABLE_DJANGO_ADMIN="False", FIREBASE_CREDENTIALS_PATH="", ENABLE_FIREBASE_MIGRATION="False",
        REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", GOOGLE_API_KEY="",
        GROQ_API_KEY="", OPENAI_API_KEY="", ANTHROPIC_API_KEY="", KIMI_API_KEY="",
        LLM_PROVIDER="fallback", USE_KIMI="False", MEDICAL_PILOT_MODE="False",
        LLM_MEDICAL_STREAMING="False", NARRATION_PROTECTED_PROVIDER_SHADOW="False",
        NARRATION_PROTECTED_PROVIDER_INTERNAL_LIVE="False", ALLOW_INSULIN_ADVICE="False",
        ALLOW_DIAGNOSIS="False",
        DATABASE_URL=f"postgresql://{user}:{password}@127.0.0.1:{port}/{DB}")
    subprocess.run([sys.executable, "manage.py", *args], cwd=BACKEND,
                   env=env, check=True, timeout=240)


def run():
    require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("CI") == "true", "CI only")
    require(not (ROOT / ".env").exists() and not (BACKEND / ".env").exists(), "Unexpected .env")
    require(1024 <= port <= 65535 and service_ip.version == 4 and service_ip.is_private and not service_ip.is_loopback, "Invalid service")
    pw = secrets.token_hex(24)
    admin = connect("postgres", ADMIN, ADMIN_PW)
    try:
        addr, p, db, user, version = query(admin, "SELECT host(inet_server_addr()),inet_server_port(),current_database(),current_user,current_setting('server_version_num')")[0]
        check("isolated_service_identity", addr == str(service_ip) and p == 5432 and db == "postgres" and user == ADMIN and 160000 <= int(version) < 170000)
        require(query(admin,"SELECT count(*) FROM pg_database WHERE datname=%s",(DB,))[0][0] == 0,"DB exists")
        require(query(admin,"SELECT count(*) FROM pg_roles WHERE rolname=%s",(ROLE,))[0][0] == 0,"Role exists")
        query(admin,sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(DB)))
        query(admin,sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD %s").format(sql.Identifier(ROLE)),(pw,))
        query(admin,sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(DB)))
        query(admin,sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(DB),sql.Identifier(ROLE)))
    finally:
        admin.close()
    manage(ADMIN,ADMIN_PW,"migrate","--noinput")
    manage(ADMIN,ADMIN_PW,"migrate","--check")
    manage(ADMIN,ADMIN_PW,"makemigrations","--check","--dry-run")
    manage(ADMIN,ADMIN_PW,"shell","-c","from django.contrib.auth.models import Group; Group.objects.create(name='inert_fixture_alpha'); Group.objects.create(name='inert_fixture_beta')")
    check("real_schema_migrated",True)
    owner=connect(DB,ADMIN,ADMIN_PW)
    try:
        query(owner,"REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        query(owner,sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(ROLE)))
        rows=query(owner,"SELECT n.nspname,c.relname,c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f','S') ORDER BY 1,2")
        tables=[r[:2] for r in rows if r[2]!='S']
        sequences=[r[:2] for r in rows if r[2]=='S']
        funcs=query(owner,"SELECT n.nspname,p.proname,pg_get_function_identity_arguments(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema' AND p.prosecdef ORDER BY 1,2,3")
        check("schema_inventory",len(tables)>=52 and len(sequences)>=50)
        check("source_fixture_present",query(owner,"SELECT name FROM auth_group ORDER BY name")==[("inert_fixture_alpha",),("inert_fixture_beta",)])
        runtime=connect(DB,ROLE,pw)
        try:
            check("real_session_and_current_role",query(runtime,"SELECT session_user,current_user,current_database()")[0]==(ROLE,ROLE,DB))
            check("role_not_privileged",query(runtime,"SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname=current_user")[0]==(False,)*5)
            check("no_role_membership",query(runtime,"SELECT count(*) FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=current_user)")[0][0]==0)
            check("database_connect_only",query(runtime,"SELECT has_database_privilege(current_user,current_database(),'CONNECT'),has_database_privilege(current_user,current_database(),'CREATE'),has_database_privilege(current_user,current_database(),'TEMP')")[0]==(True,False,False))
            check("schema_no_create",query(runtime,"SELECT has_schema_privilege(current_user,'public','CREATE')")[0][0] is False)
            for ns,name in tables:
                obj=sql.Identifier(ns,name).as_string(runtime)
                require(all(not query(runtime,"SELECT has_table_privilege(current_user,%s,%s)",(obj,p))[0][0] for p in ("SELECT","INSERT","UPDATE","DELETE","TRUNCATE","REFERENCES","TRIGGER")), "Unexpected table privilege: "+obj)
                require(all(not query(runtime,"SELECT has_any_column_privilege(current_user,%s,%s)",(obj,p))[0][0] for p in ("SELECT","INSERT","UPDATE","REFERENCES")), "Unexpected column privilege: "+obj)
            check("all_table_and_column_privileges_absent",True)
            for ns,name in sequences:
                obj=sql.Identifier(ns,name).as_string(runtime)
                require(all(not query(runtime,"SELECT has_sequence_privilege(current_user,%s,%s)",(obj,p))[0][0] for p in ("USAGE","SELECT","UPDATE")), "Unexpected sequence privilege: "+obj)
            check("all_sequence_privileges_absent",True)
            check("no_callable_application_security_definer",query(runtime,"SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema' AND p.prosecdef AND has_function_privilege(current_user,p.oid,'EXECUTE')")[0][0]==0)
            check("health_select_one",query(runtime,"SELECT 1")[0][0]==1)
            denied(runtime,"fixture_read_denied","SELECT name FROM auth_group")
            denied(runtime,"fixture_insert_denied","INSERT INTO auth_group(name) VALUES ('forbidden')")
            denied(runtime,"fixture_update_denied","UPDATE auth_group SET name='forbidden'")
            denied(runtime,"fixture_delete_denied","DELETE FROM auth_group")
            denied(runtime,"identity_read_denied","SELECT id FROM auth_user")
            denied(runtime,"session_read_denied","SELECT session_key FROM django_session")
            denied(runtime,"schema_ddl_denied","CREATE TABLE public.forbidden_fixture(id int)")
            denied(runtime,"temporary_table_denied","CREATE TEMP TABLE forbidden_fixture(id int)")
            denied(runtime,"owner_role_assumption_denied",sql.SQL("SET ROLE {}").format(sql.Identifier(ADMIN)))
            check("session_still_inert",query(runtime,"SELECT session_user,current_user")[0]==(ROLE,ROLE))
        finally:
            runtime.close()
        manage(ROLE,pw,"shell","-c",
            "from django.db import connection, DatabaseError; "
            "assert connection.vendor=='postgresql'; "
            "assert connection.settings_dict['HOST']=='127.0.0.1'; "
            "assert connection.settings_dict['NAME']=='iamina_quarantine_fixture'; "
            "assert connection.settings_dict['USER']=='iamina_inert_fixture'; "
            "c=connection.cursor(); c.execute('SELECT session_user,current_user,current_database(),1'); "
            "assert c.fetchone()==('iamina_inert_fixture','iamina_inert_fixture','iamina_quarantine_fixture',1); "
            "print('DJANGO_ACTUAL_INERT_CONNECTION_PASS'); c.close(); connection.close()")
        check("actual_django_connection_identity",True)
        check("fixture_unchanged",query(owner,"SELECT name FROM auth_group ORDER BY name")==[("inert_fixture_alpha",),("inert_fixture_beta",)])
        print(json.dumps({"checks":checks,"count":len(checks),"tables":len(tables),"sequences":len(sequences),"application_security_definers":len(funcs),"clinical_admission":False,"logout_tested":False},sort_keys=True))
    finally:
        owner.close()
    print("INERT_RUNTIME_ROLE_PASS")


if __name__=="__main__":
    run()
