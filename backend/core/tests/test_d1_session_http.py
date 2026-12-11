"""Real Django HTTP login -> origin-bound probe on isolated PostgreSQL16."""
import base64
import hashlib
import json
from fnmatch import fnmatchcase
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, override_settings
from django.utils import timezone

from core.d1_session_proof import SessionProofRefused, verify_native_session_proof
from core.models import BasePatientProfile, D1SessionChallenge, D1VaultInventory, AuthAbuseBucket
from core.native_auth import issue_native_token, revoke_native_tokens

pytestmark = pytest.mark.django_db(transaction=True)
ORIGIN = "https://iamina-web.example.invalid"
PASSWORD = "synthetic-native-http-2026!"
BEGIN = "/api/v1/d1/session/begin"
FINISH = "/api/v1/d1/session/finish"


@pytest.fixture(autouse=True)
def isolated(settings):
    assert connection.vendor == "postgresql"
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    assert connection.settings_dict["NAME"] == "test_iamina_phase1_ci"
    connection.ensure_connection()
    assert 160000 <= connection.pg_version < 170000
    settings.IAMINA_D1_HTTP_MODE = "admission"
    settings.IAMINA_D1_WEB_ORIGIN = ORIGIN
    settings.AUTH_ABUSE_LIMITS = {
        "d1_probe_ip": (100, 600), "d1_probe_account": (100, 600),
    }


def account(name):
    user = get_user_model().objects.create_user(
        username=name, email=name + "@example.invalid", password=PASSWORD)
    BasePatientProfile.objects.create(patient=user)
    return user


@pytest.fixture
def identity():
    return account("d1-http-a")


@pytest.fixture
def key():
    return ec.generate_private_key(ec.SECP256R1())


def b64(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def pub(key):
    return b64(key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))


def sig(key, message):
    r, s = decode_dss_signature(key.sign(message.encode("ascii"), ec.ECDSA(hashes.SHA256())))
    return b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


def login(user):
    r = Client().post("/api/v1/auth/login", data=json.dumps({
        "email": user.email, "password": PASSWORD}),
        content_type="application/json", secure=True, HTTP_ORIGIN=ORIGIN)
    assert r.status_code == 200, r.content
    assert r["Cache-Control"] == "no-store"
    assert r.json()["user"]["id"] == user.pk
    return r.json()["access_token"]


def post(path, data, token=None, *, origin=ORIGIN, secure=True, client=None, **kw):
    headers = {"HTTP_ORIGIN": origin}
    if token is not None:
        headers["HTTP_AUTHORIZATION"] = "Bearer " + token
    headers.update(kw)
    raw = data if isinstance(data, bytes) else json.dumps(data)
    return (client or Client()).post(path, data=raw, secure=secure,
                                    content_type="application/json", **headers)


def begin(token, key):
    r = post(BEGIN, {"password": PASSWORD, "publicKey": pub(key)}, token)
    assert r.status_code == 200, r.content
    assert r["Cache-Control"] == "no-store"
    return r.json()


def complete(token, key, challenge, **kw):
    return post(FINISH, {"nonce": challenge["nonce"],
                         "signature": sig(key, challenge["message"])}, token, **kw)


def test_real_login_probe_one_shot_never_admits(identity, key):
    a, b = login(identity), login(identity)
    assert a != b
    c = begin(a, key)
    fields = json.loads(c["message"])
    material = json.dumps(["IAMINA-D1-HTTP-SESSION-V1", ORIGIN, a],
                          separators=(",", ":"), ensure_ascii=True).encode("ascii")
    assert fields[-1] == hashlib.sha256(material).hexdigest()
    assert c["admissionAuthorized"] is False
    assert complete(b, key, c).status_code == 403
    signature = base64.urlsafe_b64decode(sig(key, c["message"]) + "==")
    with pytest.raises(SessionProofRefused):
        verify_native_session_proof(a, c["nonce"], signature)
    assert not D1SessionChallenge.objects.get(owner=identity).consumed
    r = complete(a, key, c)
    assert r.status_code == 200
    assert r.json() == {"proofVerified": True, "admissionAuthorized": False}
    assert complete(a, key, c).status_code == 403
    assert not D1VaultInventory.objects.exists()


