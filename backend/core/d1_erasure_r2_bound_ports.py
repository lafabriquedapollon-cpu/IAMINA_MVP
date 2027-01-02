"""R2 actual isolated request/status adapter, source-only unmounted.

One pre-reserved synthetic B operation bound to independently signed inventory.
Request owns no identity table permissions: caller's reviewed native owner
transaction supplies actual verified owner, actor ref and account lock.
No terminal worker method is exposed to HTTP; status needs no erased identity.
"""
from datetime import timezone
from hashlib import sha256
import hmac
from uuid import uuid4
from dataclasses import replace
from . import d1_erasure_r2_workflow as w
from . import d1_erasure_r2_bound_db as db
from . import d1_erasure_r2_evidence_gate as gate
from .d1_erasure_r2_evidence_ledger import EvidenceLedger
from .d1_erasure_r2_repository import ReceiptRepository
from .d1_erasure_review_contract import ErasureContractRefused,_uuid,_hex64,_clock

PORT_APPROVED=True
PREFLIGHT_OPERATION='7266fbf7-5578-438a-81b3-215454385978'
PREFLIGHT_REFS={"manifest":"a267e6cc-9300-4fdd-a16a-4dcf153b3863","owner":"47f75b66-c06a-4347-aeaf-7a3b8ed08c34","provider":"9e83a9ea-d661-4396-b9e3-657d689bddad","backup":"d0d944af-aad3-4254-b283-8aced2624ed1"}
A_WITNESS_SHA='6ad363aa3f855a396ad8886de0c741b1759a8a946ca2ee4cee4005606cfe4a6d'
# The pre-reserved operation and four independently signed evidence refs are
# exact source-bound metadata. No client selected owner, operation or inventory.

def _need(ok):
    if ok is not True:raise ErasureContractRefused('ERASURE_R2_PORT_REFUSED')

def _owner(owner,actor):
    _need(type(owner.pk) is int and owner.pk==201 and str(owner.reference)==w.B_REFERENCE)
    _uuid(actor)

def _time(cur):
    cur.execute("SELECT clock_timestamp()")
    row=cur.fetchone();_need(type(row) is tuple and len(row)==1)
    _need(row[0].utcoffset() is not None)
    return _clock(row[0].astimezone(timezone.utc))

def _preflight():
    _need(type(PREFLIGHT_REFS) is dict and set(PREFLIGHT_REFS)=={'manifest','owner','provider','backup'})
    op=_uuid(PREFLIGHT_OPERATION)
    refs={k:_uuid(v) for k,v in PREFLIGHT_REFS.items()}
    _need(len(set(refs.values())|{op})==5)
    inv=w.Inventory(w.B_REFERENCE,refs['manifest'],refs['owner'],w.EXPECTED_COUNTS,
                    w.EXPECTED_ZERO_FK,_hex64(A_WITNESS_SHA),refs['provider'],refs['backup'])
    w._check_inventory(inv)
    return op,inv

