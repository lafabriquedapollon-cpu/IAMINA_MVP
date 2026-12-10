"""Execute inactive coordinator on two loopback PG16 databases only."""
import os
import sys
import subprocess
import json
from pathlib import Path
from unittest.mock import patch
from dataclasses import asdict
from uuid import uuid4
from contextlib import closing

sys.path.insert(0,str(Path(__file__).resolve().parent))
import e16_tx_pg16 as q
import psycopg2
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.db import connection, connections, transaction
from core.models import BasePatientProfile, D1SessionChallenge, D1AccountBirth, D1WebAuthnCeremony, D1WebAuthnCredential
from core.native_auth import issue_native_token, verify_native_token, NativeTokenError
from core.d1_revocation_coordinator import coordinate, Receipt, CoordinationRefused, witness_matches_receipt

User=get_user_model()
OLD="Synthetic-old-passphrase-2026!"
NEW="Synthetic-new-passphrase-2026!"
QA_FLAG="IAMINA_E16_COORDINATOR_QA"


class Witness:
    def observe(self,subject):
        f=q.witness(subject)
        return (f[0],f[1],f[2],f[4]) if f else None
    def reserve(self,previous,operation):
        with closing(q.wconn("qa_writer")) as db:
            with db,db.cursor() as c:
                c.execute("SET LOCAL synchronous_commit=on")
                c.execute("SELECT qa_w.reserve(%s,%s,%s,%s,%s)",(previous.subject,previous.epoch,previous.version,previous.operation,operation))
                return c.fetchone()[0]


def switch(user,password):
    connections.close_all()
    connection.settings_dict["USER"]=user
    connection.settings_dict["PASSWORD"]=password
    connection.settings_dict["CONN_MAX_AGE"]=0
    connection.ensure_connection()


def setup():
    q.wsql("postgres",q.DDL)
    q.wsql("postgres","CREATE ROLE qa_confirmer LOGIN PASSWORD 'qa-confirm-fixture-only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS; GRANT USAGE ON SCHEMA qa_w TO qa_confirmer; REVOKE EXECUTE ON FUNCTION qa_w.confirm(text,bigint,bigint,text) FROM qa_writer; GRANT EXECUTE ON FUNCTION qa_w.confirm(text,bigint,bigint,text),qa_w.observe(text) TO qa_confirmer")
    u,p,c,b,wa,wc=(connection.ops.quote_name(m._meta.db_table) for m in (User,BasePatientProfile,D1SessionChallenge,D1AccountBirth,D1WebAuthnCeremony,D1WebAuthnCredential))
    q.src_sql(f"""
    CREATE ROLE qa_source_writer LOGIN PASSWORD 'qa-source-writer-fixture-only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
    CREATE ROLE qa_commit_read LOGIN PASSWORD 'qa-read-fixture-only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
    CREATE ROLE qa_receipt_owner NOLOGIN;
    REVOKE CREATE ON SCHEMA public FROM PUBLIC;
    GRANT SELECT ON {u},{p} TO qa_source_writer;
    GRANT UPDATE(password) ON {u} TO qa_source_writer;
    GRANT UPDATE(auth_token_version) ON {p} TO qa_source_writer;
    GRANT SELECT(owner_id),DELETE ON {c} TO qa_source_writer;
    GRANT SELECT(owner_id),UPDATE(held) ON {b} TO qa_source_writer;
    GRANT SELECT(owner_id),DELETE ON {wa} TO qa_source_writer;
    GRANT SELECT(owner_id),UPDATE(held) ON {wc} TO qa_source_writer;
    GRANT SELECT(id,auth_token_version,patient_id) ON {p} TO qa_receipt_owner;
    GRANT SELECT(id,is_active) ON {u} TO qa_receipt_owner;
    CREATE SCHEMA qa_e16 AUTHORIZATION qa_receipt_owner;
    SET ROLE qa_receipt_owner;
    CREATE TABLE qa_e16.receipt(uid bigint PRIMARY KEY,profile_id bigint NOT NULL,subject text UNIQUE NOT NULL,epoch bigint NOT NULL,version bigint NOT NULL,op text NOT NULL);
    CREATE VIEW qa_e16.committed AS SELECT r.uid,r.subject,r.epoch,r.version,r.op FROM qa_e16.receipt r JOIN public.{p} p ON p.id=r.profile_id AND p.patient_id=r.uid AND p.auth_token_version=r.version JOIN public.{u} u ON u.id=r.uid AND u.is_active;
    CREATE FUNCTION qa_e16.record(i bigint,s text,e bigint,v bigint,prev text,o text) RETURNS boolean
    LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
    IF i IS NULL OR s IS NULL OR e IS NULL OR v IS NULL OR prev IS NULL OR o IS NULL OR o=prev THEN RETURN false; END IF;
    UPDATE qa_e16.receipt r SET version=v+1,op=o
    WHERE r.uid=i AND r.subject=s AND r.epoch=e AND r.version=v AND r.op=prev
      AND EXISTS(SELECT 1 FROM public.{p} p WHERE p.id=r.profile_id AND p.patient_id=i AND p.auth_token_version=v+1);
    RETURN FOUND;
    END $$;
    REVOKE ALL ON ALL FUNCTIONS IN SCHEMA qa_e16 FROM PUBLIC;
    GRANT USAGE ON SCHEMA qa_e16 TO qa_source_writer,qa_commit_read;
    GRANT SELECT ON qa_e16.committed TO qa_source_writer,qa_commit_read;
    GRANT EXECUTE ON FUNCTION qa_e16.record(bigint,text,bigint,bigint,text,text) TO qa_source_writer;
    RESET ROLE;
    """)


