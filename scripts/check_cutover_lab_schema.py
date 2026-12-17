"""Execute versioned schema on the ephemeral CI PG16 service only."""
import os
from pathlib import Path
from contextlib import closing
import psycopg2

assert os.environ.get("GITHUB_ACTIONS") == "true"
assert os.environ.get("DATABASE_URL") == "postgresql://postgres:postgres@127.0.0.1:5432/iamina_phase1_ci"


def connect(db, role, password):
    return psycopg2.connect(host="127.0.0.1", port=5432, dbname=db, user=role,
                            password=password, connect_timeout=3)


db = "iamina_cutover_lab"
with closing(connect("iamina_phase1_ci", "postgres", "postgres")) as admin:
    admin.autocommit = True
    with admin.cursor() as c:
        c.execute("SELECT current_database(),current_user,current_setting('server_version_num')::int")
        name, role, version = c.fetchone()
        assert name == "iamina_phase1_ci" and role == "postgres" and 160000 <= version < 170000
        # Neon-specific membership name, inert on the local PostgreSQL service.
        c.execute("CREATE ROLE neon_superuser NOLOGIN")
        c.execute("CREATE ROLE cutover_lab_owner LOGIN PASSWORD 'synthetic-ci-owner'")
        c.execute("CREATE ROLE cutover_lab_runtime LOGIN PASSWORD 'synthetic-ci-runtime'")
        c.execute("CREATE DATABASE iamina_cutover_lab OWNER cutover_lab_owner")

setup = (Path(__file__).resolve().parents[1] / "backend/core/cutover_lab_setup.sql").read_text()
with closing(connect(db, "cutover_lab_owner", "synthetic-ci-owner")) as owner:
    owner.autocommit = True
    with owner.cursor() as c:
        c.execute(setup)
        try:
            c.execute(setup)
        except psycopg2.Error as exc:
            assert "not empty" in str(exc)
            c.execute("ROLLBACK")
        else:
            raise AssertionError("setup accepted nonempty inventory")

with closing(connect(db, "cutover_lab_runtime", "synthetic-ci-runtime")) as runtime:
    with runtime.cursor() as c:
        c.execute("""SELECT current_database(),current_user,
            has_schema_privilege(current_user,'public','CREATE'),
            has_database_privilege(current_user,current_database(),'TEMP'),
            pg_has_role(current_user,'neon_superuser','MEMBER'),
            pg_has_role(current_user,'cutover_lab_owner','MEMBER')""")
        assert c.fetchone() == (db, "cutover_lab_runtime", False, False, False, False)
        for table in ("d1_prf_authority_candidate", "d1_physical_lab_session_candidate"):
            c.execute("""SELECT has_table_privilege(current_user,%s,'SELECT'),
                has_table_privilege(current_user,%s,'INSERT'),
                has_table_privilege(current_user,%s,'DELETE'),
                has_table_privilege(current_user,%s,'TRUNCATE'),
                has_table_privilege(current_user,%s,'UPDATE'),
                has_column_privilege(current_user,%s,'owner','UPDATE')""", [table]*6)
            assert c.fetchone() == (True,False,False,False,False,False)
        def denied(sql):
            c.execute("SAVEPOINT refusal")
            try:
                c.execute(sql)
            except psycopg2.Error as exc:
                assert exc.pgcode == "23514"
                c.execute("ROLLBACK TO SAVEPOINT refusal")
            else:
                raise AssertionError("transition unexpectedly permitted")
            c.execute("RELEASE SAVEPOINT refusal")
        prefix = "UPDATE public.d1_prf_authority_candidate SET "
        suffix = " WHERE owner=900001"
        denied(prefix + "state='redeemed',binding='synthetic',ticket='synthetic',signature=decode(repeat('00',64),'hex')" + suffix)
        c.execute(prefix + "state='fresh',binding='synthetic'" + suffix)
        assert c.rowcount == 1
        c.execute(prefix + "state='reserved',ticket='synthetic',signature=decode(repeat('00',64),'hex')" + suffix)
        assert c.rowcount == 1
        denied(prefix + "state='unknown',binding='',ticket=NULL,signature=NULL" + suffix)
        c.execute(prefix + "state='redeemed'" + suffix)
        assert c.rowcount == 1
        denied(prefix + "state='fresh',ticket=NULL,signature=NULL" + suffix)
        denied(prefix + "ticket='replacement'" + suffix)
    runtime.rollback()
with closing(connect(db, "cutover_lab_runtime", "synthetic-ci-runtime")) as runtime:
    with runtime.cursor() as c:
        c.execute("""SELECT (SELECT count(*) FROM public.d1_prf_authority_candidate WHERE state='unknown' AND binding='' AND ticket IS NULL AND signature IS NULL),
            (SELECT count(*) FROM public.d1_physical_lab_session_candidate WHERE context='' AND pending IS NULL AND session IS NULL AND sign_count=0)""")
        assert c.fetchone() == (1,1)
print("CUTOVER_SCHEMA_PG16_PASS 7/7 pristine=1 session=1")
