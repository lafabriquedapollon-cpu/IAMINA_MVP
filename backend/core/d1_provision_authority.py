"""Native WebAuthn-backed one-shot provisioning authority, qualification only.

The signed ticket uses a separate domain from the physical lab and must never
be accepted by its client verifier. Real release authority remains absent until
legacy confinement and a trusted product composition are independently proved.
"""
import hashlib
import json
import secrets
from datetime import timedelta

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection

from core.d1_native_review_db import native_connection, native_manager, native_review_enabled
from core.d1_session_proof import _now
from core.d1_webauthn_identity import _begin, _finish, _require
from core.d1_webauthn_verifier import WebAuthnRefused, _cose, _one_cbor
from core.models import (
    BasePatientProfile, D1AccountBirth, D1ProvisionOperation,
    D1VaultInventory, D1WebAuthnCredential,
)

_DOMAIN = "IAMINA-D1-NATIVE-PROVISION-QUALIFICATION-V2"
_ORIGIN = "https://iamina-web.example.invalid"


def _qualification(origin):
    _require(getattr(settings, "IAMINA_D1_PROVISION_QUALIFICATION", False) is True
             and origin == _ORIGIN
             and connection.vendor == "postgresql"
             and connection.settings_dict["HOST"] == "127.0.0.1"
             and connection.settings_dict["NAME"] == "test_iamina_phase1_ci"
             and connection.pg_version // 10000 == 16)


def _digest(credential):
    raw = bytes(credential.credential_id)
    return hashlib.sha256(len(raw).to_bytes(4, "big") + raw
                          + bytes(credential.public_key)).hexdigest()


def _birth(user, profile, origin, *, started):
    with native_connection().cursor() as cursor:
        cursor.execute("""
            SELECT count(*) FROM pg_catalog.pg_trigger
             WHERE NOT tgisinternal AND tgenabled IN ('O', 'A')
               AND ((tgrelid=pg_catalog.to_regclass(%s)
                     AND tgname IN ('core_d1_birth_user_insert','core_d1_birth_user_update'))
                 OR (tgrelid=pg_catalog.to_regclass(%s) AND tgname='core_d1_birth_profile_change')
                 OR (tgrelid=pg_catalog.to_regclass(%s) AND tgname='core_d1_birth_inventory_change')
                 OR (tgrelid=pg_catalog.to_regclass(%s)
                     AND tgname IN ('core_d1_birth_receipt_guard','core_d1_provision_birth_guard'))
                 OR (tgrelid=pg_catalog.to_regclass(%s) AND tgname='core_d1_provision_operation_guard'))
               AND current_setting('session_replication_role')='origin'
        """, [get_user_model()._meta.db_table, BasePatientProfile._meta.db_table,
              D1VaultInventory._meta.db_table, D1AccountBirth._meta.db_table,
              D1ProvisionOperation._meta.db_table])
        _require(cursor.fetchone()[0] == 7)
    rows = native_manager(D1AccountBirth).select_for_update().filter(owner_id=user.pk)
    if native_review_enabled():
        rows = rows.only("id", "owner_id", "profile_anchor", "origin", "birth_nonce", "held", "provision_started")
    receipt = rows.first()
    _require(receipt is not None and not receipt.held
             and receipt.profile_anchor == profile.pk and receipt.origin == origin
             and receipt.provision_started is started
             and not native_manager(D1VaultInventory).filter(owner_id=user.pk).exists())
    return receipt


def _canonical(fields):
    return json.dumps(fields, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


class QualificationAuthority:
    """Internal composition, no route, no product grant, no live key loading."""

    def __init__(self, *, signing_key, origin):
        _qualification(origin)
        _require(isinstance(signing_key, ec.EllipticCurvePrivateKey)
                 and isinstance(signing_key.curve, ec.SECP256R1))
        self._key = signing_key
        self._origin = origin

    def _check(self):
        _qualification(self._origin)

    def _reserve_guard(self, user, profile, digest, credential):
        self._check()
        birth = _birth(user, profile, self._origin, started=False)
        _require(not D1ProvisionOperation.objects.filter(owner_id=user.pk).exists())
        return birth

    def begin_reserve(self, token, password):
        self._check()
        return _begin(token, password, self._origin, "reserve", guard=self._reserve_guard)

    def reserve(self, token, ceremony_id, assertion):
        self._check()

        def issue(user, profile, digest, credential, proof_id):
            birth = self._reserve_guard(user, profile, digest, credential)
            now = _now()
            expiry = now + timedelta(seconds=60)
            operation_id = secrets.token_hex(32)
            credential_digest = _digest(credential)
            ticket = _canonical([_DOMAIN, user.pk, profile.pk, self._origin, digest,
                                 credential_digest, birth.birth_nonce, proof_id, operation_id,
                                 int(now.timestamp()*1000), int(expiry.timestamp()*1000)])
            der = self._key.sign(ticket.encode("ascii"), ec.ECDSA(hashes.SHA256()))
            r, s = decode_dss_signature(der)
            signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
            D1ProvisionOperation.objects.create(
                owner_id=user.pk, operation_id=operation_id, session_digest=digest,
                credential_digest=credential_digest, birth_nonce=birth.birth_nonce,
                profile_anchor=profile.pk, origin=self._origin, ticket=ticket,
                signature=signature, expires_at=expiry,
            )
            return {"operationId": operation_id, "ticket": ticket, "signature": signature}

        return _finish(token, ceremony_id, self._origin, "reserve", None, assertion,
                       after_verified=issue)

    def _pending(self, user, profile, digest, credential):
        self._check()
        birth = _birth(user, profile, self._origin, started=True)
        row = D1ProvisionOperation.objects.select_for_update().filter(owner_id=user.pk).first()
        _require(row is not None and not row.redeemed and _now() < row.expires_at
                 and row.session_digest == digest and row.origin == self._origin
                 and row.profile_anchor == profile.pk and row.birth_nonce == birth.birth_nonce
                 and row.credential_digest == _digest(credential))
        return row

    def _receipt(self, row, credential, proof_id):
        # The authenticated COSE key is normalized to the same DER SPKI used
        # by the browser. The original ticket still binds its exact COSE bytes.
        cose = _one_cbor(bytes(credential.public_key))
        _cose(cose)
        key = ec.EllipticCurvePublicNumbers(
            int.from_bytes(cose[-2], "big"), int.from_bytes(cose[-3], "big"),
            ec.SECP256R1(),
        ).public_key()
        spki = key.public_bytes(serialization.Encoding.DER,
                                serialization.PublicFormat.SubjectPublicKeyInfo)
        raw = bytes(credential.credential_id)
        binding_digest = hashlib.sha256(len(raw).to_bytes(4, "big") + raw + spki).hexdigest()
        now = int(_now().timestamp()*1000)
        expires = int(row.expires_at.timestamp()*1000)
        _require(now < expires)
        receipt = _canonical([
            "IAMINA-D1-NATIVE-PROVISION-QUALIFICATION-REDEEMED-V2",
            row.owner_id, row.profile_anchor, row.origin, row.session_digest,
            row.credential_digest, binding_digest, row.birth_nonce,
            row.operation_id, hashlib.sha256(row.ticket.encode("ascii")).hexdigest(),
            proof_id, now, expires,
        ])
        der = self._key.sign(receipt.encode("ascii"), ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der)
        return receipt, r.to_bytes(32, "big") + s.to_bytes(32, "big")

    def begin_redeem(self, token, password):
        self._check()
        return _begin(token, password, self._origin, "redeem", guard=self._pending)

    def redeem(self, token, ceremony_id, assertion, *, ticket, signature):
        self._check()
        _require(type(ticket) is str and ticket.isascii() and 0 < len(ticket) <= 4096
                 and type(signature) is bytes and len(signature) == 64)

        def consume(user, profile, digest, credential, proof_id):
            row = self._pending(user, profile, digest, credential)
            _require(ticket == row.ticket and secrets.compare_digest(signature, bytes(row.signature)))
            try:
                der = encode_dss_signature(int.from_bytes(signature[:32], "big"),
                                           int.from_bytes(signature[32:], "big"))
                self._key.public_key().verify(der, ticket.encode("ascii"), ec.ECDSA(hashes.SHA256()))
            except Exception:
                raise WebAuthnRefused("D1_WEBAUTHN_REFUSED") from None
            row.redeemed = True
            row.save(update_fields=["redeemed"])
            receipt, receipt_signature = self._receipt(row, credential, proof_id)
            return {"operationId": row.operation_id, "qualificationRedeemed": True,
                    "admissionAuthorized": False, "receipt": receipt,
                    "receiptSignature": receipt_signature}

        return _finish(token, ceremony_id, self._origin, "redeem", None, assertion,
                       after_verified=consume)
