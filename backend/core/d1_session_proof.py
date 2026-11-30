"""Internal proof experiment; no route, bearer, WebAuthn or vault authority.

The caller must not expose these functions until origin binding, request
limits, reauthentication UX, rate limiting, cleanup and release review
are implemented. Only native credentials and an ephemeral session public
key are accepted. A successful verification authorizes NOTHING.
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

from core.models import BasePatientProfile, D1SessionChallenge

_PURPOSE = "IAMINA-D1-SESSION-PROOF-EXPERIMENT-V1"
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
    _require(connection.vendor == "postgresql" and connection.get_autocommit()
             and not connection.in_atomic_block)
    users = get_user_model()
    try:
        with transaction.atomic(durable=True):
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL synchronous_commit = on")
                cursor.execute("SET LOCAL lock_timeout = '2s'")
                cursor.execute("SET LOCAL statement_timeout = '4s'")
                _require_identity_invalidation(cursor, users)
            # Account changes lock User first; revocation serializes on profile.
            user = users.objects.select_for_update().get(pk=owner_id)
            profile = BasePatientProfile.objects.select_for_update().get(patient_id=owner_id)
            _require(user.is_active and user.has_usable_password()
                     and not profile.firebase_uid)
            result = work(user, profile)
        return result
    except (DatabaseError, users.DoesNotExist, BasePatientProfile.DoesNotExist,
            D1SessionChallenge.DoesNotExist):
        raise SessionProofRefused("D1_SESSION_PROOF_REFUSED") from None


def _now():
    with connection.cursor() as cursor:
        cursor.execute("SELECT clock_timestamp()")
        return cursor.fetchone()[0]


def _message(row):
    # Exact canonical bytes, reconstructed by server on consumption.
    return json.dumps([_PURPOSE, row.owner_id, row.auth_version, row.nonce,
                       hashlib.sha256(bytes(row.public_key)).hexdigest()],
                      separators=(",", ":"), ensure_ascii=True).encode("ascii")


def begin_session_proof(owner_id, password, public_key):
    """Recheck current native password; replace any previous challenge."""
    _require(type(password) is str and 0 < len(password) <= 1024)
    _public_key(public_key)

    def work(user, profile):
        # No automatic password-hash upgrade or password retention here.
        _require(check_password(password, user.password))
        row, _ = D1SessionChallenge.objects.update_or_create(
            owner_id=user.pk,
            defaults={"nonce": secrets.token_hex(32), "public_key": public_key,
                      "auth_version": profile.auth_token_version,
                      "expires_at": _now() + timedelta(seconds=60),
                      "consumed": False},
        )
        return {"nonce": row.nonce, "message": _message(row)}
    return _locked(owner_id, work)


def verify_session_proof(owner_id, nonce, signature):
    """Consume a proof once, after durable commit; never return a credential."""
    _require(type(nonce) is str and _NONCE.fullmatch(nonce) is not None)
    _require(type(signature) is bytes and len(signature) == 64)

    def work(user, profile):
        row = D1SessionChallenge.objects.select_for_update().get(owner_id=user.pk)
        _require(not row.consumed and secrets.compare_digest(row.nonce, nonce)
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
        row.consumed = True
        row.save(update_fields=["consumed"])
        return True
    return _locked(owner_id, work)
