"""R2 normal product request/status/terminal worker seam, unmounted source-only.

No live adapter exists. No endpoint, database, secret lookup or action is enabled.
This module describes executable orchestration; ports MUST be implemented as
reviewed scope-bound durable transactions, not client-supplied evidence or booleans.
"""
from secrets import token_hex
from uuid import uuid4
from contextlib import contextmanager

from . import d1_erasure_r2_workflow as w
from .d1_erasure_review_contract import ErasureContractRefused, _uuid, _clock

R2_PRODUCT_ROUTE_APPROVED = True
R2_PRODUCT_WORKER_APPROVED = False
R2_PRODUCT_STATUS_APPROVED = True
CONFIRMATION = "ERASE_SYNTHETIC_B_ONLY"


def _need(ok):
    if ok is not True:
        raise ErasureContractRefused("ERASURE_R2_PRODUCT_REFUSED")


def _adapter(kind):
    """Hard disabled, no fallback or environment-selectable implementation."""
    flags={"request":R2_PRODUCT_ROUTE_APPROVED,"worker":R2_PRODUCT_WORKER_APPROVED,
           "status":R2_PRODUCT_STATUS_APPROVED}
    _need(kind in flags and flags[kind] is True)
    w.require_runtime_binding(w.B_REFERENCE, terminal=kind=="worker",
                              status=kind=="status")
    # Deliberately missing until actual 0035/schema/catalog/role pins are reviewed.
    from .d1_erasure_r2_bound_ports import bound_port
    port=bound_port(kind)
    _need(port is not None)
    return port


def _prepare(port, owner, actor_ref, operation, token):
    """Owner comes exclusively from existing verified native _owned() helper.
    Caller maintains exact locked native owner/version transaction. Request port
    has no old-table grants; verifies trusted bound owner/actor, prior independently
    verified inventory, one active request and commits PENDING separately.
    Returns Request with committed DB request reference and DB UTC time.
    """
    _need(type(owner.pk) is int and owner.pk==201 and str(owner.reference)==w.B_REFERENCE)
    _uuid(actor_ref); _uuid(operation)
    key=port.status_digest_key()
    digest=w.candidate_capability_digest(key,token,operation)
    inv=port.verified_inventory(owner,operation)
    w._check_inventory(inv)
    saved=port.begin_pending(owner,actor_ref,operation,digest,inv)
    expected=w.plan_begin(inv,operation,saved.request_ref,digest,saved.requested_at)
    _need(saved==expected and port.read_request(operation)==saved)
    return {"operation":operation,"status":"PENDING","scope":w.SCOPE,
            "status_capability":token,"backup_disposition":w.BACKUP_DISPOSITION}


@contextmanager
def _verified_owner(request,transport,password):
    from .account_rights_product import _owned, _locked_owner, DB
    from django.db import transaction
    owner,actor=_owned(request,transport,password)
    _need(owner.pk==201 and str(owner.reference)==w.B_REFERENCE)
    with transaction.atomic(using=DB,durable=True):
        _locked_owner(owner)
        yield owner,str(actor)


def prepare_request(request, transport, password, confirmation):
    """Exact protected erase route entry. No mutation when disabled."""
    port=_adapter('request')
    _need(type(confirmation) is str and confirmation==CONFIRMATION)
    # Keep exact old rights profile/user locks through separate isolated request
    # transaction; request role has NO old-table grants. Return token only after
    # both scopes exit. If outer scope faults after PENDING commit, no reply and
    # no terminal dispatch without independent custody proof.
    with _verified_owner(request,transport,password) as (owner,actor):
        operation=port.preauthorized_operation(owner,actor)
        result=_prepare(port,owner,actor,operation,token_hex(32))
    return result


def _custody(port, owner, actor_ref, operation, trusted_custody_ref):
    """Only an independently verified status-possession receipt (not a client bool)."""
    req=port.read_request(_uuid(operation))
    _need(req.operation==operation)
    ref=port.verify_status_possession(req,owner,actor_ref,trusted_custody_ref)
    expected=w.plan_custody(req,ref,port.db_now())
    _need(port.cas_authenticated_request(owner,actor_ref,req,expected)==expected
          and port.read_request(operation)==expected)
    return expected


def retrieve_evidence(request,transport,password,operation,kind):
    port=_adapter('request')
    with _verified_owner(request,transport,password) as (owner,actor):
        result=port.retrieve_evidence(owner,actor,operation,kind)
    return result

def confirm_custody(request,transport,password,operation,receipt):
    port=_adapter('request')
    with _verified_owner(request,transport,password) as (owner,actor):
        result=_custody(port,owner,actor,operation,receipt).stage.value
    return result


def _local(port, owner, actor_ref, operation, trusted_disposition_ref):
    """Trusted device-specific owner-bound readback, never raw client PII or data."""
    req=port.read_request(_uuid(operation))
    _need(req.operation==operation)
    ref,a_witness=port.verify_local_disposition(req,owner,actor_ref,trusted_disposition_ref)
    expected=w.plan_local_disposition(req,ref,a_witness,port.db_now())
    _need(port.cas_authenticated_request(owner,actor_ref,req,expected)==expected
          and port.read_request(operation)==expected)
    return expected


def confirm_local_disposition(request,transport,password,operation,receipt):
    port=_adapter('request')
    with _verified_owner(request,transport,password) as (owner,actor):
        result=_local(port,owner,actor,operation,receipt).stage.value
    return result


def _status(port, operation, token):
    """Read-only post-identity status after protected transport and rate admission.
    Port must not query erased identity; no owner ID/metadata/capability echoed.
    """
    req=port.read_status_only(_uuid(operation))
    key=port.status_digest_key()
    now=port.db_now()
    _need(req.operation==operation and w.verify_custody_token(req,key,token,now))
    if req.stage is w.Stage.COMPLETED:
        proof=port.read_verified_final_proof(req)
    else:
        proof=None
    projection=w.public_status_projection(req,key,token,now,proof)
    port.observe_status_possession(operation,projection)
    return projection


def status_request(request, operation, token):
    """Separate exact same-origin/OIDC protected status transport, no native bearer."""
    port=None
    # Bound port must independently attest trusted transport/rate and exact body.
    try:
        port=_adapter("status")
        _need(port.verify_status_transport_and_rate(request) is True)
        return _status(port,operation,token)
    except Exception:
        # Uniform refusal; only a fixed stage is emitted to protected logs.
        if port is None:print('D1_R2_STATUS_FAILURE phase=ADAPTER',flush=True)
        else:port.report_status_failure()
        raise ErasureContractRefused("ERASURE_STATUS_UNAVAILABLE") from None


def run_terminal_worker():
    """Single actual entry: worker itself owns signed gate and durable dispatch CAS."""
    _need(R2_PRODUCT_WORKER_APPROVED is True)
    from . import d1_erasure_r2_terminal_worker as terminal
    return terminal.perform_terminal_once()
