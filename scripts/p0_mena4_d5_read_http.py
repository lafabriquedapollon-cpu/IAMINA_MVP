"""Synthetic real HTTP boundary for the isolated D5 read module.

No product URL, middleware, public bind, clinical admission or provider call.
The last native revalidation is the authorization boundary, not a promise that
already-authorized bytes can be recalled after a subsequent revocation.
"""
from __future__ import annotations

import os
from pathlib import Path
URL = "postgresql://postgres:postgres@127.0.0.1:5432/iamina_d5_12_ci"
if (__name__ != "__main__" or not __debug__
    or os.environ.get("GITHUB_ACTIONS") != "true"
    or os.environ.get("DATABASE_URL") != URL
    or os.environ.get("DJANGO_SETTINGS_MODULE") != "amina.settings"
    or os.environ.get("IAMINA_D1_HTTP_MODE") != "quarantine"
    or os.environ.get("VERCEL") or Path(".env").exists()):
    raise SystemExit("isolated HTTP lab required")

import http.client
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from socketserver import ThreadingMixIn
from types import ModuleType
from uuid import UUID, uuid4
from wsgiref.simple_server import WSGIServer, WSGIRequestHandler, make_server

import django
django.setup()
from django.contrib.auth.models import User
from django.core import signing
from django.core.handlers.wsgi import WSGIHandler
from django.db import connection
from django.http import JsonResponse
from django.test import Client, override_settings
from django.urls import path
from django.utils import timezone

from companion.narration_envelope import shadow_validate_protected_resolution
from core.native_auth import NativeTokenError, decode_native_identity, issue_native_token, revoke_native_tokens, verify_native_token
from diabetes.models import LogEntry
from diabetes.services.d5_dev_exact_read import read_dev_exact_glucose
from diabetes.services.d5_dev_snapshot import save_dev_snapshot

assert connection.vendor == "postgresql" and connection.settings_dict["HOST"] == "127.0.0.1"
assert connection.settings_dict["NAME"] == "iamina_d5_12_ci" and 160000 <= connection.pg_version < 170000
assert not User.objects.exists() and not LogEntry.objects.exists()
a,b = [User.objects.create_user(username=f"http-synthetic-{key}") for key in ("a","b")]
ta,tb = issue_native_token(a),issue_native_token(b)

def seed(user, value, unit, canonical):
    uid = str(uuid4())
    payload = {"envelope":{"version":"v1","client_uuid":uid,"original_value":value,"original_unit":unit,
        "provenance":"user_entered","conversion_policy":"glucose-molar-mass-v1"},
        "context":{"logged_at":(timezone.now()-timezone.timedelta(hours=1)).isoformat(),"glycemic_context":"",
        "meal_type":"","meal_description":"","meal_items":[],"meal_portions":[]}}
    result,created = save_dev_snapshot(user,payload)
    assert created and Decimal(result["canonical_exact"]) == Decimal(canonical)
    return uid

ua=seed(a,"7.83","mmol/L","141.0620697")
ua2=seed(a,"126.53","mg/dL","126.53")
ub=seed(b,"299","mg/dL","299")
legacy=LogEntry.objects.create(patient=a,client_uuid=uuid4(),blood_sugar=Decimal("100"))
unknown=str(uuid4())
def snapshot():
    return list(LogEntry.objects.order_by("pk").values())
before=snapshot()
assert Client().post("/api/v1/logs",data="{}",content_type="application/json").status_code==503

def unique(pairs):
    out={}
    for key,value in pairs:
        if key in out: raise ValueError("duplicate")
        out[key]=value
    return out

def response(code,data):
    r=JsonResponse(data,status=code)
    r["Cache-Control"]="no-store"
    r["Pragma"]="no-cache"
    r["Vary"]="Authorization"
    r["X-Content-Type-Options"]="nosniff"
    if code==405: r["Allow"]="POST"
    return r

# Test-only synchronization hook after the real module has completed its read.
# Never blocks a normal request and never substitutes a mocked authorization.
after_read=threading.Event()
resume_read=threading.Event()
race_enabled=threading.Event()
def view(request):
    if request.method!="POST": return response(405,{})
    if (request.META.get("REMOTE_ADDR")!="127.0.0.1" or request.META.get("HTTP_COOKIE")
        or request.META.get("HTTP_X_FORWARDED_FOR") or request.META.get("HTTP_FORWARDED")
        or request.META.get("QUERY_STRING")):
        return response(401,{})
    auth=request.headers.get("Authorization","")
    try:
        if not auth.startswith("Bearer ") or len(auth)>2055: raise NativeTokenError("auth")
        token=auth[7:]
        identity=decode_native_identity(token,require_session=True)
        user=verify_native_token(token)
        if user.pk!=identity.user_id or user.pk not in (a.pk,b.pk): raise NativeTokenError("fixture")
    except NativeTokenError:
        return response(401,{})
    try:
        length=int(request.META.get("CONTENT_LENGTH","0"))
        if request.content_type!="application/json" or not 0<length<=2048: raise ValueError("body")
        raw=request.body
        if len(raw)!=length: raise ValueError("body")
        data=json.loads(raw.decode("utf-8"),object_pairs_hook=unique)
        if type(data) is not dict or set(data)!={"record_uuid","language"}: raise ValueError("shape")
        uid,lang=data["record_uuid"],data["language"]
        if type(uid) is not str or len(uid)!=36: raise ValueError("uuid")
        parsed=UUID(uid)
        if parsed.version!=4 or str(parsed)!=uid: raise ValueError("uuid")
        if type(lang) is not str or lang not in ("fr","en","ar"): raise ValueError("locale")
    except (ValueError,TypeError,UnicodeError):
        return response(422,{})
    try:
        result=read_dev_exact_glucose(token,uid,lang)
        protected=shadow_validate_protected_resolution(result.resolution,language=lang)
        if not protected.structurally_valid or protected.reinjected_reply!=result.resolution.reply:
            return response(503,{})
        if race_enabled.is_set() and token==ta and uid==ua:
            after_read.set()
            if not resume_read.wait(10): return response(503,{})
        # Real fresh DB authorization after rendering, before authorizing response.
        final_user=verify_native_token(token)
        if final_user.pk!=identity.user_id: raise NativeTokenError("identity")
    except NativeTokenError:
        return response(401,{})
    except ValueError:
        # Foreign, missing and legacy records are indistinguishable.
        return response(404,{})
    except (RuntimeError,PermissionError):
        return response(503,{})
    return response(200,{"reply":protected.reinjected_reply,"reply_language":lang})