def test_origin_switch_cannot_consume_old_proof(identity, key):
    token = login(identity)
    c = begin(token, key)
    with override_settings(IAMINA_D1_WEB_ORIGIN="https://other.example.invalid"):
        assert complete(token, key, c, origin="https://other.example.invalid").status_code == 403
    assert complete(token, key, c).status_code == 200


def test_foreign_and_revoked_session(identity, key):
    a = login(identity)
    b = login(account("d1-http-b"))
    c = begin(a, key)
    assert complete(b, key, c).status_code == 403
    revoke_native_tokens(identity)
    assert complete(a, key, c).status_code == 403
    assert post(BEGIN, {"password": PASSWORD, "publicKey": pub(key)}, a).status_code == 403
    assert not D1VaultInventory.objects.exists()


@pytest.mark.parametrize("mode,expected", [("legacy", 404), ("quarantine", 503), ("unknown", 503)])
def test_off_by_default(identity, key, mode, expected):
    token = issue_native_token(identity)
    with override_settings(IAMINA_D1_HTTP_MODE=mode):
        assert post(BEGIN, {"password": PASSWORD, "publicKey": pub(key)}, token).status_code == expected
    assert not D1SessionChallenge.objects.exists()


@pytest.mark.parametrize("origin,secure", [("", True), ("null", True),
    ("https://evil.example.invalid", True), (ORIGIN + "/", True), (ORIGIN, False)])
def test_origin_and_tls_refused(identity, key, origin, secure):
    token = login(identity)
    r = post(BEGIN, {"password": PASSWORD, "publicKey": pub(key)}, token,
             origin=origin, secure=secure, HTTP_X_FORWARDED_PROTO="https")
    assert r.status_code == 403
    assert not D1SessionChallenge.objects.exists()


def test_cookie_only_and_conflicting_cookie_refused(identity, key):
    c = Client()
    c.force_login(identity)
    data = {"password": PASSWORD, "publicKey": pub(key)}
    assert post(BEGIN, data, client=c).status_code == 403
    b = login(account("d1-http-other-cookie"))
    assert post(BEGIN, data, b, client=c).status_code in (401, 403)
    assert not D1SessionChallenge.objects.exists()


@pytest.mark.parametrize("data", [b'{"password":"a","password":"b","publicKey":"AA"}',
    b'{"password":"a","publicKey":"AA","owner":1}', b'[]', b'null',
    b'{"password":1,"publicKey":"AA"}', b'{"password":"a","publicKey":"AA="}',
    b'x' * 4097])
def test_malformed_request_refused(identity, data):
    token = login(identity)
    r = post(BEGIN, data, token)
    assert r.status_code == 403
    assert not D1SessionChallenge.objects.exists()


def test_account_limit_persists_across_sessions_and_forwarded_headers(identity, key):
    a, b = login(identity), login(identity)
    data = {"password": "wrong", "publicKey": pub(key)}
    with override_settings(AUTH_ABUSE_LIMITS={
            "d1_probe_ip": (100, 600), "d1_probe_account": (2, 600)}):
        assert post(BEGIN, data, a).status_code == 403
        assert post(BEGIN, data, b, HTTP_X_FORWARDED_FOR="1.2.3.4").status_code == 403
        r = post(BEGIN, data, a, HTTP_X_FORWARDED_FOR="5.6.7.8")
        assert r.status_code == 429
        assert int(r["Retry-After"]) > 0
    assert AuthAbuseBucket.objects.filter(scope="d1_probe_account").count() == 1
    assert not D1SessionChallenge.objects.exists()


