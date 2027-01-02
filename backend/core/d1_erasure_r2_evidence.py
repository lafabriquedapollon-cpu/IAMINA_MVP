"""R2 strict signed evidence envelope. No issuer, key generation, I/O or authority.

Only a reviewed, independent operator-side issuer may sign after actual evidence
verification. Runtime receives pinned public key only; never private signing key.
A valid signature authenticates the attestation, not truth of unobserved facts.
"""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from .d1_erasure_review_contract import ErasureContractRefused,_uuid,_hex64,_clock
from .d1_erasure_r2_workflow import B_REFERENCE,SCOPE,POLICY

EVIDENCE_BINDING_APPROVED=True
PINNED_PUBLIC_KEY_SHA='4696536a64279266f6bd9eb4de80f68a94fb98f029ddb3a29d3c20bfe23ad60c'
DOMAIN=b"IAMINA_D1_R2_EVIDENCE_V1\x00"
TTL=timedelta(days=30)
KINDS={
 "OWNER_SCOPE":"VERIFIED",
 "OWNER_REAUTH":"VERIFIED",
 "INVENTORY_37":"VERIFIED",
 "NATIVE_PROVIDER":"VERIFIED_NOT_APPLICABLE",
 "BACKUP_RESTRICTION":"RETAINED_RECOVERY_ONLY_NO_RESTORE",
 "DURABLE_REQUEST":"VERIFIED",
 "STATUS_POSSESSION":"VERIFIED",
 "LOCAL_B_DISPOSITION":"VERIFIED_DEVICE_SCOPE_ONLY",
 "LOCAL_DEVICE_INTENT":"AUTHORIZED_DEVICE_SCOPE_ONLY",
 "LOCAL_A_UNCHANGED":"VERIFIED_DEVICE_SCOPE_ONLY",
 "A_PREWORKER_SUCCESSOR":"VERIFIED",
 "B_PREWORKER_INVENTORY_SUCCESSOR":"VERIFIED",
 "TERMINAL_GO":"VERIFIED",
 "TERMINAL_CONTINUATION":"VERIFIED",
 "TERMINAL_CONTINUATION_SUCCESSOR":"VERIFIED",
 "DISPATCH_RESERVATION":"VERIFIED",
 "HOOKS_CONFIRMED":"VERIFIED",
 "CLEANUP_CONFIRMED":"VERIFIED",
 "B_ACTIVE_ABSENT":"VERIFIED",
 "LOCAL_COMMIT":"VERIFIED",
 "SESSION_INVALIDATED":"VERIFIED",
 "AUDIT_CONFIRMED":"VERIFIED",
 "COMPLETION_RECORD":"VERIFIED",
 "A_UNCHANGED":"VERIFIED",
 "WORKER_CLOSURE":"VERIFIED",
}
FIELDS=frozenset(("version","reference","operation","owner_reference","scope","policy",
                  "kind","outcome","source_digest","observed_at","expires_at"))

def _need(ok):
    if ok is not True: raise ErasureContractRefused("ERASURE_EVIDENCE_REFUSED")

def _utc_text(value):
    _need(type(value) is str and value.endswith("+00:00"))
    try: instant=datetime.fromisoformat(value)
    except ValueError: raise ErasureContractRefused("ERASURE_EVIDENCE_REFUSED") from None
    _need(_clock(instant).isoformat()==value)
    return instant

def canonical_payload(payload):
    _need(type(payload) is dict and set(payload)==FIELDS)
    _need(type(payload["version"]) is int and payload["version"]==1)
    reference=_uuid(payload["reference"]);operation=_uuid(payload["operation"])
    _need(reference!=operation and _uuid(payload["owner_reference"])==B_REFERENCE)
    _need(payload["scope"]==SCOPE and payload["policy"]==POLICY)
    kind=payload["kind"]
    _need(type(kind) is str and kind in KINDS and payload["outcome"]==KINDS[kind])
    _hex64(payload["source_digest"])
    observed=_utc_text(payload["observed_at"]);expires=_utc_text(payload["expires_at"])
    ttl=timedelta(minutes=30) if kind in ("TERMINAL_CONTINUATION","TERMINAL_CONTINUATION_SUCCESSOR") else TTL
    _need(observed<expires<=observed+ttl)
    return DOMAIN+json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")

def verify_signature(payload,signature,public_key,*,operation,kind,now):
    """Pure cryptographic/shape verification; call after actual binding checks."""
    _need(type(signature) is bytes and len(signature)==64)
    _need(type(public_key) is bytes and len(public_key)==32)
    canonical=canonical_payload(payload)
    _need(payload["operation"]==_uuid(operation) and payload["kind"]==kind)
    _need(_utc_text(payload["observed_at"])<=_clock(now)<_utc_text(payload["expires_at"]))
    try: Ed25519PublicKey.from_public_bytes(public_key).verify(signature,canonical)
    except (InvalidSignature,ValueError):
        raise ErasureContractRefused("ERASURE_EVIDENCE_REFUSED") from None
    return payload["reference"],sha256(canonical).hexdigest()

def verify_bound(payload,signature,public_key,*,operation,kind,now):
    _need(EVIDENCE_BINDING_APPROVED is True and type(PINNED_PUBLIC_KEY_SHA) is str)
    _need(type(public_key) is bytes and sha256(public_key).hexdigest()==_hex64(PINNED_PUBLIC_KEY_SHA))
    return verify_signature(payload,signature,public_key,operation=operation,kind=kind,now=now)