def create(name):
    u=User.objects.create_user(username="qa-coord-"+name,password=OLD)
    p,_=BasePatientProfile.objects.get_or_create(patient=u)
    s=uuid4().hex
    q.src_sql("INSERT INTO qa_e16.receipt VALUES(%s,%s,%s,1,%s,'birth')",(u.pk,p.pk,s,p.auth_token_version))
    q.wsql("postgres","INSERT INTO qa_w.fence VALUES(%s,1,%s,'birth','birth',false)",(s,p.auth_token_version))
    return u.pk,Receipt(s,1,p.auth_token_version,"birth"),issue_native_token(u),default_token_generator.make_token(u)


def confirm(r, recover=False):
    # Separate process gets only read and confirm fixture credentials; no application credentials.
    env={k:v for k,v in os.environ.items() if k in ("PATH","DJANGO_SETTINGS_MODULE","PYTHONPATH","SYSTEMROOT")}
    env.update({QA_FLAG:"1","E16_READ_PASSWORD":"qa-read-fixture-only","E16_CONFIRM_PASSWORD":"qa-confirm-fixture-only"})
    # Avoid django.setup/ORM in worker: import receipt module under synthetic settings.
    env["SECRET_KEY"]="e16-ci-synthetic-not-production"
    env["DATABASE_URL"]="postgresql://qa_commit_read:qa-read-fixture-only@127.0.0.1:5432/iamina_e16_source"
    cmd="import django;django.setup();import json,sys;sys.path.insert(0,'../qualification/d1');from e16_confirm_worker import confirm_committed,recover_committed,Receipt;r=Receipt(**json.loads(sys.argv[1]));ok=recover_committed(r.subject,r.operation) if sys.argv[2]=='recover' else confirm_committed(r);print('CONFIRMED' if ok else 'HOLD')"
    result=subprocess.run([sys.executable,"-c",cmd,json.dumps(asdict(r)),"recover" if recover else "confirm"],env=env,capture_output=True,text=True,timeout=20)
    if result.returncode!=0: raise RuntimeError("confirmation subprocess failed: "+result.stderr[-500:])
    return result.stdout.strip().splitlines()[-1:]==["CONFIRMED"]


def refused(fn):
    try:fn()
    except CoordinationRefused:return True
    return False


def version(uid):
    return BasePatientProfile.objects.get(patient_id=uid).auth_token_version


