"""R2 isolated receipt repository. Source-only, not a bound port.

No Django connection discovery, user lookup, catalog change or terminal delete.
Caller supplies a reviewed role-specific connection only after exact binding,
transaction and TLS checks. Current SOURCE_BOUND is False, so no SQL can execute.
All fields explicitly projected; no owner identity, email, password or raw token.
"""
from dataclasses import asdict
from datetime import datetime, timezone
from uuid import UUID
import json

from . import d1_erasure_r2_workflow as w
from .d1_erasure_review_contract import ErasureContractRefused, _uuid, _clock

SOURCE_BOUND=True
RECEIPT_TABLE="public.core_d1_erasure_r2_receipt"
AUDIT_TABLE="public.core_d1_erasure_r2_audit"
_COLUMNS=(
    "operation","policy","stage","requested_at","capability_expires_at",
    "capability_digest","a_witness_digest","request_ref","manifest_ref",
    "owner_evidence_ref","native_provider_evidence_ref","backup_restriction_ref",
    "custody_ref","custody_at","local_disposition_ref","local_disposition_at",
    "terminal_authorization_ref","terminal_dispatch_ref","terminal_dispatch_at",
    "completion_proof_digest","completed_at","receipt_retention_until",
)
_MUTABLE=(
    "stage","custody_ref","custody_at","local_disposition_ref","local_disposition_at",
    "terminal_authorization_ref","terminal_dispatch_ref","terminal_dispatch_at",
    "completion_proof_digest","completed_at","receipt_retention_until",
)
_EVENTS={
    (w.Stage.PENDING_CUSTODY,w.Stage.PENDING_LOCAL):("CUSTODY_VERIFIED","custody_ref"),
    (w.Stage.PENDING_LOCAL,w.Stage.PENDING_TERMINAL):("LOCAL_DISPOSITION_VERIFIED","local_disposition_ref"),
    (w.Stage.PENDING_TERMINAL,w.Stage.TERMINAL_DISPATCHED):("DISPATCH_RESERVED","terminal_dispatch_ref"),
    (w.Stage.TERMINAL_DISPATCHED,w.Stage.REVIEW_REQUIRED):("REVIEW_REQUIRED",None),
    (w.Stage.TERMINAL_DISPATCHED,w.Stage.COMPLETED):("FINALITY_VERIFIED",None),
}
_REQUEST_EDGES={(w.Stage.PENDING_CUSTODY,w.Stage.PENDING_LOCAL),
                (w.Stage.PENDING_LOCAL,w.Stage.PENDING_TERMINAL)}
_FINALITY_EDGES=set(_EVENTS)-_REQUEST_EDGES
_EDGE_COLUMNS={
 (w.Stage.PENDING_CUSTODY,w.Stage.PENDING_LOCAL):("stage","custody_ref","custody_at"),
 (w.Stage.PENDING_LOCAL,w.Stage.PENDING_TERMINAL):("stage","local_disposition_ref","local_disposition_at"),
 (w.Stage.PENDING_TERMINAL,w.Stage.TERMINAL_DISPATCHED):("stage","terminal_authorization_ref","terminal_dispatch_ref","terminal_dispatch_at"),
 (w.Stage.TERMINAL_DISPATCHED,w.Stage.REVIEW_REQUIRED):("stage",),
 (w.Stage.TERMINAL_DISPATCHED,w.Stage.COMPLETED):("stage","completion_proof_digest","completed_at","receipt_retention_until"),
}
_INITIAL_COLUMNS=tuple(k for k in _COLUMNS if k not in _MUTABLE or k=="stage")


def _need(ok):
    if ok is not True: raise ErasureContractRefused("ERASURE_R2_RECEIPT_REFUSED")


def _utc(value):
    # psycopg can use non-UTC tzinfo even for a UTC instant. Normalize only
    # timezone-aware datetimes from typed DB columns, not user strings.
    _need(type(value) is datetime and value.utcoffset() is not None)
    return value.astimezone(timezone.utc)


def _opt_utc(value): return None if value is None else _utc(value)
def _opt_uuid(value):
    _need(value is None or type(value) is UUID)
    return None if value is None else _uuid(str(value))


def encode_proof(proof):
    _need(type(proof) is w.FinalEvidence)
    obj=asdict(proof)
    for key in ("local_commit_at","audited_at","reread_at"):
        obj[key]=_clock(obj[key]).isoformat()
    # Only fixed schema fields, no raw capability or patient data.
    return json.dumps(obj,separators=(",",":"),ensure_ascii=True,sort_keys=True)


