"""Controlled recovery qualification; restored copies are never routed or reopened.
Trusted operator, quiescent synthetic databases, independent control remains intact.
No real credentials, access grants, or reactivation.
"""
import os
import sys
import hashlib
import tempfile
from pathlib import Path
from contextlib import contextmanager, closing
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parent))
import e16_coordinator_pg16 as h
from e16_tx_pg16 import check, CHECKS
from core.d1_revocation_coordinator import coordinate, Receipt
from core.native_auth import verify_native_token, NativeTokenError
from django.contrib.auth.hashers import make_password
from django.db import connection, connections
from psycopg2.extras import Json
import psycopg2

SOURCE="iamina_e16_restored_source"
WITNESS="iamina_e16_restored_witness"
SP="e16-source-fixture-only"
WP="e16-witness-fixture-only"
CP="qa-control-admin-fixture-only"

@contextmanager
def db(port,name,password,role="postgres"):
    with closing(psycopg2.connect(host="127.0.0.1",port=port,dbname=name,user=role,password=password,
                                  connect_timeout=3,options="-c lock_timeout=4000 -c statement_timeout=10000")) as d:
        with d,d.cursor() as c:
            c.execute("SELECT current_database(),current_user,current_setting('server_version_num')::int")
            a,b,v=c.fetchone()
            if (a,b)!=(name,role) or not 160000<=v<170000:
                raise RuntimeError("QA database boundary")
            c.execute("SET LOCAL synchronous_commit=on")
            yield c

def binding(uid,profile):
    return hashlib.sha256(f"E16-QA:{uid}:{profile}".encode()).hexdigest()

def recovery_op(subject,epoch,version):
    return "reset:"+hashlib.sha256(f"E16-QA-RECOVERY:{subject}:{epoch}:{version}".encode()).hexdigest()[:32]

def install_plan():
    # Must be called after HOLD, after all synthetic writers have finished.
    with db(56432,"iamina_e16_control",CP) as c:
        c.execute("SELECT epoch,held FROM qa_control.state FOR UPDATE")
        assert c.fetchone()==(2,True)
        c.execute("""CREATE TABLE qa_control.plan(subject text PRIMARY KEY, epoch bigint NOT NULL,
                   floor bigint NOT NULL, binding text, retired boolean NOT NULL, ops jsonb NOT NULL,
                   target_op text NOT NULL, done boolean NOT NULL DEFAULT false)""")
        with db(5432,"iamina_e16_source",SP) as s:
            s.execute("""SELECT r.subject,r.uid,r.profile_id,p.auth_token_version,u.is_active
                FROM qa_e16.receipt r LEFT JOIN core_basepatientprofile p ON p.id=r.profile_id AND p.patient_id=r.uid
                LEFT JOIN auth_user u ON u.id=r.uid""")
            source={a:(b,d,e,f) for a,b,d,e,f in s.fetchall()}
        with db(55432,"iamina_e16_witness",WP) as w:
            w.execute("SELECT subject,version FROM qa_w.fence")
            floors=dict(w.fetchall())
            w.execute("SELECT subject,op FROM qa_w.ops ORDER BY subject,op")
            history={}
            for sub,op in w.fetchall():history.setdefault(sub,[]).append(op)
        assert set(source)<=set(floors)
        for subject,version in floors.items():
            row=source.get(subject)
            retired=row is None or row[2] is None or row[3] is not True
            floor=max(version,row[2] if row and row[2] is not None else 0)
            assert 0<=floor<100
            c.execute("INSERT INTO qa_control.plan(subject,epoch,floor,binding,retired,ops,target_op) VALUES(%s,2,%s,%s,%s,%s,%s)",
                      (subject,floor,binding(*row[:2]) if row else None,retired,Json(history.get(subject,[])),recovery_op(subject,2,floor+1)))
        c.execute("GRANT SELECT ON qa_control.plan TO qa_control_reader")

def quarantine_all():
    # Deny all restored accounts first. No reactivation in this procedure.
    with db(5432,SOURCE,SP) as c:
        c.execute("UPDATE auth_user SET is_active=false WHERE is_active")
        c.execute("SELECT count(*) FROM auth_user WHERE is_active")
        assert c.fetchone()==(0,)

