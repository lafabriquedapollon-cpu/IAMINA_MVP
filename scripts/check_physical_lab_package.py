"""Offline smoke of the standalone package, run in its reduced venv."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

root = Path(sys.argv[1]).resolve()
manifest = json.loads((root / "manifest.json").read_text())
payload = root / "payload"
digest = lambda data: hashlib.sha256(data).hexdigest()
assert digest((root / "physical-lab.zip").read_bytes()) == manifest["archive_sha256"]
with ZipFile(root / "physical-lab.zip") as z:
    assert sorted(z.namelist()) == sorted(manifest["files"])
    for name, record in manifest["files"].items():
        assert digest(z.read(name)) == record["sha256"]
        assert z.read(name) == (payload / name).read_bytes()
assert {str(p.relative_to(payload)) for p in payload.rglob("*") if p.is_file()} == set(manifest["files"])
assert not (payload / "amina/settings.py").exists()
assert not (payload / "amina/vercel_settings.py").exists()
assert not (payload / "amina/wsgi.py").exists()
assert not (payload / "manage.py").exists()
# Vercel's Django integration forwards the original path natively. Do not
# reintroduce the legacy catch-all rewrite (or another routing override).
config = json.loads((payload / "vercel.json").read_text())
assert set(config) == {"$schema", "git", "regions", "functions"}, "native routing config drift"
assert config["git"] == {"deploymentEnabled": False}
assert config["functions"] == {
    "api/index.py": {"maxDuration": 60, "includeFiles": "core/physical_lab_static/**"}
}
assert config["regions"] == ["cdg1"]
assert "rewrites" not in config and "routes" not in config and "redirects" not in config
print("PHYSICAL_NATIVE_ROUTING_CONFIG_PASS")
base = {
    "VERCEL": "1", "VERCEL_ENV": "preview",
    "VERCEL_PROJECT_ID": "prj_hnlWE6QdXtWvYVfwe2JVAqIKPUiP",
    "VERCEL_URL": "iamina-d1-6-safari-django-preview-20261113-84yi058tz.vercel.app",
    "IAMINA_PHYSICAL_E2E": "synthetic-v1",
    "IAMINA_D1_SAFARI_LAB_ONLY": "synthetic-preview-v1",
    "IAMINA_ENV": "development",
    "IAMINA_PHYSICAL_OPERATOR_SHA256": "a"*64,
    "IAMINA_PHYSICAL_ISSUER_PKCS8": "a"*180,
    "SECRET_KEY": "synthetic-not-a-secret-" + "x"*32,
    "DATABASE_URL": "postgresql://d1_physical_runtime:unused@ep-misty-mode-bg8cgp32.c-9.eu-central-1.aws.neon.tech/iamina_physical_lab?sslmode=verify-full&sslrootcert=system",
    "DJANGO_SETTINGS_MODULE": "amina.vercel_settings",
}
# Independent expected pins, not imported from the builder.
assert len(sys.argv) == 3, "explicit expected package target required"
target = sys.argv[2]
assert target in ("physical", "cutover")
assert manifest.get("target", "physical") == target, "manifest target mismatch"
if target == "physical":
    assert not any("transformation" in record for record in manifest["files"].values())
    for name in ("amina/physical_lab_settings.py", "core/d1_physical_lab_candidate.py"):
        content = (payload / name).read_text()
        assert "ep-misty-mode-bg8cgp32.c-9.eu-central-1.aws.neon.tech" in content
        assert "iamina_physical_lab" in content and "d1_physical_runtime" in content
        assert "ep-shy-base-bhh5d9fu.c-10.eu-central-1.aws.neon.tech" not in content
    assert "prj_hnlWE6QdXtWvYVfwe2JVAqIKPUiP" in (payload / "amina/physical_lab_settings.py").read_text()
old_base = dict(base)
if target == "cutover":
    base.update({
        "VERCEL_PROJECT_ID": "prj_O8FVBS6rzplqazW2y7QI8CtJbd5m",
        "VERCEL_URL": "iamina-cutover-lab-20261201-84yi058tz.vercel.app",
        "IAMINA_PHYSICAL_E2E": "cutover-synthetic-v1",
        "IAMINA_D1_SAFARI_LAB_ONLY": "cutover-preview-v1",
        "DATABASE_URL": "postgresql://cutover_lab_runtime:unused@ep-shy-base-bhh5d9fu.c-10.eu-central-1.aws.neon.tech/iamina_cutover_lab?sslmode=verify-full&sslrootcert=system",
    })
    assert {name for name, record in manifest["files"].items() if "transformation" in record} == {
        "amina/physical_lab_settings.py", "core/d1_physical_lab_candidate.py"}
    for name in ("amina/physical_lab_settings.py", "core/d1_physical_lab_candidate.py"):
        content = (payload / name).read_text()
        assert "ep-misty-mode-bg8cgp32.c-9.eu-central-1.aws.neon.tech" not in content and "iamina_physical_lab" not in content
        assert "ep-shy-base-bhh5d9fu.c-10.eu-central-1.aws.neon.tech" in content and "iamina_cutover_lab" in content
    assert "prj_hnlWE6QdXtWvYVfwe2JVAqIKPUiP" not in (payload / "amina/physical_lab_settings.py").read_text()
from urllib.parse import urlsplit
db_url = urlsplit(base["DATABASE_URL"])

program = """
import json
import sys
sys.path.insert(0, sys.argv[1])
from django.db.backends.base.base import BaseDatabaseWrapper
def forbid(*args, **kwargs):
    raise AssertionError("network DB connection forbidden in package smoke")
