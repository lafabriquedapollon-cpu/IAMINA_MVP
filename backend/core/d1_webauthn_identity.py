"""Durable registered-key proof under the actual native-account lock.

Not a URL handler, login alternative, PRF verification or vault grant. Positive
freshness/provenance and migration authority remain separate fail-closed gates.
No caller-selected owner, no silent credential replacement or recovery.
"""
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.db import DatabaseError, IntegrityError, connection, transaction

from core.d1_native_review_db import native_connection, native_manager, native_review_enabled
from core.d1_session_proof import (
    SessionProofRefused, _locked, _native_identity, _now, _session_digest,
)
from core.d1_webauthn_verifier import (
    CredentialBinding, WebAuthnRefused, _origin, verify_assertion, verify_enrollment,
)
from core.models import BasePatientProfile, D1WebAuthnCeremony, D1WebAuthnCredential

_ENROLL = "enroll"
_ASSERT = "assert"
_ID = re.compile(r"[0-9a-f]{64}")


def _require(ok):
    if not ok:
        raise WebAuthnRefused("D1_WEBAUTHN_REFUSED")


def _configured(origin):
    _require(getattr(settings, "IAMINA_D1_HTTP_MODE", None) == "admission"
             and origin == getattr(settings, "IAMINA_D1_WEB_ORIGIN", None))
    _origin(origin)


def _require_invalidation():
    from django.contrib.auth import get_user_model

    with native_connection().cursor() as cursor:
        cursor.execute("""
            SELECT count(*) FROM pg_catalog.pg_trigger
             WHERE NOT tgisinternal AND tgenabled IN ('O', 'A')
               AND ((tgrelid = pg_catalog.to_regclass(%s)
                     AND tgname = 'core_d1_wa_user_changed')
                 OR (tgrelid = pg_catalog.to_regclass(%s)
                     AND tgname = 'core_d1_wa_profile_changed')
                 OR (tgrelid = pg_catalog.to_regclass(%s)
                     AND tgname = 'core_d1_wa_credential_guard'))
               AND current_setting('session_replication_role') = 'origin'
        """, [get_user_model()._meta.db_table, BasePatientProfile._meta.db_table,
              D1WebAuthnCredential._meta.db_table])
        _require(cursor.fetchone()[0] == 3)


def _run(token, origin, work):
    try:
        _configured(origin)
        identity = _native_identity(token)

        def locked(user, profile):
            _require_invalidation()
            digest = _session_digest(token, user, profile, origin=origin)
            return work(user, profile, digest)

        return _locked(identity.user_id, locked)
    except (SessionProofRefused, WebAuthnRefused, DatabaseError,
            ValueError, TypeError, OverflowError):
        raise WebAuthnRefused("D1_WEBAUTHN_REFUSED") from None


def _credential(owner):
    rows = native_manager(D1WebAuthnCredential).select_for_update().filter(owner_id=owner)
    if native_review_enabled():
        rows = rows.only("id", "owner_id", "profile_anchor", "origin", "credential_id", "public_key", "user_handle", "sign_count", "held")
    return rows.first()


def _current(credential, profile, origin):
    return (credential is not None and not credential.held
            and credential.profile_anchor == profile.pk and credential.origin == origin)


def _binding(row):
    return CredentialBinding(row.origin, bytes(row.credential_id), bytes(row.public_key),
                             bytes(row.user_handle), row.sign_count)


@dataclass(frozen=True, slots=True)
class CeremonyOptions:
    ceremony_id: str
    create_challenge: bytes | None
    proof_challenge: bytes
    user_handle: bytes
    credential_id: bytes | None


def _begin(token, password, origin, purpose, *, guard=None):
    _require(type(password) is str and 0 < len(password) <= 1024)

    def work(user, profile, digest):
        _require(check_password(password, user.password))
        credential = _credential(user.pk)
        if purpose == _ENROLL:
            _require(credential is None)
            if native_review_enabled():
                from core.d1_provision_authority import _birth
                _birth(user, profile, origin, started=False)
            handle = secrets.token_bytes(32)
            create = secrets.token_bytes(32)
            proof = secrets.token_bytes(32)
            _require(create != proof)
            cid = None
        else:
            _require(purpose in (_ASSERT, "reserve", "redeem", "initial", "open") and _current(credential, profile, origin))
            handle = bytes(credential.user_handle)
            create = None
            proof = secrets.token_bytes(32)
            cid = bytes(credential.credential_id)
        if guard is not None:
            guard(user, profile, digest, credential)
        now = _now()
        old = native_manager(D1WebAuthnCeremony).select_for_update().filter(owner_id=user.pk).first()
        if old is not None:
            _require(old.expires_at <= now)
            old.delete(using=native_connection().alias)
        _configured(origin)
        _require(_session_digest(token, user, profile, origin=origin) == digest)
        row = native_manager(D1WebAuthnCeremony).create(
            owner_id=user.pk, profile_anchor=profile.pk, ceremony_id=secrets.token_hex(32),
            session_digest=digest, origin=origin, purpose=purpose, create_challenge=create,
            proof_challenge=proof, user_handle=handle, expires_at=now + timedelta(seconds=120),
        )
        return CeremonyOptions(row.ceremony_id, create, proof, handle, cid)

    return _run(token, origin, work)


