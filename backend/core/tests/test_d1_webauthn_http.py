"""Real HTTP-native WebAuthn proof; explicit opt-in and no clinical rights."""
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from django.db import connection
from django.test import Client, override_settings

from core.models import D1WebAuthnCeremony, D1WebAuthnCredential, D1ProvisionOperation
from core.tests import test_d1_webauthn_identity as wire
from core.tests.test_d1_session_http import post, b64

pytestmark = pytest.mark.django_db(transaction=True)
ORIGIN = wire.ORIGIN
PASSWORD = wire.PASSWORD
ROOT = "/api/v1/d1/webauthn/"
EB, EF, AB, AF = [ROOT + path for path in
                 ("enroll/begin", "enroll/finish", "assert/begin", "assert/finish")]


@pytest.fixture(autouse=True)
def isolated(settings):
    assert connection.vendor == "postgresql"
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    assert connection.settings_dict["NAME"] == "test_iamina_phase1_ci"
    connection.ensure_connection()
    assert 160000 <= connection.pg_version < 170000
    settings.IAMINA_D1_HTTP_MODE = "admission"
    settings.IAMINA_D1_WEB_ORIGIN = ORIGIN
    settings.IAMINA_D1_WEBAUTHN_HTTP_ENABLED = True
    settings.AUTH_ABUSE_LIMITS = {
        "d1_probe_ip": (100, 600), "d1_probe_account": (100, 600),
    }


@pytest.fixture
def identity():
    return wire.account("d1-wa-http")


def begin(path, token):
    import base64
    response = post(path, {"password": PASSWORD}, token, origin=ORIGIN)
    assert response.status_code == 200, response.content
    assert response["Cache-Control"] == "no-store"
    data = response.json()
    assert data["admissionAuthorized"] is False

    def decode(value):
        return None if value is None else base64.urlsafe_b64decode(value+"="*((-len(value))%4))

    return SimpleNamespace(ceremony_id=data["ceremonyId"],
        create_challenge=decode(data["createChallenge"]),
        proof_challenge=decode(data["proofChallenge"]),
        user_handle=decode(data["userHandle"]),
        credential_id=decode(data["credentialId"]))


def enroll_body(key, opts):
    return {"ceremonyId": opts.ceremony_id, "registration": b64(wire.registration(key, opts)),
            "assertion": b64(wire.assertion(key, opts))}


def test_http_enrollment_and_assertion_never_admit(identity):
    token = wire.login(identity)
    key = ec.generate_private_key(ec.SECP256R1())
    opts = begin(EB, token)
    data = enroll_body(key, opts)
    assert post(EF, data, token).json() == {"proofVerified": True, "admissionAuthorized": False}
    assert post(EF, data, token).status_code == 403
    assert post(EB, {"password": PASSWORD}, token).status_code == 403
    opts = begin(AB, token)
    assert opts.credential_id == wire.wire.CID
    data = {"ceremonyId": opts.ceremony_id,
            "assertion": b64(wire.assertion(key, opts, count=2))}
    assert post(AF, data, token).json() == {"proofVerified": True, "admissionAuthorized": False}
    assert post(AF, data, token).status_code == 403
    assert D1WebAuthnCredential.objects.get(owner=identity).sign_count == 2
    assert not D1ProvisionOperation.objects.exists()


def test_http_scope_session_and_origin_binding(identity):
    a, b = wire.login(identity), wire.login(identity)
    key = ec.generate_private_key(ec.SECP256R1())
    opts = begin(EB, a)
    data = enroll_body(key, opts)
    assert post(EF, data, b).status_code == 403
    assert post(EF, data, a, origin="https://foreign.invalid").status_code == 403
    assert post(AF, {"ceremonyId": opts.ceremony_id,
                     "assertion": data["assertion"]}, a).status_code == 403
    assert D1WebAuthnCeremony.objects.filter(owner=identity).exists()
    assert post(EF, data, a).status_code == 200


@pytest.mark.parametrize("mode,enabled,status", [
    ("legacy",True,404), ("admission",False,503), ("quarantine",True,503),
    ("admission","true",503),
])
def test_http_default_and_mode_gate(identity, mode, enabled, status):
    token = wire.login(identity)
    with override_settings(IAMINA_D1_HTTP_MODE=mode, IAMINA_D1_WEBAUTHN_HTTP_ENABLED=enabled):
        assert post(EB, {"password":PASSWORD}, token).status_code == status
    assert not D1WebAuthnCeremony.objects.exists()


