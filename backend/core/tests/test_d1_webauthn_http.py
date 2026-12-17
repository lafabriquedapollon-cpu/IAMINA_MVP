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
