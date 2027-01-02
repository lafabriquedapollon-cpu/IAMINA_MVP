"""R2 protected synthetic erasure orchestration contract, source-only.

Pure transition planning; no HTTP, SQL, storage, authority, I/O or deletion.
Binding flags deliberately false until exact R3 adapters and migration are reviewed.
The caller must assemble independently verified durable evidence, never HTTP claims.
"""
from dataclasses import dataclass, replace
from datetime import datetime, timezone, timedelta
from enum import Enum
from hashlib import sha256
import json

from .d1_erasure_review_contract import (
    ErasureContractRefused, _uuid, _clock, _hex64,
    _validate_final_receipt_shape, _candidate_status_digest,
    _matches_status_digest,
)

R2_BINDING_APPROVED = True
R2_TERMINAL_APPROVED = False
R2_STATUS_APPROVED = True
SCOPE = "PROTECTED_DEV"
B_REFERENCE = "31424019-8b95-4b9e-8d35-3d9c1f91d930"
A_REFERENCE = "506e20e9-3111-442b-92e3-be142c8050be"
POLICY = "D1_R2_SYNTHETIC_B_30D"
BACKUP_DISPOSITION = "RETAINED_RECOVERY_ONLY_NO_RESTORE"
RETENTION = timedelta(days=30)
CAPABILITY_TTL = timedelta(days=30)
EXPECTED_COUNTS = (
    ("auth_user", 1), ("core_auditlog", 5), ("core_basepatientprofile", 1),
    ("core_d1accountbirth", 1), ("core_d1productinitialconsumption", 1),
    ("core_d1webauthncredential", 1), ("core_accountrightsoperation", 1),
)
EXPECTED_ZERO_FK = 32


class Stage(Enum):
    PENDING_CUSTODY = "PENDING_CUSTODY"
    PENDING_LOCAL = "PENDING_LOCAL"
    PENDING_TERMINAL = "PENDING_TERMINAL"
    TERMINAL_DISPATCHED = "TERMINAL_DISPATCHED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    COMPLETED = "COMPLETED"


def _need(value):
    if value is not True:
        raise ErasureContractRefused("ERASURE_R2_REFUSED")


def _same_ref(left, right):
    return _uuid(left) == _uuid(right)


def require_runtime_binding(owner_ref, *, terminal=False, status=False):
    _need(R2_BINDING_APPROVED is True)
    _need(_same_ref(owner_ref, B_REFERENCE))
    if terminal:
        _need(R2_TERMINAL_APPROVED is True)
    if status:
        _need(R2_STATUS_APPROVED is True)


@dataclass(frozen=True)
class Inventory:
    owner_ref: str
    manifest_ref: str
    owner_evidence_ref: str
    counts: tuple
    zero_fk: int
    a_witness_digest: str
    native_provider_evidence_ref: str
    backup_restriction_ref: str


@dataclass(frozen=True)
class Request:
    operation: str
    owner_ref: str
    request_ref: str
    policy: str
    requested_at: datetime
    expires_at: datetime
    capability_digest: str
    a_witness_digest: str
    manifest_ref: str
    owner_evidence_ref: str
    native_provider_evidence_ref: str
    backup_restriction_ref: str
    stage: Stage
    custody_ref: str | None = None
    custody_at: datetime | None = None
    local_disposition_ref: str | None = None
    local_disposition_at: datetime | None = None
    terminal_authorization_ref: str | None = None
    terminal_dispatch_ref: str | None = None
    terminal_dispatch_at: datetime | None = None
    completed_at: datetime | None = None
    completion_proof_digest: str | None = None
    receipt_retention_until: datetime | None = None


@dataclass(frozen=True)
class FinalEvidence:
    refs: tuple
    external_outcome: str
    completion_record: int
    local_commit_at: datetime
    audited_at: datetime
    reread_at: datetime
    a_witness_digest: str
    terminal_dispatch_ref: str
    terminal_authorization_ref: str
    manifest_ref: str
    b_active_absent_ref: str
    hooks_ref: str
    backup_restriction_ref: str
    a_unchanged_ref: str
    worker_closure_ref: str


def _check_inventory(inv):
    _need(type(inv) is Inventory)
    _need(_same_ref(inv.owner_ref, B_REFERENCE))
    fixed=(inv.manifest_ref,inv.owner_evidence_ref,inv.native_provider_evidence_ref,
           inv.backup_restriction_ref)
    for ref in fixed: _uuid(ref)
    _need(len(set(fixed))==len(fixed))
    _need(type(inv.zero_fk) is int and inv.zero_fk == EXPECTED_ZERO_FK)
    _need(type(inv.counts) is tuple and inv.counts == EXPECTED_COUNTS and
          all(type(x) is tuple and type(x[0]) is str and type(x[1]) is int
              for x in inv.counts))
    _hex64(inv.a_witness_digest)