def test_legacy_routes_still_fenced_and_withdrawal_available(identity):
    token = login(identity)
    headers = {"HTTP_AUTHORIZATION": "Bearer " + token}
    c = Client()
    for method, path in (("GET", "/api/v1/logs"), ("POST", "/api/v1/logs"),
        ("POST", "/api/v1/logs/batch"), ("GET", "/api/v1/profile"),
        ("POST", "/api/v1/auth/register"), ("POST", "/api/v1/auth/firebase"),
        ("POST", "/api/v1/account/consent"), ("GET", "/api/v1/auth/me"),
        ("GET", "/api/docs"), ("GET", BEGIN), ("POST", BEGIN + "/")):
        assert c.generic(method, path, data=b"{}", content_type="application/json",
                         **headers).status_code == 503
    BasePatientProfile.objects.filter(patient=identity).update(ai_consent_given_at=timezone.now())
    r = c.delete("/api/v1/account/consent", **headers)
    assert r.status_code == 200
    assert BasePatientProfile.objects.get(patient=identity).ai_consent_given_at is None
    assert c.post("/api/v1/auth/logout", **headers).status_code == 200
    assert not D1VaultInventory.objects.exists()


def test_erasure_remains_available_without_probe(identity, key, monkeypatch):
    from django.core.cache import cache
    from media.documents import pending_cache

    token = login(identity)
    challenge = begin(token, key)
    # Erasure is an account right, not a positive vault operation. The
    # PostgreSQL-only job has no Redis service; exercise real purge logic
    # against an explicit synthetic Redis connection at its I/O boundary.
    user_id = identity.pk
    other = account("d1-http-erasure-other")
    own_key = cache.make_key(f"pulper:pending:{user_id}:synthetic").encode("ascii")
    other_key = cache.make_key(f"pulper:pending:{other.pk}:synthetic").encode("ascii")
    keys = {own_key, other_key}
    redis = Mock()
    redis.scan_iter.side_effect = lambda *, match, count: iter(
        sorted(k for k in keys if fnmatchcase(k.decode("ascii"), match)))

    def delete(*selected):
        count = len(keys.intersection(selected))
        keys.difference_update(selected)
        return count

    redis.delete.side_effect = delete
    get_connection = Mock(return_value=redis)
    monkeypatch.setattr(pending_cache, "get_redis_connection", get_connection)
    assert not D1SessionChallenge.objects.get(owner_id=user_id).consumed
    response = Client().delete("/api/v1/account",
        data=json.dumps({"confirm": "DELETE MY ACCOUNT"}),
        content_type="application/json", HTTP_AUTHORIZATION="Bearer " + token,
        secure=True)
    assert response.status_code == 200, response.content
    get_connection.assert_called_once_with("default")
    redis.scan_iter.assert_called_once_with(
        match=cache.make_key(f"pulper:pending:{user_id}:*"), count=100)
    redis.delete.assert_called_once_with(own_key)
    assert keys == {other_key}
    assert get_user_model().objects.filter(pk=other.pk).exists()
    assert not get_user_model().objects.filter(pk=user_id).exists()
    assert not D1SessionChallenge.objects.filter(owner_id=user_id).exists()
    assert complete(token, key, challenge).status_code == 403


