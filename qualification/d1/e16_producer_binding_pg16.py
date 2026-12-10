"""Direct function binding qualification only. No HTTP, no admission or token issuance."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.db import connection
sys.path.insert(0,str(Path(__file__).resolve().parent))
import e16_coordinator_pg16 as h
from ninja.errors import HttpError
from e16_tx_pg16 import check, CHECKS
from core.api.v1 import auth
from core.d1_revocation_coordinator import bind_qa_producers, Receipt
from core.native_auth import verify_native_token, NativeTokenError

def request(uid, bearer):
    return SimpleNamespace(user=h.User.objects.get(pk=uid), headers={"Authorization":"Bearer "+bearer}, session={})

def call(kind, fixture):
    uid,old,bearer,proof=fixture
    req=request(uid,bearer)
    if kind=="logout":return auth.logout_native(req)
    if kind=="password":return auth.set_native_password(req,auth.SetPasswordRequest(current_password=h.OLD,new_password=h.NEW))
    return auth.confirm_password_reset(None,auth.PasswordResetConfirmRequest(uid=urlsafe_base64_encode(force_bytes(uid)),token=proof,new_password=h.NEW))

def refused(fn, code=503):
    try:fn()
    except HttpError as e:return e.status_code==code
    return False

def revoked(token):
    try:verify_native_token(token)
    except NativeTokenError:return True
    return False

def run():
    assert connection.settings_dict["HOST"]=="127.0.0.1" and connection.settings_dict["NAME"]=="iamina_e16_source"
    connection.ensure_connection()
    check("pg16_empty_source",160000<=connection.pg_version<170000 and not h.User.objects.exists())
    h.setup();h.init_control()
    check("three_clusters",len({h.q.src_sql("SELECT system_identifier FROM pg_control_system()")[0],h.q.wsql("postgres","SELECT system_identifier FROM pg_control_system()")[0],h.ctl_admin("SELECT system_identifier FROM pg_control_system()")[0]})==3)
    fixtures={k:h.create(k) for k in ("logout","password","reset","fail_logout","fail_password","fail_reset","lost","other","missing","bad","false_ack","divergence","held")}
    h.switch("qa_source_writer","qa-source-writer-fixture-only")
    os.environ[h.QA_FLAG]="1"
    w=h.Witness()
    effects=[];confirmed=[];pending=[]
    def actual_confirm(r):
        assert not connection.in_atomic_block and not effects
        assert w.observe(r.subject)==(r.epoch,r.version,r.operation,True)
        assert h.confirm(r)
        confirmed.append(r)
        return True
    def lost_confirm(r):
        pending.append(r)
        return False
    def issue(u):
        assert confirmed and h.version(u.pk)==confirmed[-1].version
        effects.append("issue")
        return "QA-NON-AUTHORIZING"
    def session(*args):effects.append("session")
    def logout(*args):effects.append("logout")
    with patch.object(auth,"issue_native_token",issue),patch.object(auth,"update_session_auth_hash",session),patch.object(auth,"logout",logout):
        check("missing_binding_no_fallback",refused(lambda:call("password",fixtures["missing"])) and h.version(fixtures["missing"][0])==fixtures["missing"][1].version)
        for kind in ("logout","password","reset"):
            fixture=fixtures[kind];uid,old,token,_=fixture
            effects.clear();confirmed.clear()
            with bind_qa_producers(w,actual_confirm):
                result=call(kind,fixture)
            check(kind+"_confirmed_before_success",len(confirmed)==1 and confirmed[0].version==old.version+1 and h.version(uid)==old.version+1 and revoked(token))
            check(kind+"_effects_after_confirm",effects==({"logout":["logout"],"password":["session","issue"],"reset":[]}[kind]) and (result.get("access_token")=="QA-NON-AUTHORIZING" if kind=="password" else "detail" in result))
        for kind in ("logout","password","reset"):
            fixture=fixtures["fail_"+kind];uid,old,token,_=fixture
            effects.clear();pending.clear()
            with bind_qa_producers(w,lost_confirm):
                check(kind+"_no_success_without_confirmation",refused(lambda:call(kind,fixture)))
            check(kind+"_committed_pending_no_issue",len(pending)==1 and h.version(uid)==old.version+1 and w.observe(old.subject)[3] and effects==(["logout"] if kind=="logout" else []))
        uid,old,token,_=fixtures["lost"]
        effects.clear()
        def ack_lost(r):
            pending.append(r)
            assert h.confirm(r)
            raise RuntimeError("synthetic lost acknowledgement")
        with bind_qa_producers(w,ack_lost):
            check("lost_ack_no_success",refused(lambda:call("password",fixtures["lost"])) and not effects)
        check("lost_ack_reconcile_without_mutation",h.confirm(pending[-1],recover=True) and h.version(uid)==old.version+1)
        uid,old,token,_=fixtures["bad"]
        with bind_qa_producers(w,actual_confirm):
            check("wrong_password_refused",refused(lambda:auth.set_native_password(request(uid,token),auth.SetPasswordRequest(current_password="wrong",new_password=h.NEW))) and h.version(uid)==old.version)
            check("session_only_refused",refused(lambda:auth.set_native_password(SimpleNamespace(user=h.User.objects.get(pk=uid),headers={},session={}),auth.SetPasswordRequest(current_password=h.OLD,new_password=h.NEW)),401))
            req=request(uid,fixtures["other"][2])
            check("conflicting_principals_refused",refused(lambda:auth.logout_native(req),401))
        uid,old,token,_=fixtures["false_ack"]
        effects.clear()
        with bind_qa_producers(w,lambda receipt:True):
            check("false_ack_without_witness_confirmation_refused",refused(lambda:call("password",fixtures["false_ack"])) and not effects and w.observe(old.subject)[3])
        uid,old,token,_=fixtures["divergence"]
        effects.clear()
        def diverge(r):
            assert h.confirm(r)
            # Control transitions before route can finalize. No actual restoration.
            h.ctl_admin("UPDATE qa_control.state SET epoch=2,held=true WHERE singleton AND epoch=1")
            return True
        with bind_qa_producers(w,diverge):
            check("hold_after_confirmation_vetoes_response",refused(lambda:call("password",fixtures["divergence"])) and not effects)
        uid,old,token,_=fixtures["held"]
        with bind_qa_producers(w,actual_confirm):
            check("held_prevents_mutation",refused(lambda:call("reset",fixtures["held"])) and h.version(uid)==old.version)
        uid,old,token,_=fixtures["other"]
        check("other_subject_unchanged",h.version(uid)==old.version and not revoked(token) and h.User.objects.get(pk=uid).check_password(h.OLD))
        check("control_stays_held",h.ctl_admin("SELECT epoch,held FROM qa_control.state")== (2,True))
    del os.environ[h.QA_FLAG]
    check("binding_context_cleared",not auth.qa_requested())
    print("LIMITATION: direct Python route functions only; QA binding, native-only, inert token/session observers; no production transport or admission. HOLD checks are not atomic cross-domain fencing.")
    assert len(CHECKS)==26,len(CHECKS)
    print("E16_PRODUCER_QA_PASS 26/26",flush=True)

if __name__=="__main__":run()
