"""Operation-scoped possession proof; no positive admission.

The probe consumes a challenge without granting authority. The only bound
operation is the restrictive transition of the existing negative inventory to
held. This is not a vault lease, a WebAuthn attestation, or a patient grant.
The separately gated HTTP adapter binds the exact native bearer and origin.
No hosted activation until reauthentication UX, cleanup, legacy confinement
and release review are complete.
"""
import hashlib
import json
import re
import secrets
from datetime import timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.db import DatabaseError, connection, transaction

from core.d1_native_review_db import native_connection, native_manager, native_review_enabled, verify_native_transaction
from core.d1_vault_inventory import InventoryRefused, _record_negative_locked
from core.models import BasePatientProfile, D1SessionChallenge
from core.native_auth import NativeTokenError, decode_native_identity

_PURPOSE = "IAMINA-D1-OPERATION-PROOF-V2"
_NATIVE_PURPOSE = "IAMINA-D1-NATIVE-SESSION-PROOF-V3"
_PROBE = "probe"
_HOLD = "vault_hold"
_NONCE = re.compile(r"[0-9a-f]{64}")


class SessionProofRefused(Exception):
    pass


def _require(condition):
    if not condition:
        raise SessionProofRefused("D1_SESSION_PROOF_REFUSED")


def _public_key(raw):
    _require(type(raw) is bytes and 0 < len(raw) <= 256)
    try:
        key = serialization.load_der_public_key(raw)
        _require(isinstance(key, ec.EllipticCurvePublicKey)
                 and isinstance(key.curve, ec.SECP256R1)
                 and key.public_bytes(serialization.Encoding.DER,
                     serialization.PublicFormat.SubjectPublicKeyInfo) == raw)
        return key
    except (ValueError, TypeError):
        raise SessionProofRefused("D1_SESSION_PROOF_REFUSED") from None


def _require_identity_invalidation(cursor, users):
    # Refuse an unmigrated or disabled trigger configuration. This is not
    # protection against a privileged DB administrator changing the schema.
    cursor.execute("""
        SELECT count(*) FROM pg_catalog.pg_trigger
         WHERE NOT tgisinternal AND tgenabled IN ('O', 'A')
           AND ((tgrelid = pg_catalog.to_regclass(%s)
                 AND tgname = 'core_d1_session_user_changed')
             OR (tgrelid = pg_catalog.to_regclass(%s)
                 AND tgname = 'core_d1_session_profile_changed'))
           AND current_setting('session_replication_role') = 'origin'
    """, [users._meta.db_table, BasePatientProfile._meta.db_table])
    _require(cursor.fetchone()[0] == 2)


def _locked(owner_id, work):
    _require(type(owner_id) is int and 0 < owner_id <= 2**53 - 1)
    db = native_connection()
    _require(db.vendor == "postgresql" and db.get_autocommit()
             and not db.in_atomic_block)
    users = get_user_model()
    try:
        with transaction.atomic(using=db.alias, durable=True):
            with db.cursor() as cursor:
                cursor.execute("SET LOCAL synchronous_commit = on")
                cursor.execute("SET LOCAL lock_timeout = '2s'")
                cursor.execute("SET LOCAL statement_timeout = '4s'")
                _require_identity_invalidation(cursor, users)
            verify_native_transaction(db)
            # Account changes lock User first; revocation serializes on profile.
            uq = native_manager(users).select_for_update()
            pq = native_manager(BasePatientProfile).select_for_update()
            if native_review_enabled():
                uq = uq.only("id", "password", "is_active", "is_staff", "is_superuser")
                pq = pq.only("id", "patient_id", "firebase_uid", "auth_token_version")
            user = uq.get(pk=owner_id)
            profile = pq.get(patient_id=owner_id)
            if native_review_enabled():
                _require(not user.is_staff and not user.is_superuser)
            _require(user.is_active and user.has_usable_password()
                     and not profile.firebase_uid)
            result = work(user, profile)
        return result
    except (DatabaseError, users.DoesNotExist, BasePatientProfile.DoesNotExist,
            D1SessionChallenge.DoesNotExist):
        raise SessionProofRefused("D1_SESSION_PROOF_REFUSED") from None


def _now():
    with native_connection().cursor() as cursor:
        cursor.execute("SELECT clock_timestamp()")
        return cursor.fetchone()[0]