def _check_state(req, stage):
    _need(type(req) is Request and req.stage is stage)
    _need(_same_ref(req.owner_ref, B_REFERENCE))
    _need(req.policy == POLICY)
    _uuid(req.operation)
    _uuid(req.request_ref)
    _hex64(req.capability_digest)
    _hex64(req.a_witness_digest)
    _need(_clock(req.expires_at) == _clock(req.requested_at) + CAPABILITY_TTL)
    fixed=(req.operation,req.request_ref,req.manifest_ref,req.owner_evidence_ref,
           req.native_provider_evidence_ref,req.backup_restriction_ref)
    staged=(req.custody_ref,req.local_disposition_ref,req.terminal_authorization_ref,
            req.terminal_dispatch_ref)
    expected={Stage.PENDING_CUSTODY:0,Stage.PENDING_LOCAL:1,Stage.PENDING_TERMINAL:2,
              Stage.TERMINAL_DISPATCHED:4,Stage.REVIEW_REQUIRED:4,Stage.COMPLETED:4}[stage]
    for ref in fixed+staged[:expected]: _uuid(ref)
    _need(all(ref is None for ref in staged[expected:]))
    _need(len(set(fixed+staged[:expected]))==len(fixed)+expected)
    times=(req.custody_at,req.local_disposition_at,req.terminal_dispatch_at)
    time_count={0:0,1:1,2:2,4:3}[expected]
    _need(all(t is None for t in times[time_count:]))
    clocks=[_clock(req.requested_at)]+[_clock(t) for t in times[:time_count]]
    _need(clocks==sorted(clocks) and clocks[-1]<req.expires_at)
    if stage is Stage.COMPLETED:
        _need(clocks[-1]<=_clock(req.completed_at)<req.expires_at)
        _hex64(req.completion_proof_digest)
        _need(_clock(req.receipt_retention_until)==req.completed_at+RETENTION)
    else:
        _need(req.completed_at is None and req.completion_proof_digest is None
              and req.receipt_retention_until is None)


def plan_begin(inv, operation, request_ref, capability_digest, requested_at):
    """Planning only. Request ref must name a committed PENDING request."""
    _check_inventory(inv)
    result=Request(operation, B_REFERENCE, request_ref, POLICY,
                   _clock(requested_at), requested_at + CAPABILITY_TTL,
                   _hex64(capability_digest), inv.a_witness_digest,
                   inv.manifest_ref,inv.owner_evidence_ref,inv.native_provider_evidence_ref,
                   inv.backup_restriction_ref,Stage.PENDING_CUSTODY)
    _check_state(result,Stage.PENDING_CUSTODY)
    return result


def plan_custody(req, custody_ref, now):
    """After independently verified capability possession before destruction."""
    _check_state(req, Stage.PENDING_CUSTODY)
    _need(_clock(req.requested_at) <= _clock(now) < req.expires_at)
    _need(_uuid(custody_ref) not in {req.operation, req.request_ref})
    result=replace(req,custody_ref=custody_ref,custody_at=now,stage=Stage.PENDING_LOCAL)
    _check_state(result,Stage.PENDING_LOCAL)
    return result


def plan_local_disposition(req, disposition_ref, a_witness_digest, now):
    """Only verified owner-scoped local absence; never accepts a client boolean."""
    _check_state(req, Stage.PENDING_LOCAL)
    _need(_clock(req.requested_at) <= _clock(now) < req.expires_at)
    _uuid(req.custody_ref)
    _need(_uuid(disposition_ref) not in {req.operation, req.request_ref, req.custody_ref})
    _need(_hex64(a_witness_digest) == req.a_witness_digest)
    result=replace(req,local_disposition_ref=disposition_ref,local_disposition_at=now,
                   stage=Stage.PENDING_TERMINAL)
    _check_state(result,Stage.PENDING_TERMINAL)
    return result


def plan_terminal_dispatch(req, inv, authorization_ref, dispatch_ref, now):
    """Only a durable once-only dispatch reservation; no deletion or retry here."""
    _check_state(req, Stage.PENDING_TERMINAL)
    _check_inventory(inv)
    _need(_clock(req.requested_at) <= _clock(now) < req.expires_at)
    _uuid(req.custody_ref)
    _uuid(req.local_disposition_ref)
    _need(_hex64(inv.a_witness_digest) == req.a_witness_digest)
    _need((inv.manifest_ref,inv.owner_evidence_ref,inv.native_provider_evidence_ref,
           inv.backup_restriction_ref)==(req.manifest_ref,req.owner_evidence_ref,
           req.native_provider_evidence_ref,req.backup_restriction_ref))
    result=replace(req,terminal_authorization_ref=authorization_ref,
                   terminal_dispatch_ref=dispatch_ref,terminal_dispatch_at=now,
                   stage=Stage.TERMINAL_DISPATCHED)
    _check_state(result,Stage.TERMINAL_DISPATCHED)
    return result


def plan_review_required(req):
    """Effect uncertainty is terminal for this dispatch, not a retry instruction."""
    _check_state(req, Stage.TERMINAL_DISPATCHED)
    return replace(req, stage=Stage.REVIEW_REQUIRED)


