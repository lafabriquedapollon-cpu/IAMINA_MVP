"""Synthetic HTTP regression: ordinary authenticated test access, not vault attestation."""
import json

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.utils import timezone

from core.models import BasePatientProfile, D3FeatureIntent, D1VaultInventory
from core.native_auth import issue_native_token, verify_native_token, NativeTokenError

pytestmark = pytest.mark.django_db


def test_test_access_requires_real_auth_not_client_version(settings):
    settings.D3_FEATURE_INTENTS_API_ENABLED = True
    user = User.objects.create_user(username="d1-test-access")
    token = issue_native_token(user)
    bearer = {"HTTP_AUTHORIZATION": "Bearer " + token}
    spoofed = {"HTTP_X_CLIENT_VERSION": "999.0.0", "HTTP_X_IAMINA_VAULT_VERSION": "2"}
    client = Client()
    path = "/api/v1/account/ai-feature-intents"
    assert client.get(path).status_code in (401, 403)
    assert client.get(path, **spoofed).status_code in (401, 403)
    assert client.get(path, HTTP_AUTHORIZATION="Bearer invalid", **spoofed).status_code in (401, 403)
    client.force_login(user)
    assert client.get(path, **spoofed).status_code in (401, 403)
    client.logout()
    for headers in (bearer, {**bearer, **spoofed}):
        response = client.get(path, **headers)
        assert response.status_code == 200
        assert len(response.json()["features"]) == 3
        assert all(not x["activation_available"] and not x["external_ai_authorized"]
                   for x in response.json()["features"])
    assert D3FeatureIntent.objects.count() == 0
    assert client.post("/api/v1/auth/logout", **bearer).status_code == 200
    assert client.get(path, **bearer, **spoofed).status_code in (401, 403)


def test_health_logout_and_consent_withdrawal_remain_available():
    user = User.objects.create_user(username="cutover-privacy")
    token = issue_native_token(user)
    headers = {"HTTP_AUTHORIZATION": "Bearer " + token}
    BasePatientProfile.objects.filter(patient=user).update(ai_consent_given_at=timezone.now())
    client = Client()
    assert client.get("/api/v1/health").status_code == 200
    assert client.delete("/api/v1/account/consent").status_code in (401, 403)
    response = client.delete("/api/v1/account/consent", **headers)
    assert response.status_code == 200, response.content
    assert BasePatientProfile.objects.get(patient=user).ai_consent_given_at is None
    assert client.post("/api/v1/auth/logout", **headers).status_code == 200
    with pytest.raises(NativeTokenError):
        verify_native_token(token)


@pytest.mark.parametrize("origin", [None, "https://old-client.example.invalid",
                                    "https://new-client.example.invalid"])
def test_cutover_denies_valid_legacy_bearer_and_offline_replay(settings, origin):
    """The very same signed, unrevoked bearer works before quarantine."""
    from uuid import uuid4

    from diabetes.models.entry import LogEntry

    settings.D3_FEATURE_INTENTS_API_ENABLED = True
    settings.IAMINA_D1_HTTP_MODE = "legacy"
    owner = User.objects.create_user(username="cutover-old-client")
    other = User.objects.create_user(username="cutover-other-client")
    token = issue_native_token(owner)
    issue_native_token(other)
    assert verify_native_token(token).pk == owner.pk
    old = {"HTTP_AUTHORIZATION": "Bearer " + token}
    read_path = "/api/v1/account/ai-feature-intents"
    assert Client().get(read_path, **old).status_code == 200
    D1VaultInventory.objects.create(owner=owner, state="held")
    # Held alone is not an HTTP authorization fence in legacy mode.
    assert Client().get(read_path, **old).status_code == 200
    entry_id = uuid4()
    LogEntry.objects.create(patient=owner, blood_sugar=123,
                            source="demo", client_uuid=entry_id)
    LogEntry.objects.create(patient=other, blood_sugar=145, source="demo")
    snapshot = list(LogEntry.objects.order_by("pk").values())
    profiles = list(BasePatientProfile.objects.order_by("pk").values())
    inventory = list(D1VaultInventory.objects.order_by("pk").values())
    headers = {**old, "HTTP_X_CLIENT_VERSION": "999.0.0",
               "HTTP_X_IAMINA_VAULT_VERSION": "2",
               "HTTP_X_IAMINA_D1_HTTP_MODE": "legacy",
               "HTTP_X_HTTP_METHOD_OVERRIDE": "GET"}
    if origin is not None:
        headers["HTTP_ORIGIN"] = origin

    with override_settings(IAMINA_D1_HTTP_MODE="quarantine"):
        client = Client()
        for method, path, payload in (
            ("GET", read_path, {}),
            ("GET", "/api/v1/logs", {}),
            ("POST", "/api/v1/logs", {"client_uuid": str(entry_id), "blood_sugar": 200}),
            ("POST", "/api/v1/logs/batch",
             {"entries": [{"client_uuid": str(entry_id), "blood_sugar": 200}]}),
            ("PATCH", "/api/v1/profile", {"preferred_language": "ar"}),
            ("POST", "/api/v1/auth/login", {}),
        ):
            response = client.generic(
                method, path, data=json.dumps(payload),
                content_type="application/json", **headers)
            assert response.status_code == 503, (method, path, response.status_code)
            assert response.json() == {
                "error": {"code": "D1_HTTP_QUARANTINE", "retryable": False}
            }
            assert response["Cache-Control"] == "no-store"
        assert list(LogEntry.objects.order_by("pk").values()) == snapshot
        assert list(BasePatientProfile.objects.order_by("pk").values()) == profiles
        assert list(D1VaultInventory.objects.order_by("pk").values()) == inventory
        assert not D3FeatureIntent.objects.exists()
        assert verify_native_token(token).pk == owner.pk
        # Deliberately use the ordinary route without override headers.
        assert client.get("/api/v1/health").status_code == 200
        assert client.post("/api/v1/auth/logout", **old).status_code == 200
        with pytest.raises(NativeTokenError):
            verify_native_token(token)

    # An old instance with the same signing key still needs an actual fence.
    # This local regression only proves the current instance and token revocation.
    assert Client().get(read_path, **old).status_code in (401, 403)


def test_distinct_signing_domain_refuses_old_bearer_even_with_matching_identity(settings):
    settings.IAMINA_D1_HTTP_MODE = "legacy"
    settings.D3_FEATURE_INTENTS_API_ENABLED = True
    owner = User.objects.create_user(username="cutover-key-domain")
    path = "/api/v1/account/ai-feature-intents"
    with override_settings(SECRET_KEY="synthetic-old-domain-" + "a"*48,
                           SECRET_KEY_FALLBACKS=[]):
        old = issue_native_token(owner)
        assert verify_native_token(old).pk == owner.pk
        assert Client().get(path, HTTP_AUTHORIZATION="Bearer " + old).status_code == 200

    with override_settings(SECRET_KEY="synthetic-new-domain-" + "b"*48,
                           SECRET_KEY_FALLBACKS=[]):
        with pytest.raises(NativeTokenError):
            verify_native_token(old)
        client = Client()
        assert client.get(path, HTTP_AUTHORIZATION="Bearer " + old,
                          HTTP_X_IAMINA_VAULT_VERSION="2").status_code in (401, 403)
        fresh = issue_native_token(owner)
        assert verify_native_token(fresh).pk == owner.pk
        assert client.get(path, HTTP_AUTHORIZATION="Bearer " + fresh).status_code == 200
        assert not D1VaultInventory.objects.exists()
        assert not D3FeatureIntent.objects.exists()
