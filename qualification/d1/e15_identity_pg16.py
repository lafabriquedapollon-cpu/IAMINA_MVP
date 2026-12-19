"""E1.5-I synthetic PG16 boundary probe. No Django, IAMINA tables, or hosted access."""
import hashlib
import hmac
import secrets
import time
import psycopg2

DB = "iamina_e15_identity_fixture"
HOST = "127.0.0.1"
ADMIN = "fixture_admin"
PASSWORD = "fixture-admin-ci-only"
RUNTIME = "fixture_runtime"
RUNTIME_PASSWORD = "fixture-runtime-ci-only"
KEY = secrets.token_bytes(32)
SID = hashlib.sha256(b"synthetic-session").hexdigest()
count = 0

def check(name, condition):
    global count
    if not condition:
        raise AssertionError(name)
    count += 1
    print("PASS", name, flush=True)

def connect(user, password):
    return psycopg2.connect(host=HOST, port=5432, dbname=DB, user=user,
                            password=password, connect_timeout=5)

def query(conn, stmt, params=None):
    with conn.cursor() as cur:
        cur.execute(stmt, params)
        return cur.fetchall() if cur.description else None

def denied(conn, statement):
    try:
        query(conn, statement)
    except psycopg2.Error as exc:
        # Only privilege/RLS violations count; syntax or connection errors do not.
        return exc.pgcode == "42501"
    return False

def assertion(conn, uid=101, version=4, ttl=20, key=KEY):
    xid, pid, now = query(conn, "SELECT pg_current_xact_id()::text, pg_backend_pid(), floor(extract(epoch from clock_timestamp()))::bigint")[0]
    payload = "|".join(map(str, ["IAMINA-E15-V1",uid,version,SID,DB,xid,pid,now+ttl]))
    return payload + "|" + hmac.new(key,payload.encode("ascii"),"sha256").hexdigest()

def bind(conn, token):
    query(conn, "SELECT set_config('iamina.fixture_assertion',%s,true)", (token,))

def ids(conn, table="records"):
    # Table names come exclusively from this fixture's fixed call sites.
    assert table in ("records","facts")
    return query(conn, "SELECT id FROM fixture_data."+table+" ORDER BY id")

