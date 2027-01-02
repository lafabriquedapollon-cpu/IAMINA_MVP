"""Native product vault lifecycle, intentionally no HTTP route or release flag change.

The same native account lock, password check, registered credential, WebAuthn
verifier and one-shot ceremony are reused. A genuine account birth can consume
initialization once. Neither the operation ID nor the internal receipt grants
access to data; the real release host must bind the same PRF assertion and
its already authorized vault. No key, PRF byte or client storage attestation
is transmitted here.
"""
import hashlib
import secrets
from dataclasses import dataclass

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings
from django.db import connection

# Exact existing native birth guard and credential digest; do not construct
# QualificationAuthority or use its tickets, signatures or qualification scope.
from core.d1_provision_authority import _birth, _digest
from core.d1_native_review_db import native_connection, native_manager, native_review_enabled
from core.d1_session_proof import _now
from core.d1_webauthn_identity import _begin, _configured, _finish, _require
from core.d1_webauthn_verifier import _cose, _one_cbor
from core.models import D1ProductInitialConsumption, D1ProvisionOperation


_INITIAL = "initial"
_OPEN = "open"


@dataclass(frozen=True, slots=True)
class ProductLifecycleReceipt:
    # Private typed response for the trusted release composition only.
    owner: int
    profile_anchor: int
    origin: str
    session_digest: str
    credential_digest: str
    binding_digest: str
    ceremony_id: str
    operation_id: str
    initial_consumed_now: bool


def _binding_digest(credential):
    # The browser binds the registered key using DER SPKI, while the stored
    # native digest retains exact COSE bytes. Match the existing evidence
    # format without reusing qualification tickets or signing keys.
    cose = _one_cbor(bytes(credential.public_key))
    _cose(cose)
    key = ec.EllipticCurvePublicNumbers(
        int.from_bytes(cose[-2], "big"), int.from_bytes(cose[-3], "big"),
        ec.SECP256R1(),
    ).public_key()
    spki = key.public_bytes(serialization.Encoding.DER,
                            serialization.PublicFormat.SubjectPublicKeyInfo)
    raw = bytes(credential.credential_id)
    return hashlib.sha256(len(raw).to_bytes(4, "big") + raw + spki).hexdigest()


def _product_enabled(origin):
    _configured(origin)
    _require(getattr(settings, "IAMINA_D1_PRODUCT_INITIAL_ENABLED", False) is True
             and native_connection().vendor == "postgresql")
    with native_connection().cursor() as cursor:
        cursor.execute("""
            SELECT count(*) FROM pg_catalog.pg_trigger
             WHERE NOT tgisinternal AND tgenabled IN ('O', 'A')
               AND tgrelid=pg_catalog.to_regclass(%s)
               AND tgname='core_d1_product_initial_guard'
               AND current_setting('session_replication_role')='origin'
        """, [D1ProductInitialConsumption._meta.db_table])
        _require(cursor.fetchone()[0] == 1)


def _initial_context(user, profile, origin):
    _product_enabled(origin)
    _require(0 < profile.pk <= 2**53 - 1)
    birth = _birth(user, profile, origin, started=False)
    _require(not native_manager(D1ProvisionOperation).filter(owner_id=user.pk).exists()
             and not native_manager(D1ProductInitialConsumption).filter(owner_id=user.pk).exists())
    return birth


def _opened_context(user, profile, origin, credential):
    _product_enabled(origin)
    _require(0 < profile.pk <= 2**53 - 1)
    birth = _birth(user, profile, origin, started=True)
    rows = native_manager(D1ProductInitialConsumption).select_for_update().filter(owner_id=user.pk)
    if native_review_enabled():
        rows = rows.only("id", "owner_id", "profile_anchor", "origin", "birth_nonce", "credential_digest", "operation_id")
    row = rows.first()
    _require(row is not None and row.profile_anchor == profile.pk
             and row.origin == origin and row.birth_nonce == birth.birth_nonce
             and secrets.compare_digest(row.credential_digest, _digest(credential))
             and not native_manager(D1ProvisionOperation).filter(owner_id=user.pk).exists())
    return row


def begin_product_initial(token, password, *, origin):
    """Begin distinct one-time initialization ceremony for the current native account."""
    _product_enabled(origin)

    def guard(user, profile, _digest_, _credential):
        _initial_context(user, profile, origin)

    return _begin(token, password, origin, _INITIAL, guard=guard)


def finish_product_initial(token, ceremony_id, assertion, *, origin):
    """Consume the initial lifecycle within the same verified assertion transaction."""
    _product_enabled(origin)

    def consumed(user, profile, digest, credential, proof_id):
        birth = _initial_context(user, profile, origin)
        cd = _digest(credential)
        row = native_manager(D1ProductInitialConsumption).create(
            owner_id=user.pk, profile_anchor=profile.pk, origin=origin,
            birth_nonce=birth.birth_nonce, session_digest=digest,
            credential_digest=cd, ceremony_id=proof_id,
            operation_id=secrets.token_hex(32), consumed_at=_now(),
        )
        # The database trigger consumes the shared birth flag atomically.
        birth.refresh_from_db(using=native_connection().alias, fields=["provision_started"])
        _require(birth.provision_started)
        return ProductLifecycleReceipt(
            user.pk, profile.pk, origin, digest, cd, _binding_digest(credential),
            proof_id, row.operation_id, True,
        )

    return _finish(token, ceremony_id, origin, _INITIAL, None, assertion,
                   after_verified=consumed)


def begin_product_open(token, password, *, origin):
    """A subsequent assertion checks the existing lifecycle; no new creation."""
    _product_enabled(origin)

    def guard(user, profile, _digest_, credential):
        _opened_context(user, profile, origin, credential)

    return _begin(token, password, origin, _OPEN, guard=guard)


def finish_product_open(token, ceremony_id, assertion, *, origin):
    """Verify the current native assertion and recover only the existing correlation."""
    _product_enabled(origin)

    def existing(user, profile, digest, credential, proof_id):
        row = _opened_context(user, profile, origin, credential)
        return ProductLifecycleReceipt(
            user.pk, profile.pk, origin, digest, row.credential_digest,
            _binding_digest(credential), proof_id, row.operation_id, False,
        )

    return _finish(token, ceremony_id, origin, _OPEN, None, assertion,
                   after_verified=existing)