class RequestPort:
    def __init__(self):
        self.public_key,self.key=db.runtime_keys()

    def status_digest_key(self):return self.key
    def preauthorized_operation(self,owner,actor):
        _owner(owner,actor)
        op,inv=_preflight()
        with db.opened('request') as (cur,role):
            ledger=EvidenceLedger(cur,role,self.public_key)
            gate.require_inventory_gate(ledger,inv,op,_time(cur))
        return op

    def verified_inventory(self,owner,operation):
        _need(type(owner.pk) is int and owner.pk==201 and str(owner.reference)==w.B_REFERENCE)
        op,inv=_preflight();_need(operation==op)
        with db.opened('request') as (cur,role):
            return gate.require_inventory_gate(EvidenceLedger(cur,role,self.public_key),inv,op,_time(cur))

    def begin_pending(self,owner,actor,operation,digest,inv):
        _owner(owner,actor);_hex64(digest)
        op,expected=_preflight();_need(operation==op and inv==expected)
        with db.opened('request',write=True) as (cur,role):
            now=_time(cur)
            gate.require_inventory_gate(EvidenceLedger(cur,role,self.public_key),inv,op,now)
            req=w.plan_begin(inv,op,str(uuid4()),digest,now)
            saved=ReceiptRepository(cur,'request').insert_pending(req,actor)
            _need(saved==req)
        return req

    def read_request(self,operation):
        op,_=_preflight();_need(_uuid(operation)==op)
        with db.opened('request') as (cur,role):
            return ReceiptRepository(cur,'request').read(op)

    def db_now(self):
        with db.opened('request') as (cur,_):return _time(cur)

    def retrieve_evidence(self,owner,actor,operation,kind):
        _owner(owner,actor)
        op,_=_preflight();_need(_uuid(operation)==op)
        allowed={'STATUS_POSSESSION':w.Stage.PENDING_CUSTODY,
                 'LOCAL_DEVICE_INTENT':w.Stage.PENDING_LOCAL,
                 'LOCAL_B_DISPOSITION':w.Stage.PENDING_LOCAL}
        _need(kind in allowed)
        with db.opened('request') as (cur,role):
            req=ReceiptRepository(cur,'request').read(op)
            _need(req.stage is allowed[kind])
            ledger=EvidenceLedger(cur,role,self.public_key)
            now=_time(cur)
            if kind=='LOCAL_DEVICE_INTENT':
                _need(req.requested_at<=now<req.expires_at)
                gate._verify(ledger,req.custody_ref,op,'STATUS_POSSESSION',now)
            return ledger.read_signed_envelope_kind(op,kind,now)

    def verify_status_possession(self,req,owner,actor,reference):
        _owner(owner,actor);_uuid(reference)
        op,_=_preflight();_need(req.operation==op)
        with db.opened('request') as (cur,role):
            _need(ReceiptRepository(cur,'request').read(op)==req)
            # Signed operator observation of actual capability status response.
            gate._verify(EvidenceLedger(cur,role,self.public_key),reference,op,'STATUS_POSSESSION',_time(cur))
        return reference

    def verify_local_disposition(self,req,owner,actor,reference):
        _owner(owner,actor);_uuid(reference)
        op,_=_preflight();_need(req.operation==op)
        with db.opened('request') as (cur,role):
            _need(ReceiptRepository(cur,'request').read(op)==req)
            ledger=EvidenceLedger(cur,role,self.public_key)
            gate._verify(ledger,reference,op,'LOCAL_B_DISPOSITION',_time(cur))
            gate._verify(ledger,req.custody_ref,op,'STATUS_POSSESSION',_time(cur))
            # Require separately signed actual same-device A witness; do not
            # treat a client boolean or B-only disposition as A proof.
            cur.execute("SELECT reference FROM public.core_d1_erasure_r2_evidence WHERE scope_slot='SYNTHETIC_B_V1' AND operation=%s AND kind='LOCAL_A_UNCHANGED'",[op])
            row=cur.fetchone();_need(row is not None and cur.fetchone() is None)
            gate._verify(ledger,str(row[0]),op,'LOCAL_A_UNCHANGED',_time(cur))
        return reference,req.a_witness_digest

    def cas_authenticated_request(self,owner,actor,req,expected):
        _owner(owner,actor)
        op,_=_preflight();_need(req.operation==expected.operation==op)
        with db.opened('request',write=True) as (cur,role):
            ledger=EvidenceLedger(cur,role,self.public_key);now=_time(cur)
            # Independent signature must be re-read in the same CAS transaction.
            if expected.stage is w.Stage.PENDING_LOCAL:
                gate._verify(ledger,expected.custody_ref,op,'STATUS_POSSESSION',now)
            elif expected.stage is w.Stage.PENDING_TERMINAL:
                gate._verify(ledger,expected.local_disposition_ref,op,'LOCAL_B_DISPOSITION',now)
                gate._verify(ledger,req.custody_ref,op,'STATUS_POSSESSION',now)
                cur.execute("SELECT reference FROM public.core_d1_erasure_r2_evidence WHERE scope_slot='SYNTHETIC_B_V1' AND operation=%s AND kind='LOCAL_A_UNCHANGED'",[op])
                row=cur.fetchone();_need(row is not None and cur.fetchone() is None)
                gate._verify(ledger,str(row[0]),op,'LOCAL_A_UNCHANGED',now)
            else:raise ErasureContractRefused('ERASURE_R2_PORT_REFUSED')
            saved=ReceiptRepository(cur,'request').cas(req,expected,actor_ref=actor)
            _need(saved==expected)
        return saved

