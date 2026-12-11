"""Synthetic PG16 contract qualification only. Never issues a token or permission."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
import django
django.setup()
import psycopg2
from django.contrib.auth import get_user_model
from django.db import connection, transaction, connections
from core.models import BasePatientProfile
from core.native_auth import revoke_native_tokens

CHECKS=[]
def check(name, yes):
    if not yes: raise AssertionError(name)
    CHECKS.append(name)
    print("PASS",name,flush=True)

def wconn(role="postgres"):
    pw={"postgres":"e16-witness-fixture-only","qa_writer":"qa-writer-fixture-only","qa_reader":"qa-reader-fixture-only"}[role]
    return psycopg2.connect(host="127.0.0.1",port=55432,dbname="iamina_e16_witness",user=role,password=pw,connect_timeout=3,options="-c statement_timeout=10000 -c lock_timeout=5000")
def wsql(role,query,args=()):
    with closing(wconn(role)) as db:
        with db, db.cursor() as c:
            c.execute(query,args or None)
            return c.fetchone() if c.description else None

def denied(role, query):
    try: wsql(role,query)
    except psycopg2.Error as e: return e.pgcode=="42501"
    return False

def src_sql(query,args=()):
    with connection.cursor() as c:
        c.execute(query,args or None)
        return c.fetchone() if c.description else None

DDL="""
CREATE ROLE qa_owner NOLOGIN;
CREATE ROLE qa_writer LOGIN PASSWORD 'qa-writer-fixture-only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE qa_reader LOGIN PASSWORD 'qa-reader-fixture-only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA qa_w AUTHORIZATION qa_owner;
SET ROLE qa_owner;
REVOKE ALL ON SCHEMA qa_w FROM PUBLIC;
CREATE TABLE qa_w.fence(subject text PRIMARY KEY, epoch bigint NOT NULL, version bigint NOT NULL CHECK(version>=0), op text NOT NULL, previous text NOT NULL, pending boolean NOT NULL);
CREATE TABLE qa_w.ops(subject text NOT NULL REFERENCES qa_w.fence(subject), op text NOT NULL, PRIMARY KEY(subject,op));
CREATE FUNCTION qa_w.reserve(s text,e bigint,v bigint,p text,o text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE f qa_w.fence%ROWTYPE;
BEGIN
 SELECT * INTO f FROM qa_w.fence WHERE subject=s FOR UPDATE;
 IF NOT FOUND OR s IS NULL OR e IS NULL OR v IS NULL OR p IS NULL OR f.pending OR f.epoch<>e OR f.version<>v OR f.op<>p OR o IS NULL OR o='' OR o='birth' OR EXISTS(SELECT 1 FROM qa_w.ops WHERE subject=s AND op=o) THEN RETURN false; END IF;
 INSERT INTO qa_w.ops VALUES(s,o);
 UPDATE qa_w.fence SET version=v+1,previous=p,op=o,pending=true WHERE subject=s;
 RETURN true;
END $$;
CREATE FUNCTION qa_w.confirm(s text,e bigint,v bigint,o text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 UPDATE qa_w.fence SET pending=false WHERE subject=s AND epoch=e AND version=v AND op=o AND pending;
 RETURN FOUND;
END $$;
CREATE FUNCTION qa_w.observe(s text) RETURNS TABLE(epoch bigint,version bigint,op text,previous text,pending boolean)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT f.epoch,f.version,f.op,f.previous,f.pending FROM qa_w.fence f WHERE f.subject=s
$$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA qa_w FROM PUBLIC;
GRANT USAGE ON SCHEMA qa_w TO qa_writer,qa_reader;
GRANT EXECUTE ON FUNCTION qa_w.reserve(text,bigint,bigint,text,text),qa_w.confirm(text,bigint,bigint,text) TO qa_writer;
GRANT EXECUTE ON FUNCTION qa_w.observe(text) TO qa_writer,qa_reader;
RESET ROLE;
"""
def reserve(s,e,v,p,o):
    return wsql("qa_writer","SELECT qa_w.reserve(%s,%s,%s,%s,%s)",(s,e,v,p,o))[0]
def confirm(s,e,v,o):
    return wsql("qa_writer","SELECT qa_w.confirm(%s,%s,%s,%s)",(s,e,v,o))[0]
def witness(s):
    return wsql("qa_reader","SELECT * FROM qa_w.observe(%s)",(s,))
def source(uid):
    row=src_sql("SELECT subject,epoch,op FROM qa_tx_source WHERE uid=%s",(uid,))
    return row[0],row[1],BasePatientProfile.objects.get(patient_id=uid).auth_token_version,row[2]
def matches(uid):
    s,e,v,o=source(uid)
    f=witness(s)
    return bool(f and f[:3]==(e,v,o) and not f[4])
def confirm_from_source(uid, op):
    s,e,v,o=source(uid)
    if o!=op: return False
    return confirm(s,e,v,o)
class SimulatedCrash(Exception): pass
def apply(uid, op, crash=False):
    # QA-only sidecar, not a product authority. Real Django revocation inside same transaction.
    with transaction.atomic():
        s,e,previous=src_sql("SELECT subject,epoch,op FROM qa_tx_source WHERE uid=%s FOR UPDATE",(uid,))
        profile=BasePatientProfile.objects.select_for_update().get(patient_id=uid)
        f=witness(s)
        if not f or not f[4] or f[0]!=e or f[2]!=op or f[3]!=previous or f[1]!=profile.auth_token_version+1:
            return False
        user=get_user_model().objects.get(pk=uid)
        assert revoke_native_tokens(user)==f[1]
        src_sql("UPDATE qa_tx_source SET op=%s WHERE uid=%s",(op,uid))
        if crash: raise SimulatedCrash()
        return True
def parallel(*calls):
    gate=Barrier(len(calls))
    def work(fn):
        connections.close_all()
        try:
            gate.wait(timeout=10)
            return fn()
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        futures=[pool.submit(work,fn) for fn in calls]
        return [f.result(timeout=20) for f in futures]

def run():
    assert connection.vendor=="postgresql" and connection.settings_dict["HOST"]=="127.0.0.1" and connection.settings_dict["NAME"]=="iamina_e16_source" and int(connection.settings_dict["PORT"])==5432
    connection.ensure_connection()
    check("source_pg16",160000<=connection.pg_version<170000)
    check("witness_pg16",160000<=int(wsql("postgres","SHOW server_version_num")[0])<170000)
    check("distinct_clusters",src_sql("SELECT system_identifier FROM pg_control_system()")[0]!=wsql("postgres","SELECT system_identifier FROM pg_control_system()")[0])
    check("source_empty",not get_user_model().objects.exists())
    check("witness_empty",wsql("postgres","SELECT count(*) FROM pg_tables WHERE schemaname='public'")[0]==0)
    wsql("postgres",DDL)
    src_sql("CREATE TABLE qa_tx_source(uid bigint PRIMARY KEY,subject text UNIQUE NOT NULL,epoch bigint NOT NULL,op text NOT NULL)")
    uids=[]
    for s in ("A#1","B#1"):
        u=get_user_model().objects.create_user(username="qa-tx-"+s)
        p,_=BasePatientProfile.objects.get_or_create(patient=u)
        uids.append(u.pk)
        src_sql("INSERT INTO qa_tx_source VALUES(%s,%s,1,'birth')",(u.pk,s))
        wsql("postgres","INSERT INTO qa_w.fence VALUES(%s,1,%s,'birth','birth',false)",(s,p.auth_token_version))
    a,b=uids
    _,_,va,_=source(a); sb=source(b)
    check("initial_match_metadata_only",matches(a) and matches(b))
    check("effective_writer_role",wsql("qa_writer","SELECT session_user, current_user, rolsuper, rolcreaterole, rolbypassrls FROM pg_roles WHERE rolname=current_user")==("qa_writer","qa_writer",False,False,False))
    check("effective_reader_role",wsql("qa_reader","SELECT session_user,current_user,rolsuper,rolcreaterole,rolbypassrls FROM pg_roles WHERE rolname=current_user")==("qa_reader","qa_reader",False,False,False))
    check("reader_reserve_denied",denied("qa_reader","SELECT qa_w.reserve('A#1',1,0,'birth','bad')"))
    check("reader_confirm_denied",denied("qa_reader","SELECT qa_w.confirm('A#1',1,0,'birth')"))
    check("writer_direct_update_denied",denied("qa_writer","UPDATE qa_w.fence SET version=0"))
    check("writer_direct_delete_denied",denied("qa_writer","DELETE FROM qa_w.ops"))
    check("writer_direct_insert_denied",denied("qa_writer","INSERT INTO qa_w.ops VALUES('A#1','bad')"))
    check("writer_table_read_denied",denied("qa_writer","SELECT * FROM qa_w.fence"))
    check("reader_ledger_read_denied",denied("qa_reader","SELECT * FROM qa_w.ops"))
    check("writer_ddl_denied",denied("qa_writer","DROP TABLE qa_w.fence"))
    check("writer_owner_role_denied",denied("qa_writer","SET ROLE qa_owner"))
    check("null_epoch_refused",not reserve("A#1",None,va,"birth","null-e"))
    check("null_version_refused",not reserve("A#1",1,None,"birth","null-v"))
    check("null_predecessor_refused",not reserve("A#1",1,va,None,"null-p"))
    check("null_operation_refused",not reserve("A#1",1,va,"birth",None))
    check("wrong_epoch_refused",not reserve("A#1",2,va,"birth","bad"))
    check("wrong_incarnation_refused",not reserve("A#2",1,va,"birth","bad"))
    check("wrong_predecessor_refused",not reserve("A#1",1,va,"wrong","bad"))
    rs=parallel(lambda:reserve("A#1",1,va,"birth","op1"),lambda:reserve("A#1",1,va,"birth","op2"))
    check("concurrent_reservation_single_winner",sorted(rs)==[False,True])
    op=witness("A#1")[2]
    check("durable_pending_after_new_connection",witness("A#1")== (1,va+1,op,"birth",True))
    check("pending_mismatch_refuses_metadata",not matches(a) and matches(b))
    check("second_reservation_refused",not reserve("A#1",1,va+1,op,"op3"))
    check("premature_qa_confirmation_refused",not confirm_from_source(a,op))
    check("wrong_confirmation_refused",not confirm("A#1",1,va+1,"wrong"))
    try:
        apply(a,op,crash=True)
    except SimulatedCrash:
        check("source_transaction_rollback",source(a)==("A#1",1,va,"birth"))
    else: raise AssertionError("crash_not_injected")
    check("pending_survives_source_rollback",witness("A#1")[4] and not matches(a))
    connections.close_all()
    result=parallel(lambda:apply(a,op),lambda:apply(a,op))
    check("concurrent_native_apply_once",sorted(result)==[False,True] and source(a)==("A#1",1,va+1,op))
    check("unconfirmed_commit_refuses_metadata",not matches(a))
    connections.close_all()
    check("restart_no_duplicate_native_effect",not apply(a,op) and source(a)[2]==va+1)
    check("wrong_version_confirm_refused",not confirm("A#1",1,va,op))
    result=parallel(lambda:confirm_from_source(a,op),lambda:confirm_from_source(a,op))
    check("concurrent_confirm_once",sorted(result)==[False,True])
    check("confirmed_metadata_only",matches(a))
    check("used_op_refused_at_new_version",not reserve("A#1",1,va+1,op,op))
    check("old_version_refused",not reserve("A#1",1,va,"birth","op4"))
    check("unaffected_subject",source(b)==sb and matches(b))
    check("exactly_one_operation_record",wsql("postgres","SELECT count(*) FROM qa_w.ops")[0]==1)
    print("LIMITATION: confirmation trusts QA writer projection; no independent source attestation or runtime authorization")
    print("LIMITATION: source fixture uses administrative setup; source runtime role and all producers not qualified")
    print("LIMITATION: rollback simulated by exception and reconnect; no host crash or independent disaster domain")
    print("LIMITATION: shared witness writer/reader roles are service roles, not per-patient isolation")
    assert len(CHECKS)==42, len(CHECKS)
    print(f"E16_TX_QA_PASS {len(CHECKS)}/{len(CHECKS)}",flush=True)
if __name__=="__main__":
    run()
