"""Strict native identity candidate; no HTTP or patient-data authorization."""
import pytest
from django.contrib.auth.models import User
from django.core import signing

from core.models import BasePatientProfile
from core.native_auth import (
    NativeTokenError,
    issue_native_token,
    revoke_native_tokens,
    verify_native_token,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def account():
    return User.objects.create_user(
        username="d1-strict-fixture", password="synthetic-only-passphrase"
    )


def test_strict_current_account(account):
    token = issue_native_token(account)
    assert verify_native_token(token, require_session=True).pk == account.pk


@pytest.mark.parametrize("kind", ["malformed", "oversized", "non_ascii", "tampered"])
def test_strict_bad_bearer(account, kind):
    token = issue_native_token(account)
    bad = {
        "malformed": "invalid",
        "oversized": "iamina." + "x" * 4096,
        "non_ascii": "iamina.\u00e9",
        "tampered": token[:-1] + ("A" if token[-1] != "A" else "B"),
    }[kind]
    with pytest.raises(NativeTokenError):
        verify_native_token(bad, require_session=True)


def test_strict_rejects_legacy_without_changing_compatibility(account):
    issue_native_token(account)
    profile = BasePatientProfile.objects.get(patient=account)
    signer = signing.TimestampSigner(salt="iamina.native-auth.v1")
    token = "iamina." + signer.sign_object({"uid": account.pk, "v": profile.auth_token_version})
    assert verify_native_token(token).pk == account.pk
    with pytest.raises(NativeTokenError):
        verify_native_token(token, require_session=True)


def test_strict_rejects_fallback_signing_domain(account, settings):
    issue_native_token(account)
    profile = BasePatientProfile.objects.get(patient=account)
    retired_key = "synthetic-retired-key-for-this-test-only"
    settings.SECRET_KEY_FALLBACKS = [retired_key]
    signer = signing.TimestampSigner(
        key=retired_key, salt="iamina.native-auth.v1", fallback_keys=[]
    )
    token = "iamina." + signer.sign_object({
        "uid": account.pk, "v": profile.auth_token_version, "sid": "a" * 64,
    })
    assert verify_native_token(token).pk == account.pk
    with pytest.raises(NativeTokenError):
        verify_native_token(token, require_session=True)


def test_strict_rejects_expired_session(account, settings, monkeypatch):
    settings.NATIVE_AUTH_TOKEN_MAX_AGE_SECONDS = 60
    with monkeypatch.context() as m:
        m.setattr(signing.time, "time", lambda: 1000000000)
        token = issue_native_token(account)
    with pytest.raises(NativeTokenError):
        verify_native_token(token, require_session=True)


@pytest.mark.parametrize("change", ["revoked", "inactive", "unusable_password", "legacy_link"])
def test_strict_refuses_changed_identity(account, change):
    token = issue_native_token(account)
    if change == "revoked":
        revoke_native_tokens(account)
    elif change == "inactive":
        account.is_active = False
        account.save(update_fields=["is_active"])
    elif change == "unusable_password":
        account.set_unusable_password()
        account.save(update_fields=["password"])
    else:
        profile = BasePatientProfile.objects.get(patient=account)
        profile.firebase_uid = "synthetic-legacy-link"
        profile.save(update_fields=["firebase_uid"])
    with pytest.raises(NativeTokenError):
        verify_native_token(token, require_session=True)