class StatusPort:
    def __init__(self):
        self.public_key,self.key=db.runtime_keys()
        self.snapshot=None
        self.rate_admitted=False
        self._status_phase='RATE_TRANSPORT'
    def status_digest_key(self):return self.key

    _STATUS_PHASES=frozenset(('RATE_TRANSPORT','RATE_CONSUME','RATE_CLOSE','HEADER_DB','HEADER_READ','CLOCK_DB','CLOCK_READ','CAPABILITY','PROOF_DB','PROOF_READ','PROOF_GATE','PROJECTION','RESULT'))

    def _status_at(self,phase):
        _need(type(phase) is str and phase in self._STATUS_PHASES)
        self._status_phase=phase

    def report_status_failure(self):
        # Protected runtime diagnostic only: fixed stage, never exception/request data.
        phase=self._status_phase if type(self._status_phase) is str and self._status_phase in self._STATUS_PHASES else 'UNKNOWN'
        print('D1_R2_STATUS_FAILURE phase='+phase,flush=True)

    def verify_status_transport_and_rate(self,request):
        # Exact old OIDC, origin, TLS, no bearer/cookies; use same existing rate
        # role with a domain-separated HMAC bucket, no owner identity lookup.
        from .d1_native_review_http import _transport
        from .d1_registration_http import _consume,RATE_ALIAS
        from django.db import connections
        from .d1_erasure_r2_http import STATUS_ROUTES,STATUS
        _need(request.headers.get('Authorization') is None and request.path==STATUS
              and self.rate_admitted is False)
        ip=_transport(request,routes=STATUS_ROUTES,login=False)
        key=hmac.new(self.key,b'IAMINA_D1_R2_STATUS_RATE_V1\x00'+ip.encode('ascii'),'sha256').hexdigest()
        # Django CONN_MAX_AGE=0 closes at request_finished, not after atomic.
        # The exclusive marker reader forbids a second live protected-role session.
        rate_connection=connections[RATE_ALIAS]
        self._status_at('RATE_CONSUME')
        consumed=False
        try:
            _consume('login_ip',key,status_only=True)
            consumed=True
        finally:
            if consumed:self._status_at('RATE_CLOSE')
            rate_connection.close()
        _need(rate_connection.connection is None and not rate_connection.in_atomic_block)
        self.rate_admitted=True
        return True

    def read_status_only(self,operation):
        _need(self.rate_admitted is True and self.snapshot is None)
        op,_=_preflight();_need(_uuid(operation)==op)
        self._status_at('HEADER_DB')
        with db.opened('status') as (cur,role):
            self._status_at('HEADER_READ')
            self.snapshot=ReceiptRepository(cur,'status').read_status_header(op)
            return self.snapshot[2]

    def db_now(self):
        _need(self.rate_admitted is True)
        self._status_at('CLOCK_DB')
        with db.opened('status') as (cur,_):
            self._status_at('CLOCK_READ')
            now=_time(cur)
        self._status_at('CAPABILITY')
        return now

    def observe_status_possession(self,operation,projection):
        _need(self.rate_admitted is True and self.snapshot is not None
              and self.snapshot[2].operation==_uuid(operation)
              and projection.get('scope')==w.SCOPE
              and projection.get('status') in ('PENDING','REVIEW_REQUIRED','COMPLETED'))
        self._status_at('RESULT')
        # Finite protected runtime marker only, no token/owner/device/data.
        print('D1_R2_STATUS_POSSESSION operation_sha256='+sha256(operation.encode('ascii')).hexdigest()+' status='+projection['status'],flush=True)

    def read_verified_final_proof(self,req):
        _need(self.rate_admitted is True and self.snapshot is not None
              and self.snapshot[2]==req and req.stage is w.Stage.COMPLETED)
        row_id,rev,_=self.snapshot
        self._status_at('PROOF_DB')
        with db.opened('status') as (cur,role):
            self._status_at('PROOF_READ')
            proof=ReceiptRepository(cur,'status').read_status_proof_after_capability(row_id,rev,req)
            previous=replace(req,stage=w.Stage.TERMINAL_DISPATCHED,completed_at=None,
                             completion_proof_digest=None,receipt_retention_until=None)
            self._status_at('PROOF_GATE')
            verified=gate.require_terminal_gate(EvidenceLedger(cur,role,self.public_key),previous,
                                                proof,proof.worker_closure_ref,_time(cur))
            _need(verified==req)
        self._status_at('PROJECTION')
        return proof

def bound_port(kind):
    _need(PORT_APPROVED is True)
    if kind=='request':return RequestPort()
    if kind=='status':return StatusPort()
    # Worker entry is a separate trusted internal adapter, never HTTP.
    raise ErasureContractRefused('ERASURE_R2_PORT_REFUSED')