def main():
    a=connect(ADMIN,PASSWORD)
    a.autocommit=True
    guard=query(a,"SELECT current_database(),current_user,current_setting('server_version_num')::int,inet_server_addr()::text")[0]
    assert guard[0]==DB and guard[1]==ADMIN and 160000<=guard[2]<170000
    assert not query(a,"SELECT 1 FROM pg_namespace WHERE nspname IN ('fixture_private','fixture_data')")
    assert not query(a,"SELECT 1 FROM pg_roles WHERE rolname IN ('fixture_owner','fixture_runtime')")
    query(a,"CREATE ROLE fixture_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB")
    query(a,"CREATE ROLE fixture_runtime LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB PASSWORD 'fixture-runtime-ci-only'")
    query(a,"CREATE SCHEMA fixture_private AUTHORIZATION fixture_owner; CREATE SCHEMA fixture_data AUTHORIZATION fixture_owner")
    query(a,"REVOKE CREATE ON SCHEMA public FROM PUBLIC; CREATE EXTENSION pgcrypto WITH SCHEMA fixture_private")
    query(a,"CREATE TABLE fixture_private.secret (key bytea NOT NULL); CREATE TABLE fixture_private.accounts(uid bigint PRIMARY KEY, version bigint NOT NULL, active boolean NOT NULL)")
    query(a,"ALTER TABLE fixture_private.secret OWNER TO fixture_owner; ALTER TABLE fixture_private.accounts OWNER TO fixture_owner")
    query(a,"INSERT INTO fixture_private.secret VALUES (%s)", (psycopg2.Binary(KEY),))
    query(a,"INSERT INTO fixture_private.accounts VALUES (101,4,true),(202,4,true)")
    query(a,r"""
      CREATE FUNCTION fixture_private.uid() RETURNS bigint
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fixture_private AS $f$
      DECLARE
        fields text[]; payload text; k bytea; n bigint; u bigint; v bigint; expiry bigint;
      BEGIN
        fields:=string_to_array(current_setting('iamina.fixture_assertion',true),'|');
        IF fields IS NULL OR cardinality(fields)<>9 OR fields[1]<>'IAMINA-E15-V1'
          OR fields[2]!~'^[0-9]{1,18}$' OR fields[3]!~'^[0-9]{1,18}$'
          OR fields[4]!~'^[0-9a-f]{64}$' OR fields[9]!~'^[0-9a-f]{64}$'
          OR fields[8]!~'^[0-9]{1,18}$' THEN RETURN NULL; END IF;
        IF fields[5]<>current_database() OR fields[6]<>pg_current_xact_id()::text
          OR fields[7]<>pg_backend_pid()::text THEN RETURN NULL; END IF;
        n:=floor(extract(epoch from clock_timestamp()))::bigint;
        expiry:=fields[8]::bigint; u:=fields[2]::bigint; v:=fields[3]::bigint;
        IF expiry<=n OR expiry>n+30 THEN RETURN NULL; END IF;
        payload:=array_to_string(fields[1:8],'|');
        SELECT key INTO STRICT k FROM fixture_private.secret;
        IF fixture_private.hmac(convert_to(payload,'UTF8'),k,'sha256')<>decode(fields[9],'hex')
          THEN RETURN NULL; END IF;
        IF NOT EXISTS(SELECT FROM fixture_private.accounts WHERE uid=u AND version=v AND active)
          THEN RETURN NULL; END IF;
        RETURN u;
      END; $f$;
      ALTER FUNCTION fixture_private.uid() OWNER TO fixture_owner;
      REVOKE ALL ON FUNCTION fixture_private.uid() FROM PUBLIC;
      GRANT USAGE ON SCHEMA fixture_private,fixture_data TO fixture_runtime;
      GRANT EXECUTE ON FUNCTION fixture_private.uid() TO fixture_runtime;
      CREATE TABLE fixture_data.records(id int PRIMARY KEY, patient_id bigint NOT NULL);
      CREATE TABLE fixture_data.facts(id int PRIMARY KEY, anchor_id int NOT NULL REFERENCES fixture_data.records(id));
      INSERT INTO fixture_data.records VALUES (1,101),(2,202);
      INSERT INTO fixture_data.facts VALUES (11,1),(22,2);
      ALTER TABLE fixture_data.records OWNER TO fixture_owner;
      ALTER TABLE fixture_data.facts OWNER TO fixture_owner;
      ALTER TABLE fixture_data.records ENABLE ROW LEVEL SECURITY;
      ALTER TABLE fixture_data.records FORCE ROW LEVEL SECURITY;
      ALTER TABLE fixture_data.facts ENABLE ROW LEVEL SECURITY;
      ALTER TABLE fixture_data.facts FORCE ROW LEVEL SECURITY;
      CREATE POLICY owner_record ON fixture_data.records FOR ALL TO fixture_runtime
        USING(patient_id=fixture_private.uid()) WITH CHECK(patient_id=fixture_private.uid());
      CREATE POLICY owner_fact ON fixture_data.facts FOR ALL TO fixture_runtime
        USING(EXISTS(SELECT 1 FROM fixture_data.records r WHERE r.id=anchor_id AND r.patient_id=fixture_private.uid()))
        WITH CHECK(EXISTS(SELECT 1 FROM fixture_data.records r WHERE r.id=anchor_id AND r.patient_id=fixture_private.uid()));
      GRANT SELECT,INSERT,UPDATE,DELETE ON fixture_data.records,fixture_data.facts TO fixture_runtime;
    """)
    b=connect(RUNTIME,RUNTIME_PASSWORD)
    c=connect(RUNTIME,RUNTIME_PASSWORD)
    check("actual_runtime_login",query(b,"SELECT session_user,current_user")[0]==(RUNTIME,RUNTIME))
    check("runtime_not_superuser_or_bypass",query(b,"SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole) FROM pg_roles WHERE rolname=current_user")[0][0])
    check("no_context_denied",ids(b)==[] and ids(b,"facts")==[])
    token=assertion(b); bind(b,token)
    check("A_direct_and_indirect_only",ids(b)==[(1,)] and ids(b,"facts")==[(11,)])
    query(b,"INSERT INTO fixture_data.records VALUES (3,101)")
    query(b,"INSERT INTO fixture_data.facts VALUES (33,3)")
    check("own_write_allowed",ids(b)==[(1,),(3,)] and ids(b,"facts")==[(11,),(33,)])
    check("foreign_update_and_delete_hidden",query(b,"UPDATE fixture_data.records SET patient_id=101 WHERE id=2 RETURNING id")==[] and query(b,"DELETE FROM fixture_data.facts WHERE id=22 RETURNING id")==[])
    bind(b,token.replace("|101|","|202|",1))
    check("uid_substitution_refused",ids(b)==[])
    bind(b,assertion(b,key=secrets.token_bytes(32)))
    check("wrong_signature_refused",ids(b)==[])
    bind(b,assertion(b,ttl=0))
    check("expired_refused",ids(b)==[])
    bind(b,"malformed")
    check("malformed_refused",ids(b)==[])
    bind(b,token)
    check("foreign_owner_insert_refused",denied(b,"INSERT INTO fixture_data.records VALUES (4,202)"))
    b.rollback()
    check("rollback_context_and_rows_cleared",ids(b)==[])
    bind(b,token)
    check("old_transaction_replay_refused",ids(b)==[])
    bind(b,assertion(b,uid=202))
    check("B_direct_and_indirect_only",ids(b)==[(2,)] and ids(b,"facts")==[(22,)])
    check("foreign_indirect_insert_refused",denied(b,"INSERT INTO fixture_data.facts VALUES (44,1)"))
    b.rollback()
    bind(b,assertion(b))
    check("owner_reassignment_refused",denied(b,"UPDATE fixture_data.records SET patient_id=202 WHERE id=1"))
    b.rollback()
    token=assertion(b);bind(b,token);bind(c,token)
    check("other_connection_replay_refused",ids(c)==[])
    c.rollback()
    check("secret_read_refused",denied(c,"SELECT key FROM fixture_private.secret"))
    c.rollback()
    check("owner_role_escalation_refused",denied(c,"SET ROLE fixture_owner"))
    c.rollback()
    check("account_version_write_refused",denied(c,"UPDATE fixture_private.accounts SET version=4"))
    c.rollback()
    check("A_before_revocation",ids(b)==[(1,)])
    query(a,"UPDATE fixture_private.accounts SET version=5 WHERE uid=101")
    check("revoked_next_statement_refused",ids(b)==[])
    b.commit()
    check("commit_context_cleared",ids(b)==[])
    bind(b,assertion(b,version=5))
    check("new_version_A_only",ids(b)==[(1,)])
    query(a,"UPDATE fixture_private.accounts SET active=false WHERE uid=101")
    check("inactive_next_statement_refused",ids(b)==[])
    b.rollback(); c.close(); b.close(); a.close()
    print(f"E15_SYNTHETIC_PG16_PASS {count}/{count}; NO_DJANGO; NO_CLINICAL_ADMISSION; NO_HOSTED_ACCESS",flush=True)

if __name__=="__main__":
    main()