def test_http_rejects_cookie_malformed_and_foreign_inputs(identity):
    token = wire.login(identity)
    client = Client()
    client.force_login(identity)
    payload = {"password":PASSWORD}
    assert post(EB, payload, token, client=client).status_code == 403
    assert post(EB, payload, None).status_code in (403,401)
    assert post(EB, payload, token, secure=False).status_code == 403
    assert post(EB+"?x=1", payload, token).status_code == 403
    assert post(EB, {"password":PASSWORD,"owner":identity.pk}, token).status_code == 403
    assert post(EB, b'{"password":"x","password":"y"}', token).status_code == 403
    assert post(EB, {"password":"x"*4096}, token).status_code == 403
    assert post(EF, {"ceremonyId":"a"*64,"assertion":"x"*98305,
                     "registration":"eA"}, token).status_code == 403
    assert not D1WebAuthnCeremony.objects.exists()


def test_http_rate_limit_shared_and_no_mutation(identity):
    token = wire.login(identity)
    with override_settings(AUTH_ABUSE_LIMITS={"d1_probe_ip":(1,600),
                                              "d1_probe_account":(1,600)}):
        assert post(EB, {"password":"wrong"}, token).status_code == 403
        response = post(EB, {"password":PASSWORD}, token)
        assert response.status_code == 429 and int(response["Retry-After"]) > 0
    assert not D1WebAuthnCeremony.objects.exists()


@pytest.fixture
def native_transport(use_tls, tmp_path):
    """Qualification-only loopback TLS; no trusted proxy header or hosted TLS claim."""
    if not use_tls:
        yield lambda path, body, headers: Client().post(
            path, secure=True, data=body, content_type="application/json", **headers)
        return
    import datetime
    import http.client
    import ipaddress
    import json
    import os
    import socket
    import ssl
    from threading import Thread
    from wsgiref.simple_server import WSGIRequestHandler, make_server
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
    from django.core.handlers.wsgi import WSGIHandler
    from django.db import connections

    if os.environ.get("IAMINA_D1_NATIVE_BROWSER_CI") != "1":
        pytest.skip("explicit isolated browser CI only")
    assert os.environ.get("GITHUB_ACTIONS") == "true"
    assert connection.vendor == "postgresql"
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    assert connection.settings_dict["NAME"] == "test_iamina_phase1_ci"
    assert 160000 <= connection.pg_version < 170000
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "IAMINA ephemeral CI TLS")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(minutes=15))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
        .sign(key, hashes.SHA256()))
    certfile, keyfile = tmp_path / "ci-cert.pem", tmp_path / "ci-key.pem"
    certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile.touch(mode=0o600)
    keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(certfile, keyfile)
    client_context = ssl.create_default_context(cafile=str(certfile))
    client_context.minimum_version = ssl.TLSVersion.TLSv1_2
    assert client_context.check_hostname and client_context.verify_mode == ssl.CERT_REQUIRED
    app = WSGIHandler()
    observed = []
    class TLSHandler(WSGIRequestHandler):
        def get_environ(self):
            env = super().get_environ()
            assert isinstance(self.connection, ssl.SSLSocket) and self.connection.cipher()
            # Derive HTTPS from the actual accepted TLS socket, never an HTTP header.
            env["HTTPS"] = "on"
            return env
        def log_message(self, *_args):
            pass
    def guarded_app(env, start):
        assert env["wsgi.url_scheme"] == "https"
        assert not any(k.startswith("HTTP_X_FORWARDED") for k in env)
        assert connection.vendor == "postgresql"
        assert connection.settings_dict["HOST"] == "127.0.0.1"
        assert connection.settings_dict["NAME"] == "test_iamina_phase1_ci"
        observed.append(env["PATH_INFO"])
        return app(env, start)
    with make_server("127.0.0.1", 0, guarded_app, handler_class=TLSHandler) as server:
        server.socket = server_context.wrap_socket(server.socket, server_side=True)
        port = server.server_port
        def serve():
            try:
                server.serve_forever(poll_interval=0.05)
            finally:
                connections.close_all()
        thread = Thread(target=serve, daemon=True)
        thread.start()
        try:
            for trust, host in [(ssl.create_default_context(), "127.0.0.1"),
                                (client_context, "wrong.example.invalid")]:
                with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
                    with pytest.raises(ssl.SSLCertVerificationError):
                        with trust.wrap_socket(raw, server_hostname=host):
                            pytest.fail("invalid TLS peer accepted")
            assert observed == []
            class Reply:
                def __init__(self, raw):
                    self.status_code = raw.status
                    self.headers = raw.headers
                    self.content = raw.read()
                def json(self):
                    return json.loads(self.content)
                def __getitem__(self, key):
                    return self.headers[key]
                def get(self, key, default=None):
                    return self.headers.get(key, default)
            def post_tls(path, body, headers):
                h = {"Content-Type": "application/json"}
                for k, v in headers.items():
                    assert k in ("HTTP_ORIGIN", "HTTP_AUTHORIZATION")
                    h[k.removeprefix("HTTP_").replace("_", "-")] = v
                conn = http.client.HTTPSConnection("127.0.0.1", port,
                    context=client_context, timeout=10)
                try:
                    conn.connect()
                    assert conn.sock.version() in ("TLSv1.2", "TLSv1.3")
                    conn.request("POST", path, body=body.encode("utf8"), headers=h)
                    return Reply(conn.getresponse())
                finally:
                    conn.close()
            post_tls.observed = observed
            yield post_tls
        finally:
            server.shutdown()
            thread.join(timeout=5)
            assert not thread.is_alive()


