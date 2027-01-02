"""Dormant D1 protected synthetic B erasure evidence primitives; no I/O or authority.

These validators do not verify the truth of a component receipt. Never treat return
values as authority or write COMPLETED without independent durable receipt checks.
The actual route remains refused until a separate reviewed B-only binding exists.
"""
from datetime import datetime, timezone
from hmac import compare_digest, digest
from uuid import UUID

ERASURE_BINDING_APPROVED = False
POST_IDENTITY_STATUS_APPROVED = False
ERASURE_B_OWNER_REFERENCE = None
ERASURE_COMPONENTS = frozenset((
    "owner", "durable_request", "cleanup_confirmed", "external_outcome",
    "local_commit", "completion_record", "audit_confirmed",
    "session_invalidated", "vault_disposition",
))
EXTERNAL_OUTCOMES = frozenset(("VERIFIED_ERASED", "VERIFIED_NOT_APPLICABLE"))
STATUSES = frozenset(("PENDING", "INCOMPLETE", "REVIEW_REQUIRED", "COMPLETED"))


class ErasureContractRefused(ValueError):
    pass


def _need(value):
    if not value:
        raise ErasureContractRefused("ERASURE_CONTRACT_REFUSED")


def _uuid(value):
    _need(type(value) is str and len(value) == 36)
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError):
        raise ErasureContractRefused("ERASURE_CONTRACT_REFUSED") from None
    _need(str(parsed) == value and parsed.int != 0)
    return value


def _clock(value):
    _need(type(value) is datetime and value.tzinfo is timezone.utc)
    return value


def _hex64(value):
    _need(type(value) is str and len(value) == 64 and
          all(c in "0123456789abcdef" for c in value))
    return value


def require_b_binding(verified_owner_reference):
    # These source pins are deliberately NOT configurable by HTTP or env.
    # Never select an owner from a caller-supplied reference.
    _need(ERASURE_BINDING_APPROVED is True and
          type(ERASURE_B_OWNER_REFERENCE) is str)
    _need(_uuid(verified_owner_reference) == _uuid(ERASURE_B_OWNER_REFERENCE))


def _validate_final_receipt_shape(refs, external_outcome, completion_record_ref,
                                  requested_at, local_commit_at, audited_at,
                                  reread_at):
    """Pure structural validation ONLY; requires independently verified inputs."""
    _need(type(refs) is dict and set(refs) == ERASURE_COMPONENTS)
    for value in refs.values():
        _uuid(value)
    _need(len(set(refs.values())) == len(ERASURE_COMPONENTS))
    _need(type(external_outcome) is str and external_outcome in EXTERNAL_OUTCOMES)
    _need(type(completion_record_ref) is int and completion_record_ref > 0)
    _need(_clock(requested_at) <= _clock(local_commit_at) <=
          _clock(audited_at) <= _clock(reread_at))
    # No completion decision, persistence, disclosure, or affirmative receipt.
    return None


def _candidate_status_digest(key, token, operation_id, owner_reference):
    """Optional post-identity custody design; no token generation or persistence."""
    _need(type(key) is bytes and len(key) == 32)
    message = ("IAMINA_D1_ERASURE_STATUS_V1\x00PROTECTED_DEV\x00" +
               _uuid(operation_id) + "\x00" + _uuid(owner_reference) +
               "\x00" + _hex64(token)).encode("ascii")
    return digest(key, message, "sha256").hex()


def _matches_status_digest(key, token, operation_id, owner_reference,
                           expected_digest, expires_at, now):
    """Pure calculation. Must be called only after verified transport and rate gate."""
    _need(_clock(now) < _clock(expires_at))
    return compare_digest(
        _candidate_status_digest(key, token, operation_id, owner_reference),
        _hex64(expected_digest),
    )


def require_post_identity_status(verified_owner_reference):
    # No runtime route, token issuer, status read or authority exists here.
    require_b_binding(verified_owner_reference)
    _need(POST_IDENTITY_STATUS_APPROVED is True)