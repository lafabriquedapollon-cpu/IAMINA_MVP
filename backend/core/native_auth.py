"""Sovereign IAMINA bearer-token issuance, verification and revocation."""

from __future__ import annotations

from dataclasses import dataclass
import re
import secrets

from django.conf import settings
from django.core import signing
from django.db import transaction

from core.models import BasePatientProfile

_TOKEN_PREFIX = "iamina."
_TOKEN_SALT = "iamina.native-auth.v1"
_DEFAULT_MAX_AGE_SECONDS = 60 * 60 * 24 * 30


class NativeTokenError(Exception):
    """Stable native-token failure without leaking signing details."""


@dataclass(frozen=True)
class NativeTokenIdentity:
    user_id: int
    version: int
    session_id: str | None = None


def issue_native_token(user) -> str:
    """Issue a timestamped bearer bound to the profile revocation version."""
    profile, _ = BasePatientProfile.objects.get_or_create(patient=user)
    signer = signing.TimestampSigner(salt=_TOKEN_SALT)
    signed = signer.sign_object(
        {"uid": user.pk, "v": profile.auth_token_version, "sid": secrets.token_hex(32)},
        compress=True,
    )
    return _TOKEN_PREFIX + signed


def decode_native_identity(token: str, *, require_session: bool = False) -> NativeTokenIdentity:
    """Validate signature/age and claims only; not a database authorization."""
    if not isinstance(token, str) or not token.startswith(_TOKEN_PREFIX):
        raise NativeTokenError("invalid_native_token")

    # D1 must not inherit a previous signing domain through key fallbacks.
    # Ordinary legacy authentication retains its existing compatibility policy.
    signer = signing.TimestampSigner(salt=_TOKEN_SALT,
                                     fallback_keys=[] if require_session else None)
    max_age = getattr(
        settings,
        "NATIVE_AUTH_TOKEN_MAX_AGE_SECONDS",
        _DEFAULT_MAX_AGE_SECONDS,
    )
    try:
        payload = signer.unsign_object(token[len(_TOKEN_PREFIX):], max_age=max_age)
    except (signing.BadSignature, signing.SignatureExpired, TypeError, ValueError) as exc:
        raise NativeTokenError("invalid_native_token") from exc

    if not isinstance(payload, dict):
        raise NativeTokenError("invalid_native_token")
    user_id = payload.get("uid")
    version = payload.get("v")
    if type(user_id) is not int or user_id <= 0 or type(version) is not int or version < 0:
        raise NativeTokenError("invalid_native_token")
    sid = payload.get("sid")
    if "sid" in payload and (type(sid) is not str or re.fullmatch(r"[0-9a-f]{64}", sid) is None):
        raise NativeTokenError("invalid_native_token")
    if require_session and sid is None:
        raise NativeTokenError("invalid_native_token")
    return NativeTokenIdentity(user_id, version, sid)


def verify_native_token(token: str, *, require_session: bool = False):
    """Resolve a current identity, not permission to access patient data.

    Existing callers retain their legacy compatibility. An explicit strict
    caller requires a current native session and a native password account.
    This is a point-in-time check: protected operations still need their own
    authorization and transaction-bound identity/revocation checks.
    """
    if require_session and (
        type(token) is not str or not 0 < len(token) <= 4096 or not token.isascii()
    ):
        raise NativeTokenError("invalid_native_token")
    identity = decode_native_identity(token, require_session=require_session)
    try:
        profile = BasePatientProfile.objects.select_related("patient").get(
            patient_id=identity.user_id,
            auth_token_version=identity.version,
            patient__is_active=True,
        )
    except BasePatientProfile.DoesNotExist as exc:
        raise NativeTokenError("revoked_or_unknown_native_token") from exc
    if require_session and (profile.firebase_uid or not profile.patient.has_usable_password()):
        raise NativeTokenError("revoked_or_unknown_native_token")
    return profile.patient


@transaction.atomic
def revoke_native_tokens(user) -> int:
    """Revoke every outstanding bearer for one user and return the new version."""
    profile, _ = BasePatientProfile.objects.select_for_update().get_or_create(patient=user)
    profile.auth_token_version += 1
    profile.save(update_fields=["auth_token_version"])
    return profile.auth_token_version