def _proof_digest(proof):
    payload=(sorted(proof.refs),proof.external_outcome,proof.completion_record,
             proof.local_commit_at.isoformat(),proof.audited_at.isoformat(),
             proof.reread_at.isoformat(),proof.a_witness_digest,
             proof.terminal_dispatch_ref,proof.terminal_authorization_ref,
             proof.manifest_ref,proof.b_active_absent_ref,proof.hooks_ref,
             proof.backup_restriction_ref,proof.a_unchanged_ref,proof.worker_closure_ref)
    return sha256(json.dumps(payload,separators=(',',':'),ensure_ascii=True).encode('ascii')).hexdigest()


def plan_completion(req, proof):
    """Pure candidate transition. Durable adapters must verify every receipt."""
    _check_state(req, Stage.TERMINAL_DISPATCHED)
    _need(type(proof) is FinalEvidence)
    _need(type(proof.refs) is tuple)
    _need(all(type(x) is tuple and len(x) == 2 and type(x[0]) is str
              and type(x[1]) is str for x in proof.refs))
    refs = dict(proof.refs)
    _need(len(refs) == len(proof.refs))
    _need(_same_ref(proof.terminal_dispatch_ref, req.terminal_dispatch_ref))
    _need(_same_ref(proof.terminal_authorization_ref, req.terminal_authorization_ref))
    _need(_same_ref(proof.manifest_ref, req.manifest_ref))
    _need(_same_ref(proof.backup_restriction_ref, req.backup_restriction_ref))
    _need(_same_ref(refs.get('owner'),req.owner_evidence_ref))
    _need(_same_ref(refs.get('external_outcome'),req.native_provider_evidence_ref))
    _need(_same_ref(refs.get("durable_request"), req.request_ref))
    _need(_same_ref(refs.get("vault_disposition"), req.local_disposition_ref))
    _need(_hex64(proof.a_witness_digest) == req.a_witness_digest)
    _need(proof.external_outcome == "VERIFIED_NOT_APPLICABLE")
    extras = (proof.b_active_absent_ref, proof.hooks_ref, proof.backup_restriction_ref,
              proof.a_unchanged_ref,proof.worker_closure_ref)
    for ref in extras:
        _uuid(ref)
    _need(len(set(extras)) == len(extras))
    _need(not set(extras).intersection(refs.values()))
    reserved={req.operation,req.manifest_ref,req.custody_ref,
              req.terminal_authorization_ref,req.terminal_dispatch_ref}
    _need(not reserved.intersection(refs.values()))
    _need(not reserved.intersection(extras))
    _validate_final_receipt_shape(
        refs, proof.external_outcome, proof.completion_record, req.requested_at,
        proof.local_commit_at, proof.audited_at, proof.reread_at)
    _need(_clock(req.terminal_dispatch_at)<=_clock(proof.local_commit_at)
          and _clock(proof.reread_at)<req.expires_at)
    result=replace(req,stage=Stage.COMPLETED,completed_at=proof.reread_at,
                   completion_proof_digest=_proof_digest(proof),
                   receipt_retention_until=proof.reread_at+RETENTION)
    _check_state(result,Stage.COMPLETED)
    return result


def verify_custody_token(req, key, token, now):
    """No token generation, lookup, persistence, rate check or route here."""
    _need(type(req) is Request and type(req.stage) is Stage)
    _check_state(req, req.stage)
    _need(_clock(req.requested_at) <= _clock(now) < req.expires_at)
    return _matches_status_digest(key, token, req.operation,
                                  req.owner_ref, req.capability_digest,
                                  req.expires_at, now)


def public_status_projection(req, key, token, now, proof=None):
    """Pure token-bound projection; runtime transport/rate/authority still required."""
    _need(verify_custody_token(req, key, token, now))
    _need(type(req) is Request and type(req.stage) is Stage)
    _check_state(req, req.stage)
    _need(_clock(req.requested_at) <= _clock(now) < req.expires_at)
    status = ("COMPLETED" if req.stage is Stage.COMPLETED else
              "REVIEW_REQUIRED" if req.stage is Stage.REVIEW_REQUIRED else "PENDING")
    if req.stage is Stage.COMPLETED:
        _need(type(proof) is FinalEvidence)
        _need(_clock(req.completed_at)<=_clock(now))
        base=replace(req,stage=Stage.TERMINAL_DISPATCHED,completed_at=None,
                     completion_proof_digest=None,receipt_retention_until=None)
        _need(plan_completion(base,proof)==req)
    else:
        _need(proof is None)
    return {"status": status, "scope": SCOPE,
            "backup_disposition": BACKUP_DISPOSITION,
            "retention_days": RETENTION.days}


def candidate_capability_digest(key, token, operation):
    """Internal pure test vector helper, never an issuer or runtime entrypoint."""
    return _candidate_status_digest(key, token, operation, B_REFERENCE)