def recover(subject, fail_after_source=False):
    """Administrative QA recovery only, under intact independent HOLD.
    Returns metadata completion, not authorization. No secret or credential replay.
    """
    if os.environ.get(h.QA_FLAG)!="1": return False
    with db(56432,"iamina_e16_control",CP) as ctl:
        ctl.execute("SELECT epoch,held FROM qa_control.state FOR SHARE")
        if ctl.fetchone()!=(2,True):return False
        ctl.execute("SELECT epoch,floor,binding,retired,ops,target_op,done FROM qa_control.plan WHERE subject=%s FOR UPDATE",(subject,))
        plan=ctl.fetchone()
        if not plan:return False
        epoch,floor,anchor,retired,ops,target,done=plan
        if retired:return False
        # Serial plan lock, durable source progress, exact predecessor. The
        # original additive +1 constraint stays enabled; each step commits.
        with db(5432,SOURCE,SP) as c:
            c.execute("""SELECT r.uid,r.profile_id,r.epoch,r.version,r.op,p.auth_token_version,u.is_active,u.password
              FROM qa_e16.receipt r JOIN core_basepatientprofile p ON p.id=r.profile_id AND p.patient_id=r.uid
              JOIN auth_user u ON u.id=r.uid WHERE r.subject=%s""",(subject,))
            row=c.fetchone()
        if row is None:return False
        uid,pid,e,v,op,pv,active,pw=row
        if active or binding(uid,pid)!=anchor or pv!=v or v>floor+1:return False
        if e not in (1,epoch):return False
        if e==epoch:
            if (v,op)!=(floor+1,target) or not pw.startswith("!"):return False
        else:
            if done or v>=floor+1:return False
            for next_v in range(v+1,floor+2):
                next_op=recovery_op(subject,epoch,next_v)
                with db(5432,SOURCE,SP) as c:
                    c.execute("SELECT is_active FROM auth_user WHERE id=%s FOR UPDATE",(uid,))
                    if c.fetchone()!=(False,):raise RuntimeError("QA HOLD lost")
                    c.execute("SELECT auth_token_version FROM core_basepatientprofile WHERE id=%s AND patient_id=%s FOR UPDATE",(pid,uid))
                    if c.fetchone()!=(next_v-1,):raise RuntimeError("QA predecessor mismatch")
                    c.execute("UPDATE core_basepatientprofile SET auth_token_version=%s WHERE id=%s",(next_v,pid))
                    c.execute("SELECT qa_e16.record(%s,%s,1,%s,%s,%s)",(uid,subject,next_v-1,op,next_op))
                    if c.fetchone()!=(True,):raise RuntimeError("QA receipt mismatch")
                    if next_v==floor+1:
                        c.execute("UPDATE auth_user SET password=%s WHERE id=%s",(make_password(None),uid))
                        c.execute("UPDATE qa_e16.receipt SET epoch=%s WHERE subject=%s AND op=%s",(epoch,subject,target))
                        assert c.rowcount==1
                op=next_op
        if fail_after_source:raise RuntimeError("synthetic interruption after source")
        with db(55432,WITNESS,WP) as w:
            w.execute("SELECT epoch,version,op,pending FROM qa_w.fence WHERE subject=%s FOR UPDATE",(subject,))
            old=w.fetchone()
            if old is None or old[1]>floor+1 or old[0] not in (1,epoch):return False
            if old[0]==epoch and old!=(epoch,floor+1,target,True):return False
            if done and old!=(epoch,floor+1,target,True):return False
            for oldop in [*ops,target]:
                w.execute("INSERT INTO qa_w.ops(subject,op) VALUES(%s,%s) ON CONFLICT DO NOTHING",(subject,oldop))
            w.execute("UPDATE qa_w.fence SET epoch=%s,version=%s,previous=op,op=%s,pending=true WHERE subject=%s AND epoch=1",
                      (epoch,floor+1,target,subject))
        ctl.execute("UPDATE qa_control.plan SET done=true WHERE subject=%s AND NOT done",(subject,))
        return True

def source_state(subject):
    with db(5432,SOURCE,SP) as c:
        c.execute("""SELECT r.epoch,r.version,r.op,p.auth_token_version,u.is_active,u.password
                    FROM qa_e16.receipt r JOIN core_basepatientprofile p ON p.id=r.profile_id
                    JOIN auth_user u ON u.id=r.uid WHERE r.subject=%s""",(subject,))
        return c.fetchone()

def witness_state(subject):
    with db(55432,WITNESS,WP) as c:
        c.execute("SELECT epoch,version,op,pending FROM qa_w.fence WHERE subject=%s",(subject,))
        return c.fetchone()

def plan_state(subject):
    with db(56432,"iamina_e16_control",CP) as c:
        c.execute("SELECT floor,target_op,done,retired FROM qa_control.plan WHERE subject=%s",(subject,))
        return c.fetchone()

