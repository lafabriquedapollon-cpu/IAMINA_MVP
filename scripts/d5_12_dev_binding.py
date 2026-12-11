"""Actual Django request handling for the DEV adapter; no product URL mounted."""
import os
import sys
from pathlib import Path
URL = "postgresql://postgres:postgres@127.0.0.1:5432/iamina_d5_12_ci"
if (__name__ != "__main__" or not __debug__ or
    os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("DATABASE_URL") != URL or
    os.environ.get("DJANGO_SETTINGS_MODULE") != "amina.settings" or
    os.environ.get("IAMINA_D1_HTTP_MODE") != "quarantine" or os.environ.get("VERCEL") or Path(".env").exists()):
    raise SystemExit("D5-12 isolation refused")
import json
from copy import deepcopy
from decimal import Decimal
from types import ModuleType
import django
django.setup()
from django.contrib.auth.models import User
from django.db import connection, IntegrityError
from django.http import JsonResponse
from django.test import Client, override_settings
from django.urls import path
from core.native_auth import issue_native_token, verify_native_token, revoke_native_tokens, NativeTokenError
from diabetes.models import LogEntry
from diabetes.services.d5_dev_snapshot import decode_snapshot,save_dev_snapshot
assert connection.vendor == "postgresql"
assert connection.settings_dict["HOST"] == "127.0.0.1"
assert connection.settings_dict["NAME"] == "iamina_d5_12_ci"
assert not User.objects.exists() and not LogEntry.objects.exists()
a,b = [User.objects.create_user(username=f"d5-12-{key}") for key in ("a","b")]
tokens = [issue_native_token(u) for u in (a,b)]
def unique(pairs):
    out = {}
    for k,v in pairs:
        if k in out: raise ValueError("duplicate")
        out[k] = v
    return out
def response(code, data):
    r = JsonResponse(data,status=code)
    r["Cache-Control"] = "no-store"
    return r
def view(request):
    if request.method != "POST": return response(405,{})
    if request.META.get("REMOTE_ADDR") != "127.0.0.1" or request.META.get("HTTP_COOKIE"):
        return response(401,{})
    auth = request.headers.get("Authorization","")
    try:
        if not auth.startswith("Bearer ") or len(auth)>2048: raise NativeTokenError("auth")
        user = verify_native_token(auth[7:])
        if user.pk not in (a.pk,b.pk): raise NativeTokenError("fixture")
    except NativeTokenError: return response(401,{})
    try:
        if request.content_type != "application/json" or not 0 < len(request.body) <= 16384:
            raise ValueError("body")
        payload = json.loads(request.body,object_pairs_hook=unique)
        decode_snapshot(payload)
    except (ValueError,TypeError,ArithmeticError):
        return response(422,{})
    try:
        result,created=save_dev_snapshot(user,payload)
        return response(201 if created else 200,result)
    except (ValueError,IntegrityError):
        return response(409,{})
urlconf = ModuleType("d5_12_fixture_only")
urlconf.urlpatterns=[path("lab/d5-12",view)]
payload=json.loads(Path(sys.argv[1]).read_text())
assert payload["envelope"]["original_value"]=="7.83"
assert payload["envelope"]["original_unit"]=="mmol/L"
assert Client().post("/api/v1/logs",data="{}",content_type="application/json").status_code==503
# Dedicated test request handler; real product middleware/URLconf unchanged.
with override_settings(ROOT_URLCONF=urlconf,MIDDLEWARE=[],ALLOWED_HOSTS=["testserver"]):
    client=Client()
    def post(p,t=tokens[0]):
        return client.post("/lab/d5-12",data=json.dumps(p),content_type="application/json",
                           HTTP_AUTHORIZATION="Bearer "+t)
    r=post(payload)
    assert r.status_code==201,(r.status_code,r.content)
    first=r.json()
    assert Decimal(first["canonical_exact"])==Decimal("141.0620697")
    assert first["band"]=="IN"
    assert post(payload).status_code==200
    assert post(payload,tokens[1]).status_code==409
    conflict=deepcopy(payload); conflict["context"]["meal_description"]="changed"
    assert post(conflict).status_code==409
    for raw in ["7.830","7.83000000000000000000000001","NaN","33.3045"]:
        bad=deepcopy(payload);bad["envelope"]["original_value"]=raw
        assert post(bad).status_code==422,raw
    legacy=deepcopy(payload);legacy["envelope"]["client_uuid"]="12345678-1234-4234-9234-123456789abc"
    LogEntry.objects.create(patient=a,client_uuid=legacy["envelope"]["client_uuid"],blood_sugar=Decimal("100"))
    assert post(legacy).status_code==409
    revoke_native_tokens(a)
    assert post(payload).status_code==401
assert LogEntry.objects.count()==2
row=LogEntry.objects.get(client_uuid=first["client_uuid"])
assert row.patient_id==a.pk and row.glucose_quantity_evidence==payload["envelope"]
assert row.blood_sugar==Decimal(first["canonical_exact"])
assert LogEntry.objects.get(glucose_quantity_evidence__isnull=True).blood_sugar==Decimal("100")
assert Client().post("/api/v1/logs",data="{}",content_type="application/json").status_code==503
print("D5_12_REAL_CAPTURE_DJANGO_PG=PASS; exact readback, replay, conflict, legacy, invalid v1, revocation, quarantine")
