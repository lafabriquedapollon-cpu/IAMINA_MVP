"""Execute inactive coordinator on two loopback PG16 databases only."""
import os
import sys
import subprocess
import json
import tempfile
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

from e16_confirm_worker import control_ready

User=get_user_model()
OLD="Synthetic-old-passphrase-2026!"
NEW="Synthetic-new-passphrase-2026!"
QA_FLAG="IAMINA_E16_COORDINATOR_QA"


class Witness:
    def observe(self,subject):
        f=q.witness(subject)
        return (f[0],f[1],f[2],f[4]) if f and control_ready(f[0]) else None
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
    CREATE TABLE qa_e16.receipt(uid bigint PRIMARY KEY,profile_id bigint NOT NULL,subject text UNIQUE NOT NULL,epoch bigint NOT NULL,version bigint NOT NULL,op text NOT NULL,write_xid text);
    CREATE VIEW qa_e16.committed AS SELECT r.uid,r.subject,r.epoch,r.version,r.op FROM qa_e16.receipt r JOIN public.{p} p ON p.id=r.profile_id AND p.patient_id=r.uid AND p.auth_token_version=r.version JOIN public.{u} u ON u.id=r.uid AND u.is_active;
    CREATE FUNCTION qa_e16.record(i bigint,s text,e bigint,v bigint,prev text,o text) RETURNS boolean
    LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
    IF i IS NULL OR s IS NULL OR e IS NULL OR v IS NULL OR prev IS NULL OR o IS NULL OR o=prev THEN RETURN false; END IF;
    UPDATE qa_e16.receipt r SET version=v+1,op=o,write_xid=pg_current_xact_id()::text
    WHERE r.uid=i AND r.subject=s AND r.epoch=e AND r.version=v AND r.op=prev
      AND EXISTS(SELECT 1 FROM public.{p} p WHERE p.id=r.profile_id AND p.patient_id=i AND p.auth_token_version=v+1);
    RETURN FOUND;
    END $$;
    REVOKE ALL ON ALL FUNCTIONS IN SCHEMA qa_e16 FROM PUBLIC;
    GRANT USAGE ON SCHEMA qa_e16 TO qa_source_writer,qa_commit_read;
    GRANT SELECT ON qa_e16.committed TO qa_source_writer,qa_commit_read;
    GRANT EXECUTE ON FUNCTION qa_e16.record(bigint,text,bigint,bigint,text,text) TO qa_source_writer;
    CREATE FUNCTION qa_e16.check_profile() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
    IF NEW.auth_token_version IS DISTINCT FROM OLD.auth_token_version THEN
      IF NEW.auth_token_version<>OLD.auth_token_version+1 OR NOT EXISTS(
       SELECT 1 FROM qa_e16.receipt r WHERE r.uid=NEW.patient_id AND r.profile_id=NEW.id
       AND r.version=NEW.auth_token_version AND r.write_xid=pg_current_xact_id()::text
      ) THEN RAISE EXCEPTION 'QA version requires atomic receipt' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
    END $$;
    CREATE FUNCTION qa_e16.check_password() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
    IF NEW.password IS DISTINCT FROM OLD.password AND NOT EXISTS(
      SELECT 1 FROM qa_e16.receipt r JOIN public.{p} p ON p.id=r.profile_id AND p.patient_id=r.uid AND p.auth_token_version=r.version
       WHERE r.uid=NEW.id AND r.write_xid=pg_current_xact_id()::text
       AND (r.op LIKE 'password:%' OR r.op LIKE 'reset:%')
    ) THEN RAISE EXCEPTION 'QA password requires atomic receipt' USING ERRCODE='23514'; END IF;
    RETURN NEW;
    END $$;
    REVOKE ALL ON FUNCTION qa_e16.check_profile(),qa_e16.check_password() FROM PUBLIC;
    RESET ROLE;
    CREATE CONSTRAINT TRIGGER qa_e16_version_receipt AFTER UPDATE ON {p} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION qa_e16.check_profile();
    CREATE CONSTRAINT TRIGGER qa_e16_password_receipt AFTER UPDATE ON {u} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION qa_e16.check_password();
    """)


def create(name):
    u=User.objects.create_user(username="qa-coord-"+name,password=OLD)
    p,_=BasePatientProfile.objects.get_or_create(patient=u)
    s=uuid4().hex
    q.src_sql("INSERT INTO qa_e16.receipt(uid,profile_id,subject,epoch,version,op) VALUES(%s,%s,%s,1,%s,'birth')",(u.pk,p.pk,s,p.auth_token_version))
    q.wsql("postgres","INSERT INTO qa_w.fence VALUES(%s,1,%s,'birth','birth',false)",(s,p.auth_token_version))
    return u.pk,Receipt(s,1,p.auth_token_version,"birth"),issue_native_token(u),default_token_generator.make_token(u)


def confirm(r, recover=False):
    # Separate process gets only read and confirm fixture credentials; no application credentials.
    env={k:v for k,v in os.environ.items() if k in ("PATH","DJANGO_SETTINGS_MODULE","PYTHONPATH","SYSTEMROOT")}
    env.update({QA_FLAG:"1","E16_READ_PASSWORD":"qa-read-fixture-only","E16_CONFIRM_PASSWORD":"qa-confirm-fixture-only","E16_CONTROL_PASSWORD":"qa-control-reader-fixture-only"})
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



def ctl_admin(stmt):
    with closing(psycopg2.connect(host="127.0.0.1",port=56432,dbname="iamina_e16_control",user="postgres",password="qa-control-admin-fixture-only",connect_timeout=3)) as db:
        with db,db.cursor() as c:
            c.execute(stmt)
            return c.fetchone() if c.description else None


def init_control():
    ctl_admin("""CREATE ROLE qa_control_reader LOGIN PASSWORD 'qa-control-reader-fixture-only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
        CREATE SCHEMA qa_control;
        CREATE TABLE qa_control.state(singleton boolean PRIMARY KEY CHECK(singleton),epoch bigint NOT NULL,held boolean NOT NULL);
        INSERT INTO qa_control.state VALUES(true,1,false);
        REVOKE ALL ON SCHEMA qa_control FROM PUBLIC;
        GRANT USAGE ON SCHEMA qa_control TO qa_control_reader;
        GRANT SELECT ON qa_control.state TO qa_control_reader;""")
    os.environ["E16_CONTROL_PASSWORD"]="qa-control-reader-fixture-only"


def archive(port, dbname, password, path):
    env={**os.environ,"PGPASSWORD":password,"PGCONNECT_TIMEOUT":"3"}
    subprocess.run(["pg_dump","-h","127.0.0.1","-p",str(port),"-U","postgres","-d",dbname,"-Fc","--no-owner","--no-privileges","-f",str(path)],env=env,check=True,timeout=40,capture_output=True)


def restore(port, dbname, password, path):
    with closing(psycopg2.connect(host="127.0.0.1",port=port,dbname="postgres",user="postgres",password=password,connect_timeout=3)) as db:
        db.autocommit=True
        with db.cursor() as c:
            from psycopg2 import sql
            c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
    env={**os.environ,"PGPASSWORD":password,"PGCONNECT_TIMEOUT":"3"}
    subprocess.run(["pg_restore","-h","127.0.0.1","-p",str(port),"-U","postgres","--exit-on-error","--single-transaction","--no-owner","--no-privileges","-d",dbname,str(path)],env=env,check=True,timeout=50,capture_output=True)


def restored_query(port, dbname, password, stmt, args):
    with closing(psycopg2.connect(host="127.0.0.1",port=port,dbname=dbname,user="postgres",password=password,connect_timeout=3)) as db:
        with db,db.cursor() as c:
            c.execute(stmt,args)
            return c.fetchone()


def direct_write_refused(statement,args):
    try:
        with transaction.atomic():
            q.src_sql(statement,args)
    except Exception as e:
        return getattr(e.__cause__,"pgcode",None)=="23514"
    return False


def run():
    assert connection.vendor=="postgresql" and connection.settings_dict["HOST"]=="127.0.0.1" and connection.settings_dict["NAME"]=="iamina_e16_source"
    connection.ensure_connection()
    q.check("pg16_distinct",160000<=connection.pg_version<170000 and 160000<=int(q.wsql("postgres","SHOW server_version_num")[0])<170000 and q.src_sql("SELECT system_identifier FROM pg_control_system()")[0]!=q.wsql("postgres","SELECT system_identifier FROM pg_control_system()")[0])
    q.check("empty_source",not User.objects.exists())
    setup()
    init_control()
    q.check("independent_control_cluster",ctl_admin("SELECT system_identifier FROM pg_control_system()")[0] not in (q.src_sql("SELECT system_identifier FROM pg_control_system()")[0],q.wsql("postgres","SELECT system_identifier FROM pg_control_system()")[0]))
    fixtures={k:create(k) for k in ("logout","password","reset","rollback","other","invalid","concurrent")}
    temp=tempfile.TemporaryDirectory()
    source_dump=Path(temp.name)/"source.dump"
    witness_dump=Path(temp.name)/"witness.dump"
    archive(5432,"iamina_e16_source","e16-source-fixture-only",source_dump)
    archive(55432,"iamina_e16_witness","e16-witness-fixture-only",witness_dump)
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
    p=connection.ops.quote_name(BasePatientProfile._meta.db_table)
    u=connection.ops.quote_name(User._meta.db_table)
    q.check("direct_version_write_without_receipt_refused",direct_write_refused(f"UPDATE {p} SET auth_token_version=auth_token_version+1 WHERE patient_id=%s",(uid,)))
    q.check("direct_password_write_without_receipt_refused",direct_write_refused(f"UPDATE {u} SET password=%s WHERE id=%s",("!synthetic-denied",uid)))
    q.check("direct_write_rollback_preserves_state",version(uid)==old.version and User.objects.get(pk=uid).check_password(OLD))
    q.check("record_without_mutation_refused",q.src_sql("SELECT qa_e16.record(%s,%s,%s,%s,%s,%s)",(uid,old.subject,old.epoch,old.version,old.operation,"logout:"+uuid4().hex))==(False,))
    with closing(psycopg2.connect(host="127.0.0.1",port=56432,dbname="iamina_e16_control",user="qa_control_reader",password="qa-control-reader-fixture-only",connect_timeout=3)) as db:
        try:
            with db,db.cursor() as c:c.execute("UPDATE qa_control.state SET held=false")
        except psycopg2.Error as e: control_denied=e.pgcode=="42501"
        else:control_denied=False
    q.check("control_reader_write_denied",control_denied)
    ruid,prior,_,_=fixtures["logout"]
    live=q.src_sql("SELECT subject,epoch,version,op FROM qa_e16.committed WHERE uid=%s",(ruid,))
    current=Receipt(*live)
    q.check("live_confirmation_before_hold",confirm(current))
    ctl_admin("UPDATE qa_control.state SET epoch=epoch+1,held=true WHERE singleton AND epoch=1 AND NOT held")
    q.check("hold_blocks_existing_confirmation",not confirm(current) and not control_ready(1))
    q.check("hold_blocks_new_coordination",refused(lambda:coordinate(uid,"logout:"+uuid4().hex,bearer=bearer,witness=w)))
    restore(5432,"iamina_e16_restored_source","e16-source-fixture-only",source_dump)
    restore(55432,"iamina_e16_restored_witness","e16-witness-fixture-only",witness_dump)
    sr=restored_query(5432,"iamina_e16_restored_source","e16-source-fixture-only","SELECT subject,epoch,version,op FROM qa_e16.committed WHERE uid=%s",(ruid,))
    wr=restored_query(55432,"iamina_e16_restored_witness","e16-witness-fixture-only","SELECT epoch,version,op,pending FROM qa_w.fence WHERE subject=%s",(prior.subject,))
    q.check("real_joint_old_snapshots_match",sr==(prior.subject,prior.epoch,prior.version,prior.operation) and wr==(prior.epoch,prior.version,prior.operation,False))
    q.check("restored_old_epoch_veto",not control_ready(sr[1]) and ctl_admin("SELECT epoch,held FROM qa_control.state")== (2,True))
    q.check("no_auto_reopen",not confirm(current) and not confirm(prior,recover=True))
    temp.cleanup()
    del os.environ[QA_FLAG]
    q.check("disabled_default",refused(lambda:coordinate(uid,"logout:"+uuid4().hex,bearer=bearer,witness=w)))
    print("LIMITATION: additive deferred constraints require coherent receipt; trusted source writer can still construct a coherent mutation. No malicious-writer authentication proof.")
    print("LIMITATION: three clusters on one runner, restored copies not runtime; controlled HOLD/epoch is tested, reconciliation/reopening and silent rollback of control domain are not.")
    assert len(q.CHECKS)==44,len(q.CHECKS)
    print("E16_COORD_QA_PASS 44/44",flush=True)


if __name__=="__main__":run()