def begin_enrollment(token, password, *, origin):
    return _begin(token, password, origin, _ENROLL)


def begin_assertion(token, password, *, origin):
    return _begin(token, password, origin, _ASSERT)


def _finish(token, ceremony_id, origin, purpose, registration, assertion, *, after_verified=None):
    diagnostic = purpose == _ENROLL and native_review_enabled()
    stage = "D1_WA_ENROLL_FINISH_ARGUMENT"
    def refused():
        if diagnostic:
            try:
                print(stage, flush=True)
            except Exception:
                pass
    try:
        _require(type(ceremony_id) is str and _ID.fullmatch(ceremony_id) is not None)
    except WebAuthnRefused:
        refused()
        raise
    stage = "D1_WA_ENROLL_FINISH_LOCK_OR_SESSION"

    def work(user, profile, digest):
        nonlocal stage
        stage = "D1_WA_ENROLL_FINISH_CEREMONY_BINDING"
        row = native_manager(D1WebAuthnCeremony).select_for_update().filter(owner_id=user.pk).first()
        _require(row is not None and secrets.compare_digest(row.ceremony_id, ceremony_id)
                 and secrets.compare_digest(row.session_digest, digest)
                 and row.profile_anchor == profile.pk and row.origin == origin
                 and row.purpose == purpose)
        # A matching attempt is one-shot, even for a bad signature. Failure
        # before commit rolls back consumption and any credential/counter write.
        stage = "D1_WA_ENROLL_FINISH_CEREMONY_CONSUME"
        row.delete(using=native_connection().alias)
        stage = "D1_WA_ENROLL_FINISH_EXPIRED_BEFORE_VERIFY"
        if _now() >= row.expires_at:
            return False
        stage = "D1_WA_ENROLL_FINISH_CREDENTIAL_LOOKUP"
        credential = _credential(user.pk)
        try:
            if purpose == _ENROLL:
                stage = "D1_WA_ENROLL_FINISH_BIRTH_AUTHORITY"
                if native_review_enabled():
                    from core.d1_provision_authority import _birth
                    _birth(user, profile, origin, started=False)
                stage = "D1_WA_ENROLL_FINISH_EXISTING_OR_CHALLENGE"
                if credential is not None or row.create_challenge is None:
                    return False
                stage = "D1_WA_ENROLL_FINISH_VERIFY"
                binding = verify_enrollment(
                    registration, assertion, create_challenge=bytes(row.create_challenge),
                    proof_challenge=bytes(row.proof_challenge), origin=origin,
                    user_handle=bytes(row.user_handle), diagnostic=diagnostic)
            else:
                if not _current(credential, profile, origin) or row.create_challenge is not None:
                    return False
                if not secrets.compare_digest(bytes(row.user_handle), bytes(credential.user_handle)):
                    return False
                counter = verify_assertion(
                    assertion, challenge=bytes(row.proof_challenge), binding=_binding(credential))
        except WebAuthnRefused:
            return False
        stage = "D1_WA_ENROLL_FINISH_EXPIRED_AFTER_VERIFY"
        if _now() >= row.expires_at:
            return False
        stage = "D1_WA_ENROLL_FINISH_SESSION_RECHECK"
        _configured(origin)
        _require(_session_digest(token, user, profile, origin=origin) == digest)
        if purpose == _ENROLL:
            stage = "D1_WA_ENROLL_FINISH_CREDENTIAL_INSERT"
            try:
                # Duplicate credential/handle must not bind to another owner.
                with transaction.atomic(using=native_connection().alias):
                    native_manager(D1WebAuthnCredential).create(
                        owner_id=user.pk, profile_anchor=profile.pk, origin=origin,
                        credential_id=binding.credential_id, public_key=binding.public_key,
                        user_handle=binding.user_handle, sign_count=binding.sign_count,
                    )
            except IntegrityError:
                stage = "D1_WA_ENROLL_FINISH_CREDENTIAL_INTEGRITY"
                return False
        else:
            credential.sign_count = counter
            credential.save(using=native_connection().alias, update_fields=["sign_count"])
        stage = "D1_WA_ENROLL_FINISH_POSTCONDITION_OR_COMMIT"
        result = True if after_verified is None else after_verified(
            user, profile, digest, credential, row.ceremony_id)
        _require(_now() < row.expires_at)
        _require(_session_digest(token, user, profile, origin=origin) == digest)
        return result

    try:
        result = _run(token, origin, work)
        _require(result is not False and result is not None)
        return result
    except WebAuthnRefused:
        refused()
        raise


def finish_enrollment(token, ceremony_id, registration, assertion, *, origin):
    """Enroll one registered key, without granting vault access."""
    return _finish(token, ceremony_id, origin, _ENROLL, registration, assertion)


def finish_assertion(token, ceremony_id, assertion, *, origin):
    """Verify one registered-key operation, without granting vault access."""
    return _finish(token, ceremony_id, origin, _ASSERT, None, assertion)