def run():
    assert connection.vendor=="postgresql" and connection.settings_dict["HOST"]=="127.0.0.1" and connection.settings_dict["NAME"]=="iamina_e16_source"
    connection.ensure_connection()
    q.check("pg16_distinct",160000<=connection.pg_version<170000 and 160000<=int(q.wsql("postgres","SHOW server_version_num")[0])<170000 and q.src_sql("SELECT system_identifier FROM pg_control_system()")[0]!=q.wsql("postgres","SELECT system_identifier FROM pg_control_system()")[0])
    q.check("empty_source",not User.objects.exists())
    setup()
    fixtures={k:create(k) for k in ("logout","password","reset","rollback","other","invalid","concurrent")}
    switch("qa_source_writer","qa-source-writer-fixture-only")
    w=Witness()
    q.check("effective_source_role",q.src_sql("SELECT session_user,current_user,rolsuper FROM pg_roles WHERE rolname=current_user")==("qa_source_writer","qa_source_writer",False))
    os.environ[QA_FLAG]="1"
    for k in ("logout","password","reset"):
        uid,old,bearer,proof=fixtures[k]
        op=k+":"+uuid4().hex
        receipt=coordinate(uid,op,bearer=bearer,current_password=OLD,new_password=NEW,reset_proof=proof,witness=w)
        q.check(k+"_commit_pending",receipt==Receipt(old.subject,1,old.version+1,op) and not witness_matches_receipt(receipt,w))
        q.check(k+"_confirmed",confirm(receipt,recover=True) and witness_matches_receipt(receipt,w))
        q.check(k+"_idempotent_ack",confirm(receipt) and version(uid)==old.version+1)
        q.check(k+"_replay_refused",refused(lambda:coordinate(uid,op,bearer=bearer,current_password=OLD,new_password=NEW,reset_proof=proof,witness=w)))
        try:verify_native_token(bearer)
        except NativeTokenError:revoked=True
        else:revoked=False
        q.check(k+"_old_native_revoked",revoked)
        q.check(k+"_password_effect",User.objects.get(pk=uid).check_password(OLD if k=="logout" else NEW))
    uid,old,bearer,proof=fixtures["invalid"]
    q.check("invalid_credential_no_reservation",refused(lambda:coordinate(uid,"password:"+uuid4().hex,bearer=bearer,current_password="wrong",new_password=NEW,witness=w)) and witness_matches_receipt(old,w))
    uid,old,bearer,proof=fixtures["rollback"]
    op="password:"+uuid4().hex
    from core import d1_revocation_coordinator as m
    native=m.revoke_native_tokens
    def interruption(user):
        native(user)
        raise RuntimeError("synthetic rollback")
    with patch.object(m,"revoke_native_tokens",interruption):
        try:coordinate(uid,op,bearer=bearer,current_password=OLD,new_password=NEW,witness=w)
        except RuntimeError:pass
        else:raise AssertionError("interruption not observed")
    target=Receipt(old.subject,1,old.version+1,op)
    q.check("rollback_source_atomic",version(uid)==old.version and User.objects.get(pk=uid).check_password(OLD))
    q.check("rollback_pending_refused",not confirm(target) and not confirm(target,recover=True) and not witness_matches_receipt(old,w))
    q.check("no_auto_retry_mutation",refused(lambda:coordinate(uid,op,bearer=bearer,current_password=OLD,new_password=NEW,witness=w)))
    uid,old,bearer,proof=fixtures["concurrent"]
    ops=["logout:"+uuid4().hex for _ in range(2)]
    def call(op):
        try:return coordinate(uid,op,bearer=bearer,witness=w)
        except CoordinationRefused:return None
    result=q.parallel(*[lambda op=op:call(op) for op in ops])
    winners=[x for x in result if x is not None]
    q.check("concurrent_one_effect",len(winners)==1 and version(uid)==old.version+1)
    q.check("concurrent_confirm",confirm(winners[0]))
    uid,old,bearer,proof=fixtures["other"]
    q.check("other_unchanged",witness_matches_receipt(old,w) and version(uid)==old.version and User.objects.get(pk=uid).check_password(OLD))
    q.check("wrong_operation_recovery_refused",not confirm(Receipt(old.subject,1,old.version,"logout:"+uuid4().hex),recover=True))
    q.check("writer_confirm_denied",q.denied("qa_writer","SELECT qa_w.confirm('x',1,1,'x')"))
    try:q.src_sql("UPDATE qa_e16.receipt SET version=0")
    except Exception as e: denied=getattr(e.__cause__,"pgcode",None)=="42501"
    else:denied=False
    q.check("source_receipt_direct_dml_denied",denied)
    del os.environ[QA_FLAG]
    q.check("disabled_default",refused(lambda:coordinate(uid,"logout:"+uuid4().hex,bearer=bearer,witness=w)))
    print("LIMITATION: candidate not routed; restricted source role still reads user/profile ORM columns and can update native version/password directly.")
    print("LIMITATION: confirmer process uses fixture credentials, not production isolation. Double rollback and restoration control not newly qualified.")
    assert len(q.CHECKS)==32,len(q.CHECKS)
    print("E16_COORD_QA_PASS 32/32",flush=True)


if __name__=="__main__":run()