def test_erasure_real_redis_ci(identity, key, settings):
    """Exercise the actual Redis cleanup, only in the isolated CI service."""
    import os
    from uuid import uuid4

    if os.environ.get("IAMINA_D1_REAL_REDIS_CI") != "1":
        pytest.skip("requires the explicit isolated Redis CI service")
    assert os.environ.get("GITHUB_ACTIONS") == "true"
    assert os.environ.get("DATABASE_URL") == (
        "postgresql://postgres:postgres@127.0.0.1:5432/iamina_phase1_ci"
    )
    assert os.environ.get("REDIS_URL") == "redis://127.0.0.1:6379/0"
    from django.core.cache import cache
    from django_redis import get_redis_connection

    configured = settings.CACHES["default"]
    assert configured["BACKEND"] == "django_redis.cache.RedisCache"
    assert configured["LOCATION"] == "redis://127.0.0.1:6379/0"
    # Every fixture key is namespaced and expires even if the test is aborted.
    settings.CACHES = {
        **settings.CACHES,
        "default": {
            **configured,
            "LOCATION": "redis://127.0.0.1:6389/0",
            "KEY_PREFIX": "iamina-d1-ci-" + uuid4().hex,
        },
    }
    redis = get_redis_connection("default")
    assert redis.ping() is True
    version = redis.info("server")["redis_version"]
    assert version.startswith("7.4.")
    token = login(identity)
    challenge = begin(token, key)
    user_id = identity.pk
    other = account("d1-http-redis-other")
    own = [cache.make_key(f"pulper:pending:{user_id}:{i}") for i in range(2)]
    foreign = cache.make_key(f"pulper:pending:{other.pk}:synthetic")
    unrelated = cache.make_key(f"unrelated:{user_id}:synthetic")
    keys = [*own, foreign, unrelated]
    created = []
    try:
        for fixture_key in keys:
            assert redis.set(fixture_key, b"synthetic", ex=120, nx=True)
            created.append(fixture_key)
        assert redis.exists(*keys) == len(keys)
        assert not D1SessionChallenge.objects.get(owner_id=user_id).consumed
        response = Client().delete(
            "/api/v1/account",
            data=json.dumps({"confirm": "DELETE MY ACCOUNT"}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer " + token,
            secure=True,
        )
        assert response.status_code == 200, response.content
        assert redis.exists(*own) == 0
        assert redis.get(foreign) == b"synthetic"
        assert redis.get(unrelated) == b"synthetic"
        assert get_user_model().objects.filter(pk=other.pk).exists()
        assert not get_user_model().objects.filter(pk=user_id).exists()
        assert not D1SessionChallenge.objects.filter(owner_id=user_id).exists()
        assert complete(token, key, challenge).status_code == 403
        print("D1_REAL_REDIS_ERASURE_PASS", version)
    finally:
        if created:
            redis.delete(*created)


def test_erasure_cleanup_failure_preserves_account_and_challenge(identity, key, monkeypatch):
    from media.documents import pending_cache
    from redis.exceptions import TimeoutError as RedisTimeoutError

    token = login(identity)
    challenge = begin(token, key)
    user_id = identity.pk
    redis = Mock()
    redis.scan_iter.side_effect = RedisTimeoutError("synthetic cache unavailable")
    monkeypatch.setattr(pending_cache, "get_redis_connection", Mock(return_value=redis))
    response = Client().delete("/api/v1/account",
        data=json.dumps({"confirm": "DELETE MY ACCOUNT"}),
        content_type="application/json", HTTP_AUTHORIZATION="Bearer " + token,
        secure=True)
    assert response.status_code == 500
    assert get_user_model().objects.filter(pk=user_id).exists()
    stored = D1SessionChallenge.objects.get(owner_id=user_id)
    assert stored.nonce == challenge["nonce"] and not stored.consumed
    redis.delete.assert_not_called()


def test_fallback_signing_key_is_not_d1_authority(identity, key):
    from core.native_auth import verify_native_token
    old = "synthetic-old-signing-domain-" + "a" * 48
    new = "synthetic-new-signing-domain-" + "b" * 48
    with override_settings(SECRET_KEY=old, SECRET_KEY_FALLBACKS=[]):
        token = issue_native_token(identity)
    with override_settings(SECRET_KEY=new, SECRET_KEY_FALLBACKS=[old]):
        # Compatibility for the legacy verifier does not confer D1 authority.
        assert verify_native_token(token).pk == identity.pk
        assert post(BEGIN, {"password": PASSWORD, "publicKey": pub(key)}, token).status_code == 403
        assert not D1SessionChallenge.objects.exists()
        fresh = issue_native_token(identity)
        assert begin(fresh, key)["admissionAuthorized"] is False
