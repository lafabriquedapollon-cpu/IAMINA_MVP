"""D5-09 isolated HTTP/PG16 lab; never imported or mounted by the product."""
import os
import sys
from pathlib import Path

DB_URL = "postgresql://postgres:postgres@127.0.0.1:5432/iamina_d5_09_ci"
if (__name__ != "__main__" or not __debug__ or
        os.environ.get("GITHUB_ACTIONS") != "true" or
        os.environ.get("DATABASE_URL") != DB_URL or
        os.environ.get("DJANGO_SETTINGS_MODULE") != "amina.settings" or
        os.environ.get("IAMINA_D1_HTTP_MODE") != "quarantine" or
        os.environ.get("VERCEL") or Path(".env").exists()):
    raise SystemExit("D5-09 lab guard refused")

import json
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, ROUND_HALF_UP
from socketserver import ThreadingMixIn
from types import ModuleType
from urllib.error import HTTPError
from urllib.request import Request, ProxyHandler, build_opener
from uuid import UUID
from wsgiref.simple_server import WSGIServer, WSGIRequestHandler, make_server

import django
django.setup()
from django.contrib.auth.models import User
from django.core.handlers.wsgi import WSGIHandler
from django.db import connection, connections, transaction, IntegrityError
from django.http import JsonResponse
from django.test import override_settings
from django.urls import path
from core.native_auth import issue_native_token, verify_native_token, revoke_native_tokens, NativeTokenError
from diabetes.models import LogEntry
from diabetes.contracts.glucose_quantity_candidate import GlucoseQuantityCandidate, MG_DL_PER_MMOL_L, POLICY
from diabetes.contracts.log_entry import validate_mg_dl, GLUCOSE_MIN_MG_DL, GLUCOSE_MAX_MG_DL
from d5_08_verify_drift_wire import consume

assert connection.vendor == "postgresql"
assert connection.settings_dict["HOST"] == "127.0.0.1"
assert connection.settings_dict["NAME"] == "iamina_d5_09_ci"
connection.ensure_connection()
assert 160000 <= connection.pg_version < 170000
assert not User.objects.exists() and not LogEntry.objects.exists()
assert LogEntry._meta.db_table == "diabetes_logentry"
assert LogEntry._meta.get_field("blood_sugar").decimal_places == 2
# Only the disposable schema is extended. The journal row is reused; the
# evidence is a one-to-one binding, not another journal or runtime writer.
with connection.cursor() as cur:
    cur.execute("""CREATE TABLE d5_09_lab_evidence (
        client_uuid uuid PRIMARY KEY REFERENCES diabetes_logentry(client_uuid) ON DELETE CASCADE,
        envelope jsonb NOT NULL,
        canonical_exact numeric NOT NULL
    )""")

a = User.objects.create_user(username="d5-09-synthetic-a")
b = User.objects.create_user(username="d5-09-synthetic-b")
TOKENS = [issue_native_token(a), issue_native_token(b)]
OWNERS = {a.pk, b.pk}
KEYS = {"version", "client_uuid", "original_value", "original_unit", "provenance", "conversion_policy"}

def parse_uuid(value):
    if not isinstance(value, str):
        raise ValueError("uuid")
    uuid = UUID(value)
    if str(uuid) != value or uuid.version != 4:
        raise ValueError("uuid")
    return uuid

def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result

def decode(envelope):
    if (not isinstance(envelope, dict) or set(envelope) != KEYS
            or envelope["version"] != "v1"
            or envelope["provenance"] != "user_entered"
            or envelope["conversion_policy"] != POLICY):
        raise ValueError("envelope")
    uuid = parse_uuid(envelope["client_uuid"])
    q = GlucoseQuantityCandidate(envelope["original_value"], envelope["original_unit"])
    exact = q.canonical_mg_dl
    raw = float(q.original_token)
    binary = raw * float(MG_DL_PER_MMOL_L) if q.original_unit == "mmol/L" else raw
    validate_mg_dl(binary)
    if not Decimal(str(GLUCOSE_MIN_MG_DL)) <= exact <= Decimal(str(GLUCOSE_MAX_MG_DL)):
        raise ValueError("bounds")
    projection = exact.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return uuid, q, exact, binary, projection

def response(status, payload):
    r = JsonResponse(payload, status=status)
    r["Cache-Control"] = "no-store"
    r["X-Content-Type-Options"] = "nosniff"
    return r

def read_bound(row):
    with connection.cursor() as cur:
        cur.execute("SELECT envelope::text, canonical_exact FROM d5_09_lab_evidence WHERE client_uuid=%s",
                    [str(row.client_uuid)])
        found = cur.fetchone()
    if found is None:
        return None
    envelope, stored = json.loads(found[0]), found[1]
    uuid, q, exact, binary, projection = decode(envelope)
    if uuid != row.client_uuid or exact != stored or projection != row.blood_sugar:
        raise ValueError("integrity")
    return {"envelope": envelope, "canonical_exact": str(exact),
            "canonical_binary": binary, "legacy_projection": str(row.blood_sugar),
            "mgDisplay": q.display("mg/dL"), "mmolDisplay": q.display("mmol/L")}