def decode_proof(value):
    if type(value) is str: value=json.loads(value)
    keys=set(w.FinalEvidence.__dataclass_fields__)
    _need(type(value) is dict and set(value)==keys)
    obj=dict(value)
    _need(type(obj["refs"]) is list)
    obj["refs"]=tuple(tuple(x) for x in obj["refs"])
    for key in ("local_commit_at","audited_at","reread_at"):
        _need(type(obj[key]) is str and obj[key].endswith("+00:00"))
        obj[key]=_clock(datetime.fromisoformat(obj[key]))
    return w.FinalEvidence(**obj)


def _wire(req):
    w._check_state(req,req.stage)
    return {
        "operation":UUID(req.operation),"policy":req.policy,"stage":req.stage.value,
        "requested_at":req.requested_at,"capability_expires_at":req.expires_at,
        "capability_digest":req.capability_digest,"a_witness_digest":req.a_witness_digest,
        "request_ref":UUID(req.request_ref),"manifest_ref":UUID(req.manifest_ref),
        "owner_evidence_ref":UUID(req.owner_evidence_ref),
        "native_provider_evidence_ref":UUID(req.native_provider_evidence_ref),
        "backup_restriction_ref":UUID(req.backup_restriction_ref),
        "custody_ref":None if req.custody_ref is None else UUID(req.custody_ref),
        "custody_at":req.custody_at,
        "local_disposition_ref":None if req.local_disposition_ref is None else UUID(req.local_disposition_ref),
        "local_disposition_at":req.local_disposition_at,
        "terminal_authorization_ref":None if req.terminal_authorization_ref is None else UUID(req.terminal_authorization_ref),
        "terminal_dispatch_ref":None if req.terminal_dispatch_ref is None else UUID(req.terminal_dispatch_ref),
        "terminal_dispatch_at":req.terminal_dispatch_at,
        "completion_proof_digest":req.completion_proof_digest,
        "completed_at":req.completed_at,"receipt_retention_until":req.receipt_retention_until,
    }


def _decode_header(row):
    _need(type(row) is tuple and len(row)==len(_COLUMNS)+2)
    row_id,rev,*values=row
    _need(type(row_id) is int and row_id>0 and type(rev) is int and rev>=0)
    x=dict(zip(_COLUMNS,values))
    req=w.Request(
        _opt_uuid(x["operation"]),w.B_REFERENCE,_opt_uuid(x["request_ref"]),
        x["policy"],_utc(x["requested_at"]),_utc(x["capability_expires_at"]),
        x["capability_digest"],x["a_witness_digest"],_opt_uuid(x["manifest_ref"]),
        _opt_uuid(x["owner_evidence_ref"]),_opt_uuid(x["native_provider_evidence_ref"]),
        _opt_uuid(x["backup_restriction_ref"]),w.Stage(x["stage"]),
        custody_ref=_opt_uuid(x["custody_ref"]),custody_at=_opt_utc(x["custody_at"]),
        local_disposition_ref=_opt_uuid(x["local_disposition_ref"]),
        local_disposition_at=_opt_utc(x["local_disposition_at"]),
        terminal_authorization_ref=_opt_uuid(x["terminal_authorization_ref"]),
        terminal_dispatch_ref=_opt_uuid(x["terminal_dispatch_ref"]),
        terminal_dispatch_at=_opt_utc(x["terminal_dispatch_at"]),
        completed_at=_opt_utc(x["completed_at"]),
        completion_proof_digest=x["completion_proof_digest"],
        receipt_retention_until=_opt_utc(x["receipt_retention_until"]))
    w._check_state(req,req.stage)
    return row_id,rev,req


def _decode(row):
    _need(type(row) is tuple and len(row)==len(_COLUMNS)+3)
    raw_proof=row[2]
    row_id,rev,req=_decode_header(row[:2]+row[3:])
    proof=None if raw_proof is None else decode_proof(raw_proof)
    _need((proof is not None)==(req.stage is w.Stage.COMPLETED))
    if proof is not None:
        from dataclasses import replace
        base=replace(req,stage=w.Stage.TERMINAL_DISPATCHED,completed_at=None,
                     completion_proof_digest=None,receipt_retention_until=None)
        _need(w.plan_completion(base,proof)==req and proof.completion_record==row_id)
    return row_id,rev,req,proof