@pytest.mark.parametrize("via_proxy,use_tls,via_flutter,locale",
                         [(False, False, False, "fr-MA"), (True, False, False, "fr-MA"),
                          (True, True, False, "fr-MA"), (True, True, True, "fr-MA"),
                          (True, True, True, "ar-MA")],
                         ids=["direct", "preview_proxy", "preview_proxy_tls", "flutter_proxy_tls_fr", "flutter_proxy_tls_ar"])
def test_browser_native_routes_two_owners_without_admission(identity, settings, via_proxy, use_tls, via_flutter, locale, native_transport):
    """Chromium virtual WebAuthn -> exact Django middleware and PG16.
    Browser HTTPS remains intercepted; optional upstream TLS is real loopback only.
    """
    import base64
    import json
    import os
    import selectors
    import subprocess
    import time
    from pathlib import Path
    from core.models import D1VaultInventory
    from core.native_auth import NativeTokenError, verify_native_token

    if os.environ.get("IAMINA_D1_NATIVE_BROWSER_CI") != "1":
        pytest.skip("explicit isolated browser CI only")
    assert os.environ.get("GITHUB_ACTIONS") == "true"
    assert os.environ.get("DATABASE_URL") == (
        "postgresql://postgres:postgres@127.0.0.1:5432/iamina_phase1_ci")
    origin = "https://iamina-review-qa0000001.vercel.app" if via_proxy else ORIGIN
    settings.IAMINA_D1_WEB_ORIGIN = origin
    other = wire.account("d1-wa-http-b")
    root = Path(__file__).resolve().parents[3]
    cmd = ["node", str(root / "frontend/tool/d1_native_django_browser_probe.cjs")]
    allowed = {EB, EF, AB, AF, "/api/v1/auth/login", "/api/v1/auth/logout"}
    logins = {}
    counts = {}
    statuses = {}
    signed_counts = {identity.email: [], other.email: []}
    signed_ids = {}
    done = False
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=None, text=True, bufsize=1) as proc:
        try:
            proc.stdin.write(json.dumps({"origin": origin, "viaProxy": via_proxy, "viaFlutter": via_flutter, "locale": locale, "password": PASSWORD,
                "emailA": identity.email, "emailB": other.email}) + "\n")
            proc.stdin.flush()
            deadline = time.monotonic() + 110
            with selectors.DefaultSelector() as sel:
                sel.register(proc.stdout, selectors.EVENT_READ)
                for _ in range(24):
                    left = deadline - time.monotonic()
                    assert left > 0 and sel.select(left), "browser relay timed out"
                    line = proc.stdout.readline(200000)
                    assert line and line.endswith("\n"), "browser relay terminated"
                    msg = json.loads(line)
                    if msg == {"done": True}:
                        done = True
                        break
                    assert set(msg) == {"path", "origin", "authorization", "body"}
                    path = msg["path"]
                    assert path in allowed
                    is_proof = path in (EB, EF, AB, AF)
                    assert msg["origin"] == (origin if is_proof or not via_proxy else None)
                    body = msg["body"]
                    assert isinstance(body, str) and len(body.encode("utf8")) <= 98304
                    auth = msg["authorization"]
                    headers = {"HTTP_ORIGIN": msg["origin"]} if msg["origin"] else {}
                    if path == "/api/v1/auth/login":
                        assert auth is None
                        assert json.loads(body)["email"] in (identity.email, other.email)
                    else:
                        assert auth in ("Bearer " + token for token in logins.values())
                        headers["HTTP_AUTHORIZATION"] = auth
                    response = native_transport(path, body, headers)
                    if path == "/api/v1/auth/login":
                        assert response.status_code == 200
                        payload = response.json()
                        logins[json.loads(body)["email"]] = payload["access_token"]
                    counts[path] = counts.get(path, 0) + 1
                    statuses.setdefault(path, []).append(response.status_code)
                    if path in (EF, AF):
                        assert response.status_code == 200
                        assert response.json() == {"proofVerified": True, "admissionAuthorized": False}
                        email = next(email for email, token in logins.items()
                                     if auth == "Bearer " + token)
                        def decode_b64(value):
                            return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
                        packet = json.loads(decode_b64(json.loads(body)["assertion"]))
                        auth_data = decode_b64(packet["response"]["authenticatorData"])
                        assert len(auth_data) >= 37
                        counter = int.from_bytes(auth_data[33:37], "big")
                        assert counter > (signed_counts[email][-1] if signed_counts[email] else 0)
                        signed_counts[email].append(counter)
                        cid = decode_b64(packet["rawId"])
                        assert signed_ids.setdefault(email, cid) == cid
                        owner = identity if email == identity.email else other
                        stored = D1WebAuthnCredential.objects.get(owner=owner)
                        assert stored.sign_count == counter and bytes(stored.credential_id) == cid
                        # A logout must not modify or advance the other account's proof.
                        previous = other if owner == identity else identity
                        if signed_counts[previous.email]:
                            assert D1WebAuthnCredential.objects.get(owner=previous).sign_count == signed_counts[previous.email][-1]
                    proc.stdin.write(json.dumps({"status": response.status_code,
                        "body": response.content.decode("utf8"),
                        "contentType": response["Content-Type"],
                        "cacheControl": response.get("Cache-Control", "")}) + "\n")
                    proc.stdin.flush()
            assert done and proc.wait(timeout=10) == 0, "browser composition refused"
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
    assert counts == {"/api/v1/auth/login": 2, EB: 2, EF: 2,
                      AB: 4, AF: 3, "/api/v1/auth/logout": 1}
    a, b = [D1WebAuthnCredential.objects.get(owner=u) for u in (identity, other)]
    assert bytes(a.credential_id) != bytes(b.credential_id)
    assert statuses == {"/api/v1/auth/login": [200, 200], EB: [200, 200],
                        EF: [200, 200], AB: [200, 403, 200, 200],
                        AF: [200, 200, 200], "/api/v1/auth/logout": [200]}
    # WebAuthn counters may be authenticator-wide, not per credential.
    assert len(signed_counts[identity.email]) == 2
    assert len(signed_counts[other.email]) == 3
    assert a.sign_count == signed_counts[identity.email][-1]
    assert b.sign_count == signed_counts[other.email][-1]
    with pytest.raises(NativeTokenError):
        verify_native_token(logins[identity.email])
    assert verify_native_token(logins[other.email]).pk == other.pk
    assert not D1WebAuthnCeremony.objects.exists()
    assert not D1ProvisionOperation.objects.exists()
    assert not D1VaultInventory.objects.exists()
    if use_tls:
        assert len(native_transport.observed) == 14
        print("D1_NATIVE_LOOPBACK_TLS_PASS: 14 WSGI requests, verified certificate, untrusted issuer and wrong hostname rejected")
    print("D1_NATIVE_DJANGO_BROWSER_PASS: two native owners, virtual WebAuthn, logout A, B remains valid, no admission; proxy=" + str(via_proxy) + "; tls=" + str(use_tls) + "; flutter=" + str(via_flutter) + "; locale=" + locale)