def _message(row):
    # Exact canonical bytes, reconstructed by server on consumption.
    fields = [_NATIVE_PURPOSE if row.session_digest else _PURPOSE,
              row.scope, row.owner_id, row.auth_version, row.nonce,
              hashlib.sha256(bytes(row.public_key)).hexdigest()]
    if row.session_digest:
        fields.append(row.session_digest)
    return json.dumps(fields, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _native_identity(token):
    # Only explicitly session-bearing native tokens are eligible. Never infer
    # authority from legacy tokens, cookies, Firebase, or a client owner ID.
    _require(type(token) is str and 0 < len(token) <= 4096 and token.isascii())
    try:
        return decode_native_identity(token, require_session=True)
    except NativeTokenError:
        raise SessionProofRefused("D1_SESSION_PROOF_REFUSED") from None


def _session_digest(token, user, profile, *, origin=None):
    if token is None:
        _require(origin is None)
        return ""
    identity = _native_identity(token)
    _require(identity.user_id == user.pk and identity.version == profile.auth_token_version)
    if origin is not None:
        _require(type(origin) is str and origin.isascii() and 0 < len(origin) <= 255)
        material = json.dumps(["IAMINA-D1-HTTP-SESSION-V1", origin, token],
                              separators=(",", ":"), ensure_ascii=True).encode("ascii")
        return hashlib.sha256(material).hexdigest()
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _begin(owner_id, password, public_key, scope, *, native_token=None, origin=None):
    """Recheck native password and persist the exact permitted scope."""
    _require(not native_review_enabled())  # historical proof is not a Review lifecycle route
    _require(scope in (_PROBE, _HOLD))
    _require(type(password) is str and 0 < len(password) <= 1024)
    _public_key(public_key)

    def work(user, profile):
        # No automatic password-hash upgrade or password retention here.
        digest = _session_digest(native_token, user, profile, origin=origin)
        _require(check_password(password, user.password))
        row, _ = D1SessionChallenge.objects.update_or_create(
            owner_id=user.pk,
            defaults={"nonce": secrets.token_hex(32), "public_key": public_key,
                      "auth_version": profile.auth_token_version,
                      "expires_at": _now() + timedelta(seconds=60),
                      "consumed": False, "scope": scope, "session_digest": digest},
        )
        _require(_session_digest(native_token, user, profile, origin=origin) == digest)
        return {"nonce": row.nonce, "message": _message(row)}
    return _locked(owner_id, work)


def begin_session_proof(owner_id, password, public_key):
    """Issue a non-authorizing probe only."""
    return _begin(owner_id, password, public_key, _PROBE)


def begin_vault_hold(owner_id, password, public_key):
    """Issue a proof solely for the irreversible negative inventory hold."""
    return _begin(owner_id, password, public_key, _HOLD)


def _consume(owner_id, nonce, signature, scope, *, native_token=None, origin=None):
    """Consume the exact scope and its fixed effect in one durable transaction."""
    _require(not native_review_enabled())  # no Review probe/hold route
    _require(scope in (_PROBE, _HOLD))
    _require(type(nonce) is str and _NONCE.fullmatch(nonce) is not None)
    _require(type(signature) is bytes and len(signature) == 64)

    def work(user, profile):
        digest = _session_digest(native_token, user, profile, origin=origin)
        row = D1SessionChallenge.objects.select_for_update().get(owner_id=user.pk)
        _require(secrets.compare_digest(row.session_digest, digest))
        _require(row.scope == scope and not row.consumed
                 and secrets.compare_digest(row.nonce, nonce)
                 and row.auth_version == profile.auth_token_version
                 and _now() < row.expires_at)
        key = _public_key(bytes(row.public_key))
        try:
            key.verify(encode_dss_signature(int.from_bytes(signature[:32], "big"),
                       int.from_bytes(signature[32:], "big")), _message(row),
                       ec.ECDSA(hashes.SHA256()))
        except (InvalidSignature, ValueError):
            raise SessionProofRefused("D1_SESSION_PROOF_REFUSED") from None
        _require(_now() < row.expires_at)
        result = True
        if scope == _HOLD:
            # No arbitrary callback or caller-selected state. Identity, profile
            # and challenge are locked; this shares the same owner lock as
            # the existing internal observation writer.
            try:
                result = _record_negative_locked(user.pk, "held")
            except InventoryRefused:
                raise SessionProofRefused("D1_SESSION_PROOF_REFUSED") from None
            _require(result == "held")
        _require(_now() < row.expires_at)
        row.consumed = True
        row.save(update_fields=["consumed"])
        _require(_now() < row.expires_at)
        _require(_session_digest(native_token, user, profile, origin=origin) == digest)
        return result
    return _locked(owner_id, work)


def verify_session_proof(owner_id, nonce, signature):
    """Consume only a non-authorizing probe; never return a credential."""
    return _consume(owner_id, nonce, signature, _PROBE)


def execute_vault_hold(owner_id, nonce, signature):
    """Commit a restrictive hold; never mint positive admission or a lease."""
    return _consume(owner_id, nonce, signature, _HOLD)



def begin_native_session_proof(token, password, public_key):
    """Bind an internal non-authorizing proof to the exact native login."""
    return _begin(_native_identity(token).user_id, password, public_key, _PROBE,
                  native_token=token)


def verify_native_session_proof(token, nonce, signature):
    """Consume only the proof bound to this live native bearer."""
    return _consume(_native_identity(token).user_id, nonce, signature, _PROBE,
                    native_token=token)


def begin_native_vault_hold(token, password, public_key):
    """Bind a restrictive hold to this native login, never grant admission."""
    return _begin(_native_identity(token).user_id, password, public_key, _HOLD,
                  native_token=token)


def execute_native_vault_hold(token, nonce, signature):
    """Commit the bound negative hold with current identity and proof."""
    return _consume(_native_identity(token).user_id, nonce, signature, _HOLD,
                    native_token=token)



def begin_http_native_session_probe(token, password, public_key, *, origin):
    """Origin-bound transport proof; never issue an admission or vault grant."""
    _require(type(origin) is str and bool(origin))
    return _begin(_native_identity(token).user_id, password, public_key, _PROBE,
                  native_token=token, origin=origin)


def verify_http_native_session_probe(token, nonce, signature, *, origin):
    """Only consume the exact HTTP-origin probe within its live native session."""
    _require(type(origin) is str and bool(origin))
    return _consume(_native_identity(token).user_id, nonce, signature, _PROBE,
                    native_token=token, origin=origin)