BaseDatabaseWrapper.connect = forbid
try:
    from api.index import app
except ValueError as exc:
    assert str(exc) == "Physical lab configuration refused"
    assert "amina.settings" not in sys.modules
    assert "amina.vercel_settings" not in sys.modules
    print("REFUSED")
else:
    from django.conf import settings
    from django.test import Client, RequestFactory, override_settings
    from wsgiref.util import setup_testing_defaults
    from io import BytesIO, StringIO
    from contextlib import redirect_stderr
    from unittest.mock import patch
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from core import d1_physical_lab_web as web
    from core.d1_physical_lab_web import MODULES
    import psycopg2
    from psycopg2.extensions import libpq_version, parse_dsn
    assert callable(app) and settings.SETTINGS_MODULE == "amina.physical_lab_settings"
    assert settings.ROOT_URLCONF == "core.d1_physical_lab_web" and not settings.INSTALLED_APPS
    from core import d1_physical_lab_candidate as pinned_db
    db_config = settings.DATABASES["default"]
    assert (db_config["HOST"], db_config["NAME"], db_config["USER"]) == (
        pinned_db.LAB_HOST, pinned_db.LAB_DB, pinned_db.LAB_ROLE
    ), "settings/runtime database pins diverge"
    assert "amina.settings" not in sys.modules and "amina.vercel_settings" not in sys.modules
    assert libpq_version() >= 160000
    assert parse_dsn("sslmode=verify-full sslrootcert=system")["sslrootcert"] == "system"
    import certifi
    import ssl
    assert certifi.__version__ == "2026.11.20"
    options = settings.DATABASES["default"]["OPTIONS"]
    assert options["sslmode"] == "verify-full"
    assert options["sslrootcert"] == settings.PHYSICAL_LAB_CA_FILE == certifi.where()
    assert options["gssencmode"] == "disable"
    ca_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ca_context.load_verify_locations(cafile=certifi.where())
    assert ca_context.cert_store_stats()["x509_ca"] > 0
    client = Client(HTTP_HOST=settings.ALLOWED_HOSTS[0], HTTP_X_FORWARDED_PROTO="https")
    for path in ["/"] + ["/assets/" + n for n in sorted(MODULES | {"physical.css"})]:
        result = client.get(path, secure=True)
        assert result.status_code == 200 and result["Cache-Control"] == "no-store", path
        assert "frame-ancestors 'none'" in result["Content-Security-Policy"]
    # Exercise the exported WSGI app itself, as opposed to only Django's
    # internal test client. Its original PATH_INFO must reach the resolver.
    def request_wsgi(path):
        environ = {}
        setup_testing_defaults(environ)
        environ.update({
            "REQUEST_METHOD": "GET", "PATH_INFO": path, "SCRIPT_NAME": "",
            "HTTP_HOST": settings.ALLOWED_HOSTS[0], "SERVER_NAME": settings.ALLOWED_HOSTS[0],
            "SERVER_PORT": "443", "wsgi.url_scheme": "https",
            "HTTP_X_FORWARDED_PROTO": "https", "wsgi.input": BytesIO(b""),
        })
        observed = {}
        def start_response(status, headers, exc_info=None):
            observed["status"] = int(status.split(" ", 1)[0])
            observed["headers"] = dict(headers)
        response = app(environ, start_response)
        try:
            body = b"".join(response)
        finally:
            if hasattr(response, "close"):
                response.close()
        return observed, body
    for path in ["/"] + ["/assets/" + n for n in sorted(MODULES | {"physical.css"})]:
        result, body = request_wsgi(path)
        name = "index.html" if path == "/" else path.rsplit("/", 1)[-1]
        from pathlib import Path
        expected = (Path(sys.argv[1]) / "core/physical_lab_static" / name).read_bytes()
        assert result["status"] == 200 and body == expected, path
        assert result["headers"]["Cache-Control"] == "no-store"
        assert "frame-ancestors 'none'" in result["headers"]["Content-Security-Policy"]
    for path in ("/api/index.py", "/unknown-native-route", "/api/v1/patients", "/admin/"):
        assert request_wsgi(path)[0]["status"] == 404, path
    # A same-origin synthetic API request without the owner token must not
    # reach the database or bypass authorization.
    denied = client.post("/physical/enroll-begin", data="{}", content_type="application/json",
                         secure=True, HTTP_ORIGIN="https://" + settings.ALLOWED_HOSTS[0],
                         HTTP_SEC_FETCH_SITE="same-origin")
    assert denied.status_code == 403
    assert denied.json() == {"error": "D1_PHYSICAL_LAB_REFUSED"}
    assert client.get("/api/v1/patients", secure=True).status_code == 404
    assert client.get("/admin/", secure=True).status_code == 404
    assert client.get("/assets/../settings.py", secure=True).status_code != 200
    # Direct RequestFactory calls exercise the asset boundary without the
    # SecurityMiddleware redirect, with deliberately synthetic hostile values.
    rf = RequestFactory()
    host = settings.ALLOWED_HOSTS[0]
    def req(**overrides):
        args = {"HTTP_HOST": host, "HTTP_X_FORWARDED_PROTO": "https", "secure": True}
        args.update(overrides)
        return rf.get("/", **args)
    def refused(request, code, name="index.html"):
        captured = StringIO()
        with redirect_stderr(captured):
            result = web.asset(request, name)
        assert result.status_code == 403 and result.content == b"Refused"
        assert result["Cache-Control"] == "no-store"
        assert "frame-ancestors 'none'" in result["Content-Security-Policy"]
        assert captured.getvalue().strip() == "D1_PHYSICAL_ASSET_REFUSED " + code
    refused(req(HTTP_X_FORWARDED_PROTO="http"), "BOUNDARY_HTTPS")
    refused(req(HTTP_HOST="synthetic-host.invalid"), "BOUNDARY_HOST")
    refused(req(HTTP_HOST=host + ":443"), "BOUNDARY_HOST")
    # Forwarded itself is not trusted or parsed and is not a refusal trigger.
    assert web.asset(req(HTTP_FORWARDED="synthetic-marker")).status_code == 200
    refused(req(HTTP_X_FORWARDED_HOST="synthetic-host.invalid"), "BOUNDARY_FORWARDED_HOST")
    refused(req(HTTP_X_FORWARDED_PROTO="https,http"), "BOUNDARY_FORWARDED_PROTO")
    refused(rf.post("/", secure=True, HTTP_HOST=host, HTTP_X_FORWARDED_PROTO="https"), "ASSET_METHOD")
    refused(req(), "ASSET_ALLOWLIST", name="synthetic-marker")
    with TemporaryDirectory() as empty:
        with patch.object(web, "STATIC", Path(empty)):
            refused(req(), "STATIC_MISSING")
    with patch.object(Path, "read_bytes", side_effect=PermissionError("synthetic-marker")):
        refused(req(), "STATIC_IO")
    with patch.object(Path, "read_bytes", side_effect=RuntimeError("synthetic-marker")):
        refused(req(), "STATIC_READ")
    with patch("builtins.print", side_effect=OSError("synthetic-marker")):
        assert web.asset(req(), "synthetic-marker").status_code == 403
    captured = StringIO()
    with redirect_stderr(captured):
        good = web.asset(req())
    assert good.status_code == 200 and not captured.getvalue()
    print("PHYSICAL_ASSET_DIAGNOSTICS_PASS 13")
    # Test the ignored header against both the asset path and the real POST
    # boundary. No call below may establish a database connection.
    forwarded_values = (
        "",
        'for=192.0.2.1;host=attacker.invalid;proto=http',
        'for="malformed;host=attacker.invalid',
        "for=192.0.2.1;proto=http, for=192.0.2.2;proto=https",
    )
    token = "b" * 64
    token_hash = __import__("hashlib").sha256(token.encode("ascii")).hexdigest()
    origin = "https://" + host
    def post(forwarded, **overrides):
        args = {
            "secure": True, "HTTP_HOST": host,
            "HTTP_X_FORWARDED_HOST": host, "HTTP_X_FORWARDED_PROTO": "https",
            "HTTP_FORWARDED": forwarded, "HTTP_ORIGIN": origin,
            "HTTP_SEC_FETCH_SITE": "same-origin", "HTTP_X_D1_OPERATOR": token,
        }
        args.update(overrides)
        return rf.post("/physical/enroll-begin", data="{}", content_type="application/json", **args)
    with override_settings(PHYSICAL_LAB_OPERATOR_HASH=token_hash):
        for forwarded in forwarded_values:
            asset_response = web.asset(req(HTTP_FORWARDED=forwarded))
            assert asset_response.status_code == 200
            assert asset_response.content == good.content
            assert asset_response["Content-Security-Policy"] == good["Content-Security-Policy"]
            assert web.post_body(post(forwarded)) == b"{}"
        hostile = forwarded_values[1]
        bad = (
            {"HTTP_HOST": "attacker.invalid"},
            {"HTTP_X_FORWARDED_PROTO": "http"},
            {"HTTP_X_FORWARDED_HOST": "attacker.invalid"},
            {"HTTP_X_FORWARDED_PROTO": "https,http"},
            {"HTTP_ORIGIN": "https://attacker.invalid"},
            {"HTTP_SEC_FETCH_SITE": "cross-site"},
            {"HTTP_X_D1_OPERATOR": ""},
            {"HTTP_X_D1_OPERATOR": "c" * 64},
        )
        with patch.object(web, "lab", side_effect=AssertionError("lab must not be reached")) as lab_mock:
            for overrides in bad:
                denied = web.api(post(hostile, **overrides), "enroll-begin")
                assert denied.status_code == 403
                assert denied.content == b'{"error": "D1_PHYSICAL_LAB_REFUSED"}'
            lab_mock.assert_not_called()
        refused(req(HTTP_FORWARDED=hostile, HTTP_HOST="attacker.invalid"), "BOUNDARY_HOST")
        refused(req(HTTP_FORWARDED=hostile, HTTP_X_FORWARDED_HOST="attacker.invalid"), "BOUNDARY_FORWARDED_HOST")
        refused(req(HTTP_FORWARDED=hostile, HTTP_X_FORWARDED_PROTO="https,http"), "BOUNDARY_FORWARDED_PROTO")
    print("PHYSICAL_FORWARDED_POLICY_PASS 19")
    # The standalone package has no product authentication or clinical routes.
    # Generate an old-format signed bearer using an independent synthetic key.
    # This is not a real product credential and never leaves the subprocess.
    from django.core.signing import TimestampSigner
    signer = TimestampSigner(key="synthetic-old-domain-" + "a"*48,
                             salt="iamina.native-auth.v1", fallback_keys=[])
    signed = signer.sign_object({"uid": 900001, "v": 0}, compress=True)
    assert signer.unsign_object(signed, max_age=60) == {"uid": 900001, "v": 0}
    old_headers = {"HTTP_AUTHORIZATION": "Bearer iamina." + signed,
                   "HTTP_X_CLIENT_VERSION": "999.0.0",
                   "HTTP_X_IAMINA_VAULT_VERSION": "2"}
    count_legacy = 0
    with patch.object(web, "lab", side_effect=AssertionError("legacy reached lab")) as forbidden:
        for path, method in (
            ("/api/v1/auth/login", "POST"),
            ("/api/v1/logs", "GET"),
            ("/api/v1/logs/batch", "POST"),
            ("/api/v1/account/consent", "DELETE"),
            ("/api/v1/account/ai-feature-intents", "GET"),
        ):
            result = client.generic(method, path, data=b"{}", content_type="application/json",
                                    secure=True, **old_headers)
            assert result.status_code == 404, (method, path, result.status_code)
            count_legacy += 1
        for action in ("enroll-begin", "begin", "finish", "provision"):
            for site, request_origin in (
                ("same-origin", origin), ("cross-site", "https://old.example.invalid"),
                ("same-origin", "https://old.example.invalid"),
            ):
                result = client.post("/physical/" + action, data="{}",
                                     content_type="application/json", secure=True,
                                     HTTP_ORIGIN=request_origin, HTTP_SEC_FETCH_SITE=site,
                                     **old_headers)
                assert result.status_code == 403, (action, site, result.status_code)
                assert result.json() == {"error": "D1_PHYSICAL_LAB_REFUSED"}
                assert result["Cache-Control"] == "no-store"
                count_legacy += 1
        forbidden.assert_not_called()
    assert count_legacy == 17
    print("PHYSICAL_LEGACY_BOUNDARY_PASS 17")

    # Actual enroll-begin path, using only synthetic keys and fake DB cursors.
    # The package-level real DB connection veto above remains in force.
    from core import d1_physical_lab_candidate as db
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from unittest.mock import MagicMock
    from contextlib import nullcontext
    key = ec.generate_private_key(ec.SECP256R1())
    issuer = web.b64(key.private_bytes(serialization.Encoding.DER,
                        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    sentinel = "NEVER_LOG_SYNTHETIC_DETAIL"
    count = 0
    def diagnose(request, expected, *, action="enroll-begin"):
        captured = StringIO()
        with redirect_stderr(captured):
            result = web.api(request, action)
        assert result.status_code == 403
        assert json.loads(result.content) == {"error": "D1_PHYSICAL_LAB_REFUSED"}
        assert result["Cache-Control"] == "no-store"
        assert "frame-ancestors 'none'" in result["Content-Security-Policy"]
        assert captured.getvalue().strip() == ("D1_PHYSICAL_ENROLL_REFUSED " + expected if expected else "")
        assert sentinel not in captured.getvalue() and sentinel not in result.content.decode()
    with override_settings(PHYSICAL_LAB_OPERATOR_HASH=token_hash, PHYSICAL_LAB_ISSUER=issuer):
        for overrides, expected in (
            ({"HTTP_X_FORWARDED_PROTO":"http"}, "BOUNDARY_HTTPS"),
            ({"HTTP_HOST":"wrong.invalid"}, "BOUNDARY_HOST"),
            ({"HTTP_X_FORWARDED_HOST":"wrong.invalid"}, "BOUNDARY_FORWARDED_HOST"),
            ({"HTTP_X_FORWARDED_PROTO":"https,http"}, "BOUNDARY_FORWARDED_PROTO"),
            ({"HTTP_ORIGIN":"https://wrong.invalid"}, "ORIGIN"),
            ({"HTTP_SEC_FETCH_SITE":"cross-site"}, "FETCH_SITE"),
            ({"HTTP_X_D1_OPERATOR":sentinel}, "OPERATOR"),
            ({"HTTP_X_D1_OPERATOR":"c"*64}, "OPERATOR"),
            ({"CONTENT_LENGTH":"0"}, "BODY_LENGTH"),
        ):
            with patch.object(web,"lab",side_effect=AssertionError(sentinel)) as forbidden:
                diagnose(post("", **overrides), expected)
                forbidden.assert_not_called()
            count += 1
        diagnose(req(), "METHOD"); count += 1
        malformed = rf.post("/physical/enroll-begin", data="{", content_type="application/json",
                            secure=True, HTTP_HOST=host, HTTP_X_FORWARDED_PROTO="https",
                            HTTP_ORIGIN=origin, HTTP_SEC_FETCH_SITE="same-origin", HTTP_X_D1_OPERATOR=token)
        diagnose(malformed, "JSON"); count += 1
        wrong_payload = rf.post("/physical/enroll-begin", data='{"extra":true}', content_type="application/json",
                            secure=True, HTTP_HOST=host, HTTP_X_FORWARDED_PROTO="https",
                            HTTP_ORIGIN=origin, HTTP_SEC_FETCH_SITE="same-origin", HTTP_X_D1_OPERATOR=token)
        diagnose(wrong_payload, "ENROLL_PAYLOAD"); count += 1
        with override_settings(PHYSICAL_LAB_ISSUER="invalid"):
            diagnose(post(""), "ISSUER_DECODE"); count += 1
        with patch("builtins.print",side_effect=OSError(sentinel)):
            assert web.api(post("",HTTP_X_D1_OPERATOR=""),"enroll-begin").status_code == 403
            count += 1
        diagnose(post("",HTTP_X_D1_OPERATOR=""), None, action="begin"); count += 1

        def fake_db():
            conn = MagicMock()
            conn.vendor = "postgresql"
            conn.settings_dict = {"HOST":db.LAB_HOST,"NAME":db.LAB_DB,"USER":db.LAB_ROLE,
                "OPTIONS":{"sslmode":"verify-full","sslrootcert":settings.PHYSICAL_LAB_CA_FILE,"gssencmode":"disable"}}
            conn.get_autocommit.return_value = True
            conn.in_atomic_block = False
            conn.connection.info.ssl_in_use = True
            cur = conn.cursor.return_value.__enter__.return_value
            cur.fetchone.side_effect = [(db.LAB_DB,db.LAB_ROLE,160016), ("",None,None),
                                       (1000,), ("unknown","",None,None)]
            return conn,cur
        for expected in ("DB_AUTOCOMMIT","DB_CONFIG","DB_CONNECT","DB_IDENTITY_QUERY","DB_IDENTITY",
                         "DB_TRANSACTION_ENTER","DB_SESSION_ROW","ENROLL_SESSION_FRESH",
                         "ENROLL_PENDING","ENROLL_AUTHORITY_FRESH","ENROLL_PENDING_WRITE","DB_TRANSACTION_EXIT"):
            conn,cur = fake_db()
            atomic = MagicMock(side_effect=lambda **kw: nullcontext())
            if expected == "DB_AUTOCOMMIT": conn.get_autocommit.side_effect = OSError(sentinel)
            elif expected == "DB_CONFIG": conn.settings_dict["OPTIONS"]["sslmode"] = "disable"
            elif expected == "DB_CONNECT": conn.cursor.side_effect = OSError(sentinel)
            elif expected == "DB_IDENTITY_QUERY": cur.execute.side_effect = OSError(sentinel)
            elif expected == "DB_IDENTITY": cur.fetchone.side_effect = [("wrong",db.LAB_ROLE,160016)]
            elif expected == "DB_TRANSACTION_ENTER": atomic.side_effect = OSError(sentinel)
            elif expected == "DB_SESSION_ROW": cur.fetchone.side_effect = [(db.LAB_DB,db.LAB_ROLE,160016),None]
            elif expected == "ENROLL_SESSION_FRESH": cur.fetchone.side_effect = [(db.LAB_DB,db.LAB_ROLE,160016),("nonempty",None,None),(1000,)]
            elif expected == "ENROLL_PENDING": cur.fetchone.side_effect = [(db.LAB_DB,db.LAB_ROLE,160016),("",'{"expires":2000}',None),(1000,)]
            elif expected == "ENROLL_AUTHORITY_FRESH": cur.fetchone.side_effect = [(db.LAB_DB,db.LAB_ROLE,160016),("",None,None),(1000,),("reserved","",None,None)]
            elif expected == "ENROLL_PENDING_WRITE":
                def execute(sql, *args):
                    if sql.startswith("UPDATE "): raise OSError(sentinel)
                cur.execute.side_effect = execute
            else:
                context = MagicMock()
                context.__exit__.side_effect = OSError(sentinel)
                atomic.side_effect = None
                atomic.return_value = context
            with patch.object(db,"connection",conn), patch.object(db.transaction,"atomic",atomic):
                diagnose(post(""),expected)
            count += 1
        # Hosted connection diagnostics exercise the real web composition.
        connection_cases = (
            ("DB_ATOMIC", None),
            ("DB_LIBPQ", None),
            ("DB_OPEN_TLS_CERT", "certificate verify failed"),
            ("DB_OPEN_AUTH", "password authentication failed"),
            ("DB_OPEN_DNS", "could not translate host name"),
            ("DB_OPEN_TIMEOUT", "timeout expired"),
            ("DB_OPEN_NETWORK", "connection refused"),
            ("DB_OPEN_UNKNOWN", "unclassified failure"),
            ("DB_TLS_ACTIVE", None),
            ("DB_AUTOCOMMIT", None),
        )
        for expected, detail in connection_cases:
            conn,cur = fake_db()
            atomic = MagicMock()
            version = 150000 if expected == "DB_LIBPQ" else 160000
            if expected == "DB_ATOMIC": conn.in_atomic_block = True
            elif detail is not None: conn.ensure_connection.side_effect = OSError(detail + " " + sentinel)
            elif expected == "DB_TLS_ACTIVE": conn.connection.info.ssl_in_use = False
            elif expected == "DB_AUTOCOMMIT": conn.get_autocommit.return_value = False
            with patch.object(db,"connection",conn), patch.object(db.transaction,"atomic",atomic), patch("psycopg2.extensions.libpq_version",return_value=version):
                diagnose(post(""),expected)
            atomic.assert_not_called()
            conn.cursor.assert_not_called()
            if expected in ("DB_ATOMIC","DB_LIBPQ"): conn.ensure_connection.assert_not_called()
        # A bad hosted configuration must not attempt connection or SQL.
        conn,cur = fake_db()
        conn.settings_dict["OPTIONS"]["sslrootcert"] = "wrong"
        with patch.object(db,"connection",conn):
            diagnose(post(""),"DB_CONFIG")
        conn.ensure_connection.assert_not_called()
        conn.cursor.assert_not_called()
        class AuthFailure(Exception):
            pgcode = "28P01"
        class DatabaseFailure(Exception):
            pgcode = "3D000"
        class CapacityFailure(Exception):
            pgcode = "53300"
        class UnavailableFailure(Exception):
            pgcode = "57P03"
        for error, expected in (
            (AuthFailure(sentinel),"DB_OPEN_AUTH"),
            (DatabaseFailure(sentinel),"DB_OPEN_DATABASE"),
            (CapacityFailure(sentinel),"DB_OPEN_CAPACITY"),
            (UnavailableFailure(sentinel),"DB_OPEN_UNAVAILABLE"),
        ):
            wrapped = RuntimeError(sentinel)
            wrapped.__cause__ = error
            conn,cur = fake_db()
            conn.ensure_connection.side_effect = wrapped
            with patch.object(db,"connection",conn):
                diagnose(post(""),expected)
            conn.cursor.assert_not_called()
        for field, value in (("sslrootcert", "system"), ("gssencmode", "prefer")):
            conn,cur = fake_db()
            conn.settings_dict["OPTIONS"][field] = value
            with patch.object(db,"connection",conn):
                diagnose(post(""),"DB_CONFIG")
            conn.ensure_connection.assert_not_called()
            conn.cursor.assert_not_called()
        print("PHYSICAL_DB_CONNECT_DIAGNOSTICS_PASS 17")
        conn,cur = fake_db()
        captured = StringIO()
        with patch.object(db,"connection",conn), patch.object(db.transaction,"atomic",side_effect=lambda **kw:nullcontext()), redirect_stderr(captured):
            result = web.api(post(""),"enroll-begin")
        assert result.status_code == 200 and set(json.loads(result.content)) == {"create","prove"}
        assert not captured.getvalue()
        assert sum(call.args[0].startswith("UPDATE ") for call in cur.execute.call_args_list) == 1
        count += 1
    assert count == 28, count
    print("PHYSICAL_ENROLL_DIAGNOSTICS_PASS 28")
    print("ISOLATED", libpq_version())
"""
cases = {
    "valid": base,
    "all_markers_missing": {},
    "missing_flag": {k:v for k,v in base.items() if k != "IAMINA_PHYSICAL_E2E"},
    "wrong_project": {**base, "VERCEL_PROJECT_ID": "wrong"},
    "production": {**base, "VERCEL_ENV": "production"},
    "wrong_db": {**base, "DATABASE_URL": "postgresql://owner:unused@wrong.test/other"},
    "missing_issuer": {k:v for k,v in base.items() if k != "IAMINA_PHYSICAL_ISSUER_PKCS8"},
    "wrong_db_host_only": {**base, "DATABASE_URL": base["DATABASE_URL"].replace(db_url.hostname, "wrong.example.invalid")},
    "wrong_db_role_only": {**base, "DATABASE_URL": base["DATABASE_URL"].replace(db_url.username + ":", "synthetic_old_runtime:")},
    "wrong_db_name_only": {**base, "DATABASE_URL": base["DATABASE_URL"].replace(db_url.path + "?", "/synthetic_old_database?")},
}
# Refuse weakened or caller-selected trust, even before the pinned override.
for name, query in (
    ("tls_mode_downgrade", "sslmode=require&sslrootcert=system"),
    ("tls_root_missing", "sslmode=verify-full"),
    ("tls_root_override", "sslmode=verify-full&sslrootcert=%2Ftmp%2Fhostile.pem"),
    ("tls_root_duplicate", "sslmode=verify-full&sslrootcert=system&sslrootcert=system"),
    ("tls_gss_override", "sslmode=verify-full&sslrootcert=system&gssencmode=prefer"),
):
    cases[name] = {**base, "DATABASE_URL": base["DATABASE_URL"].split("?")[0]+"?"+query}
# Exercise each boot gate independently for both missing and invalid values.
boot_fields = (
    ("VERCEL", "VERCEL"), ("VERCEL_ENV", "VERCEL_ENV"),
    ("VERCEL_PROJECT_ID", "PROJECT"), ("IAMINA_PHYSICAL_E2E", "PHYSICAL_FLAG"),
    ("IAMINA_D1_SAFARI_LAB_ONLY", "SAFARI_FLAG"), ("IAMINA_ENV", "LAB_ENV"),
)
boot_expected = {"all_markers_missing":"VERCEL", "missing_flag":"PHYSICAL_FLAG",
                 "wrong_project":"PROJECT", "production":"VERCEL_ENV"}
for field, code in boot_fields:
    missing = "boot_missing_" + field
    wrong = "boot_wrong_" + field
    cases[missing] = {k:v for k,v in base.items() if k != field}
    cases[wrong] = {**base, field:"SYNTHETIC_VALUE_MUST_NOT_APPEAR"}
    boot_expected[missing] = boot_expected[wrong] = code
if target == "cutover":
    for field in ("VERCEL_PROJECT_ID", "VERCEL_URL", "IAMINA_PHYSICAL_E2E",
                  "IAMINA_D1_SAFARI_LAB_ONLY", "DATABASE_URL"):
        name = "legacy_pin_" + field
        cases[name] = {**base, field: old_base[field]}
        if field in dict(boot_fields):
            boot_expected[name] = dict(boot_fields)[field]
for name, config in cases.items():
    env = {k:os.environ[k] for k in ("PATH","SYSTEMROOT","WINDIR") if k in os.environ}
    env.update(config)
    result = subprocess.run([sys.executable, "-I", "-B", "-c", program, str(payload)],
                            cwd=payload, env=env, text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, (name, result.stderr)
    lines = result.stdout.strip().splitlines()
    if name == "valid":
        assert len(lines) == 6 and lines[:5] == [
            "PHYSICAL_ASSET_DIAGNOSTICS_PASS 13", "PHYSICAL_FORWARDED_POLICY_PASS 19",
            "PHYSICAL_LEGACY_BOUNDARY_PASS 17",
            "PHYSICAL_DB_CONNECT_DIAGNOSTICS_PASS 17", "PHYSICAL_ENROLL_DIAGNOSTICS_PASS 28"
        ], (name, lines)
        version = lines[5].removeprefix("ISOLATED ")
        assert lines[5].startswith("ISOLATED ") and version.isascii() and version.isdecimal() and int(version) >= 160000, (name, lines)
    else:
        assert lines == ["REFUSED"], (name, lines)
        expected = "D1_PHYSICAL_BOOT_REFUSED " + boot_expected[name] if name in boot_expected else ""
        assert result.stderr.strip() == expected, (name, "unexpected boot diagnostic")
        assert "SYNTHETIC_VALUE_MUST_NOT_APPEAR" not in result.stdout + result.stderr
    print("PHYSICAL_PACKAGE_CASE_PASS", name, result.stdout.strip())
# Real libpq TLS verification, on loopback only, without real DB credentials
# or SQL. A tiny PostgreSQL SSLRequest peer accepts no application traffic
# except a startup packet after verified TLS, then deliberately returns FATAL.
import socket
import ssl
import struct
import threading
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta, timezone
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
import psycopg2

def make_cert(name, issuer=None, ca_key=None, *, is_ca=False):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(subject)
        .issuer_name(issuer.subject if issuer else subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=is_ca,path_length=None),critical=True))
    if not is_ca:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]),critical=False)
    return key, builder.sign(ca_key or key,hashes.SHA256())

with TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    ca_key, ca = make_cert("Synthetic test CA",is_ca=True)
    _, wrong_ca = make_cert("Untrusted test CA",is_ca=True)
    key, leaf = make_cert("lab.example.invalid",ca,ca_key)
    for name, cert in (("ca.pem",ca),("wrong.pem",wrong_ca),("leaf.pem",leaf)):
        (tmp/name).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (tmp/"key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(str(tmp/"leaf.pem"),str(tmp/"key.pem"))
    def trial(host, roots, accepted):
        seen = []
        failures = []
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen(1)
            listener.settimeout(5)
            port = listener.getsockname()[1]
            def peer():
                try:
                    with listener.accept()[0] as raw:
                        raw.settimeout(5)
                        initial = b""
                        while len(initial) < 8:
                            chunk = raw.recv(8-len(initial))
                            if not chunk:
                                raise AssertionError("incomplete SSLRequest")
                            initial += chunk
                        assert initial == struct.pack("!II",8,80877103)
                        raw.sendall(b"S")
                        try:
                            with server_context.wrap_socket(raw,server_side=True) as tls:
                                header = tls.recv(4)
                                if header:
                                    while len(header) < 4:
                                        part = tls.recv(4-len(header))
                                        assert part
                                        header += part
                                    length = struct.unpack("!I",header)[0]
                                    assert 8 <= length <= 4096
                                    startup = b""
                                    while len(startup) < length-4:
                                        part = tls.recv(length-4-len(startup))
                                        assert part
                                        startup += part
                                    assert startup[:4] == struct.pack("!I",196608)
                                    seen.append(True)
                                    payload = bytes([0]).join((b"SFATAL", b"VFATAL", b"C28000", b"MSYNTHETIC_TLS_VERIFIED", b"", b""))
                                    tls.sendall(b"E"+struct.pack("!I",len(payload)+4)+payload)
                        except (ssl.SSLError, ConnectionResetError):
                            if accepted:
                                raise
                except Exception as exc:
                    failures.append(type(exc).__name__)
            worker = threading.Thread(target=peer,daemon=True)
            worker.start()
            try:
                psycopg2.connect(host=host,hostaddr="127.0.0.1",port=port,
                    dbname="synthetic",user="synthetic",sslmode="verify-full",
                    sslrootcert=str(tmp/roots),gssencmode="disable",connect_timeout=3)
                raise AssertionError("unexpected DB session")
            except psycopg2.OperationalError as exc:
                detail = str(exc).lower()
                if accepted:
                    assert "synthetic_tls_verified" in detail
                else:
                    assert "synthetic_tls_verified" not in detail
                    assert "certificate" in detail or "host name" in detail
            finally:
                worker.join(7)
            assert not worker.is_alive() and not failures, failures
            assert bool(seen) is accepted
    trial("lab.example.invalid","ca.pem",True)
    trial("lab.example.invalid","wrong.pem",False)
    trial("wrong.example.invalid","ca.pem",False)
print("PHYSICAL_TLS_LIBPQ_PASS 3")
assert len(boot_fields) == 6
print("PHYSICAL_BOOT_DIAGNOSTICS_PASS", 2 * len(boot_fields))
print("PHYSICAL_PACKAGE_PASS", len(cases), manifest["source_sha"], manifest["archive_sha256"])
if target == "cutover":
    print("CUTOVER_PACKAGE_PASS", len(cases), manifest["source_sha"], manifest["archive_sha256"])
