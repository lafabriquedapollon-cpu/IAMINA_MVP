"""Synthetic PostgreSQL quarantine sign-out regression tests."""
import pytest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.db import close_old_connections, connections, DatabaseError
from django.test import Client, override_settings
from core.models import BasePatientProfile
from core.native_auth import issue_native_token, revoke_native_tokens

pytestmark=pytest.mark.django_db(transaction=True)

@pytest.fixture(autouse=True)
def _patch_firebase_auth():
    yield

@pytest.fixture(autouse=True)
def quarantine_mode():
    with override_settings(IAMINA_D1_HTTP_MODE="quarantine"):
        yield


def pair():
    a=User.objects.create_user(username="qa-a")
    b=User.objects.create_user(username="qa-b")
    return a,b,issue_native_token(a),issue_native_token(b)

def versions(a,b):
    return tuple(BasePatientProfile.objects.get(patient=x).auth_token_version for x in (a,b))

def post(token=None,client=None):
    client=client or Client()
    return client.post("/api/v1/auth/logout",**({"HTTP_AUTHORIZATION":"Bearer "+token} if token else {}))

def test_quarantine_bearer_isolation_and_replay():
    a,b,ta,tb=pair()
    before=versions(a,b)
    assert post(ta).status_code==200
    assert versions(a,b)==(before[0]+1,before[1])
    assert post(ta).status_code==401
    assert versions(a,b)==(before[0]+1,before[1])
    assert post(tb).status_code==200
    assert versions(a,b)==(before[0]+1,before[1]+1)

def test_cookie_session_isolation():
    a,b,ta,tb=pair()
    ca,cb=Client(),Client()
    ca.force_login(a);cb.force_login(b)
    ka,kb=ca.session.session_key,cb.session.session_key
    before=versions(a,b)
    assert post(client=ca).status_code==200
    assert not Session.objects.filter(session_key=ka).exists()
    assert Session.objects.filter(session_key=kb).exists()
    assert versions(a,b)==(before[0]+1,before[1])

def test_conflict_and_invalid_bearer_no_mutation():
    a,b,ta,tb=pair()
    cb=Client();cb.force_login(b)
    before=versions(a,b)
    assert post(ta,cb).status_code==401
    assert post(ta+"tampered").status_code==401
    assert versions(a,b)==before

def test_expired_bearer_no_mutation():
    a,b,ta,tb=pair()
    before=versions(a,b)
    with override_settings(NATIVE_AUTH_TOKEN_MAX_AGE_SECONDS=-1):
        assert post(ta).status_code==401
    assert versions(a,b)==before

def test_anonymous_no_profile_creation():
    before=BasePatientProfile.objects.count()
    assert post().status_code==200
    assert post().status_code==200
    assert BasePatientProfile.objects.count()==before

def test_absent_profile_no_fabrication():
    a=User.objects.create_user(username="qa-missing")
    BasePatientProfile.objects.filter(patient=a).delete()
    c=Client();c.force_login(a)
    assert not BasePatientProfile.objects.filter(patient=a).exists()
    key=c.session.session_key
    response=post(client=c)
    assert response.status_code==503
    assert response.json()=={"detail":"Sign-out incomplete"}
    assert not BasePatientProfile.objects.filter(patient=a).exists()
    assert not Session.objects.filter(session_key=key).exists()

def test_session_failure_no_false_success_and_monotone_revocation(monkeypatch):
    a,b,ta,tb=pair()
    c=Client(raise_request_exception=False);c.force_login(a)
    key=c.session.session_key
    before=versions(a,b)
    def fail(_request):
        raise DatabaseError("synthetic session destruction failure")
    with monkeypatch.context() as m:
        m.setattr("core.api.v1.auth.logout",fail)
        response=post(ta,c)
    assert response.status_code==503
    assert response.json()=={"detail":"Sign-out incomplete"}
    assert versions(a,b)==(before[0]+1,before[1])
    assert Session.objects.filter(session_key=key).exists()
    assert post(ta).status_code==401
    assert post(client=c).status_code==200
    assert versions(a,b)==(before[0]+2,before[1])
    assert not Session.objects.filter(session_key=key).exists()

def test_parallel_revoke_same_principal_no_lost_increment():
    a,b,ta,tb=pair()
    before=versions(a,b)
    def run():
        close_old_connections()
        try:
            return revoke_native_tokens(User.objects.get(pk=a.pk))
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=[f.result(timeout=15) for f in [pool.submit(run),pool.submit(run)]]
    assert sorted(results)==[before[0]+1,before[0]+2]
    assert versions(a,b)==(before[0]+2,before[1])

def test_revocation_database_failure_explicit_and_no_false_success(monkeypatch):
    from django.db.models.query import QuerySet
    a,b,ta,tb=pair()
    c=Client(raise_request_exception=False);c.force_login(a)
    key=c.session.session_key
    before=versions(a,b)
    original=QuerySet.update
    def fail_profile(self,**kwargs):
        if self.model is BasePatientProfile:
            raise DatabaseError("synthetic revocation failure")
        return original(self,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(QuerySet,"update",fail_profile)
        response=post(client=c)
    assert response.status_code==503
    assert response.json()=={"detail":"Sign-out incomplete"}
    assert versions(a,b)==before
    assert Session.objects.filter(session_key=key).exists()
    assert post(client=c).status_code==200
    assert versions(a,b)==(before[0]+1,before[1])

def test_concurrent_quarantine_cookie_logout_no_lost_revocation():
    a,b,ta,tb=pair()
    clients=[Client(),Client()]
    for c in clients:c.force_login(a)
    keys=[c.session.session_key for c in clients]
    assert len(set(keys))==2
    before=versions(a,b)
    barrier=Barrier(2)
    def run(c):
        close_old_connections()
        try:
            barrier.wait(timeout=15)
            return post(client=c).status_code
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=2) as pool:
        fs=[pool.submit(run,c) for c in clients]
        assert [f.result(timeout=30) for f in fs]==[200,200]
    assert versions(a,b)==(before[0]+2,before[1])
    assert not Session.objects.filter(session_key__in=keys).exists()


def test_quarantine_bearer_reads_only_identity_columns():
    import re
    from django.test.utils import CaptureQueriesContext

    a,b,ta,tb=pair()
    with CaptureQueriesContext(connections["default"]) as captured:
        assert post(ta).status_code==200
    profile_table=BasePatientProfile._meta.db_table
    user_table=User._meta.db_table
    selects=[
        q["sql"].split(" FROM ",1)[0]
        for q in captured.captured_queries
        if q["sql"].lstrip().upper().startswith("SELECT ")
        and f'FROM "{profile_table}"' in q["sql"]
        and f'JOIN "{user_table}"' in q["sql"]
    ]
    assert len(selects)==1
    columns=set(re.findall(r'"([^"]+)"\."([^"]+)"',selects[0]))
    assert columns=={
        (profile_table,BasePatientProfile._meta.pk.column),
        (profile_table,BasePatientProfile._meta.get_field("patient").column),
        (user_table,User._meta.pk.column),
    }