class ReceiptRepository:
    """Cursor must be an already admitted scoped DB transaction; no autocommit."""
    def __init__(self, cursor, kind):
        _need(SOURCE_BOUND is True and kind in {"request","finality","status"})
        self.c=cursor
        self.kind=kind

    def _read(self, operation, lock=False):
        _need(type(operation) is str)
        _need(not lock or self.kind in {"request","finality"})
        include_proof=self.kind=="finality"
        self.c.execute("SELECT id,revision,"+("final_proof," if include_proof else "")+",".join(_COLUMNS)+
            " FROM "+RECEIPT_TABLE+" WHERE scope_slot='SYNTHETIC_B_V1' AND operation=%s"+
            (" FOR UPDATE" if lock else ""),[UUID(_uuid(operation))])
        row=self.c.fetchone()
        _need(row is not None and self.c.fetchone() is None)
        if include_proof: return _decode(row)
        row_id,rev,req=_decode_header(row)
        _need(req.stage is not w.Stage.COMPLETED)
        return row_id,rev,req,None

    def read(self, operation):
        _need(self.kind in {'request','finality'})
        return self._read(operation)[2]

    def read_status_header(self, operation):
        _need(self.kind=='status')
        self.c.execute('SELECT id,revision,'+','.join(_COLUMNS)+
            ' FROM '+RECEIPT_TABLE+" WHERE scope_slot='SYNTHETIC_B_V1' AND operation=%s",
            [UUID(_uuid(operation))])
        row=self.c.fetchone()
        _need(row is not None and self.c.fetchone() is None)
        row_id,rev,req=_decode_header(row)
        _need(req.operation==operation)
        # Port keeps revision and request snapshot only within this status request.
        return row_id,rev,req

    def read_status_proof_after_capability(self, row_id,rev,expected):
        _need(self.kind=='status' and expected.stage is w.Stage.COMPLETED)
        # Exact operation+revision and immutable completion digest must still match.
        self.c.execute('SELECT id,revision,final_proof,'+','.join(_COLUMNS)+
            ' FROM '+RECEIPT_TABLE+" WHERE scope_slot='SYNTHETIC_B_V1' AND operation=%s AND id=%s AND revision=%s",
            [UUID(_uuid(expected.operation)),row_id,rev])
        row=self.c.fetchone()
        _need(row is not None and self.c.fetchone() is None)
        actual_id,actual_rev,req,proof=_decode(row)
        _need(actual_id==row_id and actual_rev==rev and req==expected and proof is not None)
        return proof

    def read_proof(self, operation):
        _need(self.kind=='finality')
        return self._read(operation)[3]

    def _audit(self,row_id,event,ref,actor_ref=None):
        _need(self.kind in {"request","finality"})
        _need((self.kind=='request')==(actor_ref is not None))
        if actor_ref is not None:
            actor=UUID(_uuid(actor_ref));_need(actor!=UUID(_uuid(ref)))
            self.c.execute("INSERT INTO "+AUDIT_TABLE+
                " (receipt_id,event,evidence_ref,actor_evidence_ref,occurred_at) VALUES (%s,%s,%s,%s,CURRENT_TIMESTAMP) RETURNING id",
                [row_id,event,UUID(_uuid(ref)),actor])
        else:
            self.c.execute("INSERT INTO "+AUDIT_TABLE+
                " (receipt_id,event,evidence_ref,occurred_at) VALUES (%s,%s,%s,CURRENT_TIMESTAMP) RETURNING id",
                [row_id,event,UUID(_uuid(ref))])
        row=self.c.fetchone()
        _need(type(row) is tuple and len(row)==1 and type(row[0]) is int and row[0]>0)
        return row[0]

    def insert_pending(self,req,actor_ref):
        _need(self.kind=="request")
        w._check_state(req,w.Stage.PENDING_CUSTODY)
        data=_wire(req)
        cols=("scope_slot","revision")+_INITIAL_COLUMNS
        self.c.execute("INSERT INTO "+RECEIPT_TABLE+" ("+",".join(cols)+") VALUES ("+
                       ",".join(["%s"]*len(cols))+") RETURNING id",
                       ["SYNTHETIC_B_V1",0]+[data[k] for k in _INITIAL_COLUMNS])
        row=self.c.fetchone()
        _need(type(row) is tuple and len(row)==1 and type(row[0]) is int and row[0]>0)
        self._audit(row[0],"PENDING_COMMITTED",req.request_ref,actor_ref)
        actual=self._read(req.operation)
        _need(actual[0]==row[0] and actual[1]==0 and actual[2]==req)
        return req

    def record_terminal_commit_audit(self,expected,evidence_ref):
        _need(self.kind=='finality')
        w._check_state(expected,w.Stage.TERMINAL_DISPATCHED)
        row_id,rev,stored,proof=self._read(expected.operation,lock=True)
        _need(stored==expected and proof is None)
        audit_id=self._audit(row_id,'TERMINAL_COMMIT_AUDITED',evidence_ref)
        self.c.execute('SELECT receipt_id,event,evidence_ref FROM '+AUDIT_TABLE+
                       ' WHERE id=%s',[audit_id])
        _need(self.c.fetchone()==(row_id,'TERMINAL_COMMIT_AUDITED',UUID(_uuid(evidence_ref))))
        return audit_id,evidence_ref

    def cas(self,old,new,*,proof=None,independent_event_ref=None,actor_ref=None):
        edge=(old.stage,new.stage)
        _need((self.kind=="request" and edge in _REQUEST_EDGES) or
              (self.kind=="finality" and edge in _FINALITY_EDGES))
        w._check_state(old,old.stage);w._check_state(new,new.stage)
        row_id,rev,stored,stored_proof=self._read(old.operation,lock=True)
        _need(stored==old and stored_proof is None)
        before,after=_wire(old),_wire(new)
        _need(all(before[k]==after[k] for k in _COLUMNS if k not in _MUTABLE))
        event,ref_name=_EVENTS[edge]
        if edge==(w.Stage.PENDING_CUSTODY,w.Stage.PENDING_LOCAL):
            _need(w.plan_custody(old,new.custody_ref,new.custody_at)==new)
        elif edge==(w.Stage.PENDING_LOCAL,w.Stage.PENDING_TERMINAL):
            _need(w.plan_local_disposition(old,new.local_disposition_ref,old.a_witness_digest,
                                           new.local_disposition_at)==new)
        elif new.stage is w.Stage.TERMINAL_DISPATCHED:
            inv=w.Inventory(old.owner_ref,old.manifest_ref,old.owner_evidence_ref,
                 w.EXPECTED_COUNTS,w.EXPECTED_ZERO_FK,old.a_witness_digest,
                 old.native_provider_evidence_ref,old.backup_restriction_ref)
            _need(w.plan_terminal_dispatch(old,inv,new.terminal_authorization_ref,
                   new.terminal_dispatch_ref,new.terminal_dispatch_at)==new)
        elif new.stage is w.Stage.REVIEW_REQUIRED:
            _need(w.plan_review_required(old)==new)
        if new.stage is w.Stage.COMPLETED:
            _need(type(proof) is w.FinalEvidence and proof.completion_record==row_id)
            _need(w.plan_completion(old,proof)==new)
            audit_ref=dict(proof.refs).get('audit_confirmed')
            self.c.execute('SELECT count(*) FROM '+AUDIT_TABLE+
                " WHERE receipt_id=%s AND event='TERMINAL_COMMIT_AUDITED' AND evidence_ref=%s",
                [row_id,UUID(_uuid(audit_ref))])
            _need(self.c.fetchone()==(1,))
            encoded=encode_proof(proof)
        else:
            _need(proof is None)
            encoded=None
        ref=getattr(new,ref_name) if ref_name else independent_event_ref
        _uuid(ref)
        if new.stage is w.Stage.COMPLETED:
            _need(ref==dict(proof.refs)['completion_record'])
        cols=_EDGE_COLUMNS[edge]
        _need(all(before[k]==after[k] for k in _COLUMNS if k not in cols))
        completed=new.stage is w.Stage.COMPLETED
        args=[after[k] for k in cols]+([encoded] if completed else [])
        self.c.execute("UPDATE "+RECEIPT_TABLE+" SET "+
            ",".join(k+"=%s" for k in cols)+(",final_proof=%s::jsonb" if completed else "")+",revision=revision+1"+
            " WHERE id=%s AND revision=%s AND stage=%s RETURNING revision",
            args+[row_id,rev,old.stage.value])
        _need(self.c.fetchone()==(rev+1,))
        self._audit(row_id,event,ref,actor_ref)
        actual=self._read(old.operation)
        _need(actual[0]==row_id and actual[1]==rev+1 and actual[2]==new and actual[3]==proof)
        return new