urlconf=ModuleType("p0_mena4_http_lab_only")
urlconf.urlpatterns=[path("lab/exact-read",view)]
class ThreadServer(ThreadingMixIn,WSGIServer):
    daemon_threads=True
class QuietHandler(WSGIRequestHandler):
    def log_message(self,*args): pass

counts={"positive":0,"negative":0,"race":0}
labels={"fr":"Glycémie","en":"Glucose","ar":"سكر الدم"}
def expect(r,code,body,kind):
    status,data,headers=r
    assert status==code,(status,code)
    assert data==body,(status,kind)
    assert headers.get("cache-control")=="no-store"
    assert headers.get("pragma")=="no-cache"
    assert headers.get("vary")=="Authorization"
    assert headers.get("x-content-type-options")=="nosniff"
    assert "set-cookie" not in headers
    if code==405: assert headers.get("allow")=="POST"
    counts[kind]+=1

with override_settings(ROOT_URLCONF=urlconf,MIDDLEWARE=[],ALLOWED_HOSTS=["127.0.0.1"],DEBUG=False):
    server=make_server("127.0.0.1",0,WSGIHandler(),server_class=ThreadServer,handler_class=QuietHandler)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    def request(token=ta,uid=ua,lang="fr",*,raw=None,method="POST",target="/lab/exact-read",headers=None):
        body=json.dumps({"record_uuid":uid,"language":lang}).encode() if raw is None else raw
        h={"Content-Type":"application/json"}
        if token is not None: h["Authorization"]="Bearer "+token
        h.update(headers or {})
        c=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=15)
        try:
            c.request(method,target,body=body,headers=h)
            r=c.getresponse()
            return r.status,json.loads(r.read()),{k.lower():v for k,v in r.getheaders()}
        finally:
            c.close()
    try:
        for token,uid,literal in [(ta,ua,"7.83 mmol/L"),(ta,ua2,"126.53 mg/dL"),(tb,ub,"299 mg/dL")]:
            for lang,label in labels.items():
                expect(request(token,uid,lang),200,{"reply":label+": "+literal+".","reply_language":lang},"positive")
        legacy_token="iamina."+signing.TimestampSigner(salt="iamina.native-auth.v1").sign_object({"uid":a.pk,"v":0})
        negatives=[
            ({"token":None},401),({"token":"invalid"},401),({"token":legacy_token},401),
            ({"token":tb,"uid":ua},404),({"token":ta,"uid":ub},404),({"uid":unknown},404),
            ({"uid":str(legacy.client_uuid)},404),({"uid":ua.upper()},422),({"uid":None},422),
            ({"lang":"unknown"},422),({"raw":b"{"},422),({"raw":b"[]"},422),
            ({"raw":b'{"record_uuid":"x","record_uuid":"y","language":"fr"}'},422),
            ({"raw":json.dumps({"record_uuid":ua,"language":"fr","patient_id":b.pk}).encode()},422),
            ({"raw":b"x"*2049},422),({"headers":{"Content-Type":"text/plain"}},422),
            ({"headers":{"Cookie":"sessionid=fixture"}},401),({"headers":{"X-Forwarded-For":"192.0.2.1"}},401),
            ({"target":"/lab/exact-read?patient_id=1"},401),({"method":"GET"},405),
            ({"method":"PUT"},405),
        ]
        for kwargs,code in negatives: expect(request(**kwargs),code,{},"negative")
        assert snapshot()==before
        race_enabled.set()
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending=pool.submit(request)
            try:
                assert after_read.wait(10),"real read did not reach race barrier"
                revoke_native_tokens(a) # separate DB connection; committed before final authorization
            finally:
                resume_read.set()
            expect(pending.result(timeout=15),401,{},"race")
        race_enabled.clear()
        expect(request(),401,{},"negative")
        expect(request(tb,ub,"en"),200,{"reply":"Glucose: 299 mg/dL.","reply_language":"en"},"positive")
        fresh=issue_native_token(a)
        expect(request(fresh,ua,"fr"),200,{"reply":"Glycémie: 7.83 mmol/L.","reply_language":"fr"},"positive")
    finally:
        resume_read.set()
        server.shutdown()
        server.server_close()
        thread.join(5)
assert not thread.is_alive()
assert snapshot()==before
assert Client().post("/api/v1/logs",data="{}",content_type="application/json").status_code==503
assert counts=={"positive":11,"negative":22,"race":1},counts
print("D5_HTTP_SUMMARY "+json.dumps({**counts,"total":sum(counts.values()),"real_loopback":True,
    "record_snapshot_unchanged":True,"product_route_quarantine":True,
    "revocation_before_final_auth_refused":True,"qualification_eligible":False,"inference_api_spend_usd":0}),flush=True)