def run():
    assert connection.settings_dict["HOST"]=="127.0.0.1" and connection.settings_dict["NAME"]=="iamina_e16_source"
    connection.ensure_connection()
    check("empty_pg16_source",160000<=connection.pg_version<170000 and not h.User.objects.exists())
    h.setup();h.init_control()
    check("three_distinct_clusters",len({h.q.src_sql("SELECT system_identifier FROM pg_control_system()")[0],h.q.wsql("postgres","SELECT system_identifier FROM pg_control_system()")[0],h.ctl_admin("SELECT system_identifier FROM pg_control_system()")[0]})==3)
    fixtures={k:h.create(k) for k in ("confirmed","pending","retired")}
    with tempfile.TemporaryDirectory() as temp:
        sd=Path(temp)/"source.dump";wd=Path(temp)/"witness.dump"
        h.archive(5432,"iamina_e16_source",SP,sd);h.archive(55432,"iamina_e16_witness",WP,wd)
        h.switch("qa_source_writer","qa-source-writer-fixture-only")
        os.environ[h.QA_FLAG]="1"
        w=h.Witness()
        a,ao,at,_=fixtures["confirmed"];b,bo,bt,_=fixtures["pending"];r,ro,_,_=fixtures["retired"]
        aop="logout:"+uuid4().hex
        ar=coordinate(a,aop,bearer=at,witness=w)
        check("confirmed_before_restore",h.confirm(ar))
        bop="logout:"+uuid4().hex
        check("pending_floor_without_source_commit",w.reserve(bo,bop) and h.version(b)==bo.version)
        h.switch("postgres",SP)
        h.User.objects.filter(pk=r).update(is_active=False)
        h.ctl_admin("UPDATE qa_control.state SET epoch=2,held=true WHERE singleton AND epoch=1 AND NOT held")
        install_plan()
        check("plan_floor_includes_pending",plan_state(ao.subject)[0]==ao.version+1 and plan_state(bo.subject)[0]==bo.version+1)
        check("retirement_captured",plan_state(ro.subject)[3])
        h.restore(5432,SOURCE,SP,sd);h.restore(55432,WITNESS,WP,wd)
        check("actual_old_source_and_witness",source_state(ao.subject)[:4]==(1,ao.version,"birth",ao.version) and witness_state(ao.subject)==(1,ao.version,"birth",False))
        quarantine_all()
        check("restored_accounts_quarantined",all(not source_state(x[1].subject)[4] for x in fixtures.values()))
        check("unknown_subject_refused",not recover(uuid4().hex))
        check("retired_subject_not_reactivated",not recover(ro.subject) and not source_state(ro.subject)[4])
        try:recover(ao.subject,fail_after_source=True)
        except RuntimeError as exc:check("interruption_after_source",str(exc)=="synthetic interruption after source")
        else:raise AssertionError("missing interruption")
        sa=source_state(ao.subject);fa,opa,done,_=plan_state(ao.subject)
        check("source_progress_durable",sa[:4]==(2,fa+1,opa,fa+1) and not sa[4] and sa[5].startswith("!"))
        check("interruption_keeps_plan_pending",not done and witness_state(ao.subject)[0]==1)
        check("resume_without_second_source_mutation",recover(ao.subject) and source_state(ao.subject)==sa)
        check("witness_floor_reconciled_pending",witness_state(ao.subject)==(2,fa+1,opa,True))
        check("retry_idempotent",recover(ao.subject) and source_state(ao.subject)==sa and plan_state(ao.subject)[2])
        check("pending_subject_recovery",recover(bo.subject))
        fb,opb,doneb,_=plan_state(bo.subject)
        sb=source_state(bo.subject)
        check("pending_floor_never_reused",sb[:4]==(2,fb+1,opb,fb+1) and not sb[4] and sb[5].startswith("!") and doneb)
        with db(55432,WITNESS,WP) as c:
            c.execute("SELECT subject,op FROM qa_w.ops WHERE op IN (%s,%s)",(aop,bop))
            check("post_backup_operation_history_preserved",set(c.fetchall())=={(ao.subject,aop),(bo.subject,bop)})
        check("hold_never_cleared",h.ctl_admin("SELECT epoch,held FROM qa_control.state")== (2,True))
        check("no_confirmation_of_old_or_new_epoch",not h.confirm(ar) and not h.control_ready(2))
        with db(56432,"iamina_e16_control","qa-control-reader-fixture-only",role="qa_control_reader") as c:
            try:c.execute("UPDATE qa_control.plan SET done=false")
            except psycopg2.Error as e:check("reader_cannot_modify_plan",e.pgcode=="42501")
            else:raise AssertionError("reader modified plan")
        # Exact native verification on the restored, quarantined copy. No token issued.
        connections.close_all();connection.settings_dict["NAME"]=SOURCE;connection.ensure_connection()
        try:
            for token in (at,bt):
                try:verify_native_token(token)
                except NativeTokenError:pass
                else:raise AssertionError("old bearer accepted")
            check("old_native_bearers_refused_on_restored_copy",True)
        finally:
            connections.close_all();connection.settings_dict["NAME"]="iamina_e16_source"
        check("live_source_unchanged_by_restore",h.version(a)==ar.version and h.version(b)==bo.version)
        del os.environ[h.QA_FLAG]
        check("disabled_recovery_refused",not recover(ao.subject))
    print("LIMITATION: administrative QA recovery; no reopening or actual runtime replacement; no distributed drain, compromised administrator or silent loss of control plane qualification.")
    assert len(CHECKS)==25,len(CHECKS)
    print("E16_RECONCILE_QA_PASS 25/25",flush=True)

if __name__=="__main__":run()
