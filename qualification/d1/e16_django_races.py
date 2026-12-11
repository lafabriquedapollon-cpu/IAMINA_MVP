"""QA only. No HTTP, admission, clinical data or real credentials. Synthetic password operations
use exact product functions; bearer issuance and request session update are replaced by inert observers."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import e16_tx_pg16 as q
from contextlib import closing
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.db import connection, transaction
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from ninja.errors import HttpError
from core.api.v1 import auth
from core.models import BasePatientProfile
from core.native_auth import revoke_native_tokens
import psycopg2
User=get_user_model()
OLD="Synthetic-old-passphrase-2026!"
NEW=("Synthetic-replacement-alpha-2026!","Synthetic-replacement-beta-2026!")
def make(name):
    u=User.objects.create_user(username="qa-race-"+name,password=OLD)
    p,_=BasePatientProfile.objects.get_or_create(patient=u)
    return u.pk,p.auth_token_version
def version(uid):
    return BasePatientProfile.objects.get(patient_id=uid).auth_token_version
def invoke(uid,kind,new,proof=None,locked=False):
    def body(u):
        if kind=="password":
            return auth.set_native_password(SimpleNamespace(user=u,session={}),auth.SetPasswordRequest(current_password=OLD,new_password=new))
        return auth.confirm_password_reset(None,auth.PasswordResetConfirmRequest(uid=urlsafe_base64_encode(force_bytes(uid)),token=proof,new_password=new))
    try:
        if locked:
            with transaction.atomic():
                body(User.objects.select_for_update().get(pk=uid))
        else:
            body(User.objects.get(pk=uid))
        return "ok"
    except HttpError as e:
        return str(e.status_code)
def race(kind,locked):
    uid,v=make(kind+("-locked" if locked else "-baseline"))
    proof=default_token_generator.make_token(User.objects.get(pk=uid)) if kind=="reset" else None
    if locked:
        result=q.parallel(*[lambda n=n:invoke(uid,kind,n,proof,True) for n in NEW])
    else:
        # Scheduling seam only: both actual validation calls finish before either write.
        gate=Barrier(2); original=auth.validate_password
        def synchronize(*a,**kw):
            result=original(*a,**kw);gate.wait(timeout=15);return result
        with patch.object(auth,"validate_password",synchronize):
            result=q.parallel(*[lambda n=n:invoke(uid,kind,n,proof,False) for n in NEW])
    return result,version(uid)-v,uid
def independent(uid):
    with closing(psycopg2.connect(host="127.0.0.1",port=5432,dbname="iamina_e16_source",user="qa_commit_read",password="qa-read-fixture-only",connect_timeout=3,options="-c statement_timeout=5000")) as db:
        with db,db.cursor() as c:
            c.execute("SELECT subject,epoch,version,op FROM qa_committed WHERE uid=%s",(uid,))
            return c.fetchone()
def confirm(uid,expected):
    actual=independent(uid)
    if actual!=expected:return False
    with closing(psycopg2.connect(host="127.0.0.1",port=55432,dbname="iamina_e16_witness",user="qa_confirmer",password="qa-confirm-fixture-only",connect_timeout=3,options="-c statement_timeout=5000")) as db:
        with db,db.cursor() as c:
            c.execute("SELECT qa_w.confirm(%s,%s,%s,%s)",actual)
            return c.fetchone()[0]
def run():
    assert connection.vendor=="postgresql" and connection.settings_dict["HOST"]=="127.0.0.1" and connection.settings_dict["NAME"]=="iamina_e16_source" and int(connection.settings_dict["PORT"])==5432
    connection.ensure_connection()
    q.check("source_pg16",160000<=connection.pg_version<170000)
    q.check("witness_pg16",160000<=int(q.wsql("postgres","SHOW server_version_num")[0])<170000)
    q.check("distinct_clusters",q.src_sql("SELECT system_identifier FROM pg_control_system()")[0]!=q.wsql("postgres","SELECT system_identifier FROM pg_control_system()")[0])
    q.check("empty_source",not User.objects.exists())
    # No actual bearer generated; existing auth and credential checks are unchanged.
    with patch.object(auth,"issue_native_token",lambda u:"QA-NON-AUTHORIZING"),patch.object(auth,"update_session_auth_hash",lambda *a:None):
        for kind in ("password","reset"):
            r,d,uid=race(kind,False)
            q.check("counterexample_"+kind+"_baseline_two_success",r==["ok","ok"] and d==2)
            r,d,uid=race(kind,True)
            q.check("locked_"+kind+"_one_success",sorted(r)==(["401","ok"] if kind=="password" else ["400","ok"]) and d==1)
            q.check("locked_"+kind+"_old_credential_invalid",not User.objects.get(pk=uid).check_password(OLD))
    q.wsql("postgres",q.DDL)
    q.wsql("postgres","CREATE ROLE qa_confirmer LOGIN PASSWORD 'qa-confirm-fixture-only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS; GRANT USAGE ON SCHEMA qa_w TO qa_confirmer; REVOKE EXECUTE ON FUNCTION qa_w.confirm(text,bigint,bigint,text) FROM qa_writer; GRANT EXECUTE ON FUNCTION qa_w.confirm(text,bigint,bigint,text) TO qa_confirmer")
    table=connection.ops.quote_name(BasePatientProfile._meta.db_table)
    col=connection.ops.quote_name(BasePatientProfile._meta.get_field("patient").column)
    q.src_sql("CREATE TABLE qa_receipt(uid bigint PRIMARY KEY,subject text UNIQUE NOT NULL,epoch bigint NOT NULL,op text NOT NULL)")
    q.src_sql(f"CREATE VIEW qa_committed AS SELECT r.uid,r.subject,r.epoch,p.auth_token_version AS version,r.op FROM qa_receipt r JOIN {table} p ON p.{col}=r.uid")
    q.src_sql("CREATE ROLE qa_commit_read LOGIN PASSWORD 'qa-read-fixture-only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS; REVOKE CREATE ON SCHEMA public FROM PUBLIC; GRANT SELECT ON qa_committed TO qa_commit_read")
    uid,v=make("commit"); other,ov=make("other")
    s="C#1"; q.src_sql("INSERT INTO qa_receipt VALUES(%s,%s,1,'birth')",(uid,s))
    q.wsql("postgres","INSERT INTO qa_w.fence VALUES(%s,1,%s,'birth','birth',false)",(s,v))
    q.check("reader_initial_projection",independent(uid)==(s,1,v,"birth"))
    q.check("writer_cannot_confirm",q.denied("qa_writer","SELECT qa_w.confirm('C#1',1,0,'x')"))
    q.check("reserve",q.reserve(s,1,v,"birth","op1"))
    target=(s,1,v+1,"op1")
    try:
        with transaction.atomic():
            u=User.objects.select_for_update().get(pk=uid)
            assert revoke_native_tokens(u)==v+1
            q.src_sql("UPDATE qa_receipt SET op='op1' WHERE uid=%s",(uid,))
            q.check("uncommitted_projection_invisible",independent(uid)==(s,1,v,"birth"))
            q.check("premature_confirmation_refused",not confirm(uid,target))
            raise q.SimulatedCrash()
    except q.SimulatedCrash:pass
    q.check("rollback_preserves_source",independent(uid)==(s,1,v,"birth"))
    q.check("pending_survives_rollback",q.witness(s)[4] and not confirm(uid,target))
    with transaction.atomic(durable=True):
        q.src_sql("SET LOCAL synchronous_commit=on")
        u=User.objects.select_for_update().get(pk=uid)
        assert revoke_native_tokens(u)==v+1
        q.src_sql("UPDATE qa_receipt SET op='op1' WHERE uid=%s",(uid,))
    q.check("committed_projection_visible",independent(uid)==target)
    q.check("commit_without_ack_pending",q.witness(s)[4])
    connection.close()
    q.check("recover_confirmation_after_reconnect",confirm(uid,target))
    q.check("confirmation_replay_no_mutation",not confirm(uid,target) and not q.witness(s)[4])
    q.check("source_version_exactly_once",version(uid)==v+1)
    q.check("other_subject_unchanged",version(other)==ov)
    with closing(psycopg2.connect(host="127.0.0.1",port=5432,dbname="iamina_e16_source",user="qa_commit_read",password="qa-read-fixture-only",connect_timeout=3)) as db:
        def denied(stmt):
            try:
                with db,db.cursor() as c:c.execute(stmt)
            except psycopg2.Error as e:return e.pgcode=="42501"
            return False
        q.check("reader_password_table_denied",denied("SELECT password FROM auth_user"))
        q.check("reader_receipt_write_denied",denied("UPDATE qa_receipt SET op='bad'"))
    print("LIMITATION: baseline double success is a reproduced defect, not safety PASS; locked wrapper QA only.")
    print("LIMITATION: independent DB read and split roles do not cryptographically attest to witness; confirmer trusted.")
    print("LIMITATION: no HTTP, no bearer, no clinical grant, no runtime role qualification or physical disaster.")
    assert len(q.CHECKS)==25,len(q.CHECKS)
    print("E16_RACE_QA_PASS 25/25",flush=True)
if __name__=="__main__":run()