def view(request, raw_uuid=None):
    # Dedicated loopback, bearer-only fixture URLconf; no cookies, patient
    # admission, provider calls or access to the product URLconf.
    if request.META.get("REMOTE_ADDR") != "127.0.0.1" or request.META.get("HTTP_COOKIE"):
        return response(401, {"error": "unauthorized"})
    request.get_host()
    auth = request.headers.get("Authorization", "")
    try:
        if not auth.startswith("Bearer ") or len(auth) > 2048:
            raise NativeTokenError("missing")
        user = verify_native_token(auth[7:])
        if user.pk not in OWNERS:
            raise NativeTokenError("not_fixture")
    except NativeTokenError:
        return response(401, {"error": "unauthorized"})
    if request.method == "GET" and raw_uuid is not None:
        try:
            uuid = parse_uuid(raw_uuid)
        except ValueError:
            return response(404, {"error": "not_found"})
        try:
            with transaction.atomic():
                row = LogEntry.objects.select_for_update().filter(patient=user, client_uuid=uuid).first()
                result = read_bound(row) if row else None
        except ValueError:
            return response(409, {"error": "conflict"})
        return response(200, result) if result else response(404, {"error": "not_found"})
    if request.method != "POST" or raw_uuid is not None:
        return response(405, {"error": "method"})
    try:
        if request.content_type != "application/json" or not 0 < int(request.META.get("CONTENT_LENGTH", "0")) <= 2048:
            raise ValueError("body")
        envelope = json.loads(request.body, object_pairs_hook=unique_object)
        uuid, q, exact, binary, projection = decode(envelope)
    except (ValueError, TypeError, ArithmeticError):
        return response(422, {"error": "invalid_quantity"})
    try:
        with transaction.atomic():
            row, created = LogEntry.objects.get_or_create(
                client_uuid=uuid,
                defaults={"patient": user, "blood_sugar": projection, "source": "manual"})
            row = LogEntry.objects.select_for_update().get(pk=row.pk)
            if row.patient_id != user.pk:
                return response(409, {"error": "conflict"})
            if created:
                with connection.cursor() as cur:
                    cur.execute("""INSERT INTO d5_09_lab_evidence
                        (client_uuid, envelope, canonical_exact) VALUES (%s,%s::jsonb,%s)""",
                        [str(uuid), json.dumps(envelope), exact])
            result = read_bound(row)
            if result is None or result["envelope"] != envelope:
                # Never adopt a legacy UUID or repair missing metadata.
                return response(409, {"error": "conflict"})
        return response(201 if created else 200, result)
    except (IntegrityError, ValueError):
        return response(409, {"error": "conflict"})

urlconf = ModuleType("d5_09_loopback_only")
urlconf.urlpatterns = [path("lab/d5-09", view), path("lab/d5-09/<str:raw_uuid>", view)]

class ThreadedServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True

class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass

def verify_wire(origin, rows):
    def call(method, token=None, envelope=None, suffix="", raw=None, cookie=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        if cookie:
            headers["Cookie"] = cookie
        data = raw if raw is not None else (json.dumps(envelope).encode() if envelope is not None else None)
        req = Request(origin + "/lab/d5-09" + suffix, data=data, headers=headers, method=method)
        # Do not inherit an HTTP proxy or contact any external endpoint.
        try:
            r = build_opener(ProxyHandler({})).open(req, timeout=10)
        except HTTPError as exc:
            r = exc
        with r:
            assert r.headers.get("Cache-Control") == "no-store"
            return r.status, json.loads(r.read())
    assert len(rows) == 14 and len({r["uuid"] for r in rows}) == 14
    assert sum(consume(r) for r in rows) == 12
    accepted, rejected, precision_deltas = [], [], 0
    for wire in rows:
        e = wire["envelope"]
        status, result = call("POST", TOKENS[0], e)
        if not consume(wire):
            assert status == 422 and not LogEntry.objects.filter(client_uuid=wire["uuid"]).exists()
            rejected.append(e)
            continue
        assert status == 201 and result["envelope"] == e
        assert result["canonical_binary"] == wire["canonical"]
        assert result["mgDisplay"] == wire["mgDisplay"] and result["mmolDisplay"] == wire["mmolDisplay"]
        q = GlucoseQuantityCandidate(e["original_value"], e["original_unit"])
        assert Decimal(result["canonical_exact"]) == q.canonical_mg_dl
        precision_deltas += Decimal(result["legacy_projection"]) != q.canonical_mg_dl
        assert call("GET", TOKENS[0], suffix="/"+wire["uuid"]) == (200, result)
        assert call("POST", TOKENS[0], e) == (200, result)
        accepted.append(e)
    assert (len(accepted), len(rejected)) == (12, 2) and precision_deltas > 0
    assert LogEntry.objects.count() == 12
    print("D5_09_HTTP_PG_WIRE=PASS 14/14; accepted=12 refused=2; legacy_precision_deltas=" + str(precision_deltas), flush=True)
    e = accepted[0]
    uid = e["client_uuid"]
    assert call("GET", TOKENS[1], suffix="/"+uid)[0] == 404
    assert call("POST", TOKENS[1], e)[0] == 409
    assert call("POST", None, e)[0] == 401
    assert call("POST", TOKENS[0]+"tampered", e)[0] == 401
    assert call("POST", TOKENS[0], e, cookie="sessionid=fixture")[0] == 401
    assert call("POST", TOKENS[0], dict(e, owner_id=b.pk))[0] == 422
    assert call("POST", TOKENS[0], dict(e, original_value="7.84"))[0] == 409
    assert call("POST", TOKENS[0], dict(e, conversion_policy="unknown"))[0] == 422
    assert call("POST", TOKENS[0], raw=b'{"version":"v1","version":"v1"}')[0] == 422
    assert call("POST", TOKENS[0], raw=b"x"*2049)[0] == 422
    assert call("DELETE", TOKENS[0], suffix="/"+uid)[0] == 405
    legacy = dict(e, client_uuid="12345678-1234-4234-9234-999999999901")
    old = LogEntry.objects.create(patient=a, client_uuid=legacy["client_uuid"], blood_sugar=Decimal("103.25"))
    assert call("POST", TOKENS[0], legacy)[0] == 409
    old.refresh_from_db()
    assert old.blood_sugar == Decimal("103.25") and read_bound(old) is None
    assert call("GET", TOKENS[0], suffix="/"+legacy["client_uuid"])[0] == 404
    print("D5_09_AUTH_LEGACY_CONFLICT=PASS", flush=True)

    concurrent = dict(e, client_uuid="12345678-1234-4234-9234-999999999902")
    gate = threading.Barrier(2)
    def race(_):
        gate.wait(timeout=5)
        return call("POST", TOKENS[0], concurrent)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(race, range(2)))
    assert sorted(r[0] for r in replies) == [200, 201] and replies[0][1] == replies[1][1]
    assert LogEntry.objects.filter(client_uuid=concurrent["client_uuid"]).count() == 1
    failure = dict(e, client_uuid="12345678-1234-4234-9234-999999999903")
    with connection.cursor() as cur:
        cur.execute("ALTER TABLE d5_09_lab_evidence ADD CONSTRAINT lab_forced_failure CHECK (client_uuid <> '12345678-1234-4234-9234-999999999903'::uuid)")
    assert call("POST", TOKENS[0], failure)[0] == 409
    assert not LogEntry.objects.filter(client_uuid=failure["client_uuid"]).exists()
    with connection.cursor() as cur:
        cur.execute("ALTER TABLE d5_09_lab_evidence DROP CONSTRAINT lab_forced_failure")
    assert call("POST", TOKENS[0], failure)[0] == 201
    assert call("POST", TOKENS[0], failure)[0] == 200
    revoke_native_tokens(a)
    assert call("GET", TOKENS[0], suffix="/"+uid)[0] == 401
    assert call("POST", TOKENS[0], e)[0] == 401
    assert call("GET", TOKENS[1], suffix="/"+uid)[0] == 404
    assert LogEntry.objects.count() == 15
    with connection.cursor() as cur:
        cur.execute("SELECT count(*) FROM d5_09_lab_evidence")
        assert cur.fetchone()[0] == 14
    print("D5_09_CONCURRENT_ROLLBACK_REVOCATION=PASS", flush=True)

rows = json.loads(Path(sys.argv[1]).read_text())
# Separate lab-only Django WSGI instance, not the product stack. Product
# quarantine remains configured and unchanged; no product URL is registered.
with override_settings(ROOT_URLCONF=urlconf, ALLOWED_HOSTS=["127.0.0.1"],
                       DEBUG=False, MIDDLEWARE=[]):
    handler = WSGIHandler()
    def app(environ, start_response):
        try:
            return handler(environ, start_response)
        finally:
            connections.close_all()
    with make_server("127.0.0.1", 0, app, server_class=ThreadedServer,
                     handler_class=QuietHandler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            verify_wire("http://127.0.0.1:" + str(server.server_port), rows)
        finally:
            server.shutdown()
            thread.join(timeout=5)
print("D5_09_LAB_PASS; production route, migration and admission NOT qualified", flush=True)
