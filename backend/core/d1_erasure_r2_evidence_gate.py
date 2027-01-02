"""R2 signed durable evidence gate, source-only.
Verifies exact referenced signed kind/op/outcome. No signing, no deletion;
actual issuer must obtain independently verified observation, never client claims.
"""
import json
import os
from dataclasses import asdict,replace
from datetime import datetime,timedelta
from uuid import UUID,uuid5
from hashlib import sha256

from . import d1_erasure_r2_workflow as w
from . import d1_erasure_r2_evidence as ev
from . import d1_erasure_r2_evidence_ledger as led
from .d1_erasure_review_contract import ErasureContractRefused,_uuid,_clock,_hex64

GATE_BOUND=True

FINAL_KIND={
 "owner":"OWNER_SCOPE","durable_request":"DURABLE_REQUEST",
 "cleanup_confirmed":"CLEANUP_CONFIRMED","external_outcome":"NATIVE_PROVIDER",
 "local_commit":"LOCAL_COMMIT","completion_record":"COMPLETION_RECORD",
 "audit_confirmed":"AUDIT_CONFIRMED","session_invalidated":"SESSION_INVALIDATED",
 "vault_disposition":"LOCAL_B_DISPOSITION",
}

def _need(ok):
    if ok is not True: raise ErasureContractRefused("ERASURE_R2_EVIDENCE_GATE_REFUSED")

# Exact synthetic B-only successor of the historical A39 anchor. The
# historical receipt stays immutable. No fallback on this operation.
A_SUCCESSOR_OPERATION_SHA="c37ea6061e784e02cceca2f4b668dfa92b2583cb82aa0134aa457ab267fc35ac"
A_SUCCESSOR_PIN_SHA="c65c83565e1c50df6725b43daa9d382060840176f2983095f3b092357cafc8a1"
A_SUCCESSOR_ENV="IAMINA_D1_REVIEW_A_SUCCESSOR_PIN"

def _is_successor_operation(req):
    return sha256(_uuid(req.operation).encode("ascii")).hexdigest()==A_SUCCESSOR_OPERATION_SHA

def _private_successor_pin():
    raw=os.environ.get(A_SUCCESSOR_ENV)
    _need(type(raw) is str and 1<=len(raw)<=10000)
    _need(sha256(raw.encode("utf-8")).hexdigest()==A_SUCCESSOR_PIN_SHA)
    try:return json.loads(raw)
    except (ValueError,TypeError):raise ErasureContractRefused("ERASURE_R2_EVIDENCE_GATE_REFUSED") from None
_A_RELATIONS=("auth_user","auth_user_groups","auth_user_user_permissions","core_accountrightsoperation","core_aiconsentreceipt","core_aimediaconsentgrant","core_auditlog","core_basepatientprofile","core_d1accountbirth","core_d1productinitialconsumption","core_d1provisionoperation","core_d1sessionchallenge","core_d1vaultinventory","core_d1webauthnceremony","core_d1webauthncredential","core_d2notification","core_d2notificationpreference","core_d2proactiveemissionreceipt","core_d3featureintent","core_patientlocalepreference","core_patientmodule","diabetes_aftervisitanchor","diabetes_aftervisitfactrecord","diabetes_aichatmessage","diabetes_aisummary","diabetes_auditlog","diabetes_cgmconnection","diabetes_cgmreadingrecord","diabetes_cgmsensorsession","diabetes_clinicalobservationstate","diabetes_companionreviewanchor","diabetes_companionreviewobservationsnapshot","diabetes_demofeedback","diabetes_iaminadeepmemorysnapshot","diabetes_iaminamemorysnapshot","diabetes_labreport","diabetes_logentry","diabetes_patientprofile","diabetes_proactiveinsightstate",)
_A_CLINICAL_PREFIX="diabetes_"
_A_CLINICAL_CORE=frozenset(("core_basepatientprofile","core_aiconsentreceipt",
    "core_aimediaconsentgrant","core_patientmodule","core_patientlocalepreference"))

def _canonical_json(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")

def _successor_pin(req):
    if not _is_successor_operation(req):return None
    pin=_private_successor_pin()
    _need(type(pin) is dict and set(pin)=={"reference","source_digest","payload_digest","manifest","expires_at"})
    manifest=pin["manifest"]
    _need(type(manifest) is dict and set(manifest)=={"domain","mode","operation","request_ref","historical_digest",
        "full39","clinical23","relations","local_b_ref","local_a_ref","local_b_payload","local_a_payload",
        "local_b_source","local_a_source","observed_at"})
    _need(manifest["domain"]=="IAMINA_D1_R2_A_PREWORKER_SUCCESSOR_V1" and
          manifest["mode"]=="HISTORICAL_DRIFT_NOT_DISAGGREGATED" and
          manifest["operation"]==req.operation and manifest["request_ref"]==req.request_ref and
          manifest["historical_digest"]==req.a_witness_digest and
          manifest["local_b_ref"]==req.local_disposition_ref)
    for k in ("historical_digest","full39","clinical23","local_b_payload","local_a_payload","local_b_source","local_a_source"):
        _hex64(manifest[k])
    for k in ("local_b_ref","local_a_ref"):_uuid(manifest[k])
    _uuid(pin["reference"]);_hex64(pin["source_digest"]);_hex64(pin["payload_digest"])
    receipt_refs={req.operation,req.request_ref,req.manifest_ref,req.owner_evidence_ref,
        req.native_provider_evidence_ref,req.backup_restriction_ref,req.custody_ref,
        req.local_disposition_ref,req.terminal_authorization_ref,req.terminal_dispatch_ref}
    _need(pin["reference"] not in receipt_refs and manifest["local_a_ref"] not in receipt_refs and
          pin["reference"]!=manifest["local_a_ref"] and manifest["local_b_ref"] not in
          {req.operation,req.request_ref,req.manifest_ref,req.owner_evidence_ref,req.native_provider_evidence_ref,
           req.backup_restriction_ref,req.custody_ref,req.terminal_authorization_ref,req.terminal_dispatch_ref} and
          all(manifest[k]!="0"*64 for k in ("historical_digest","full39","clinical23","local_b_payload","local_a_payload","local_b_source","local_a_source")))
    rows=manifest["relations"]
    _need(type(rows) is list and len(rows)==39)
    for row in rows:
        _need(type(row) is list and len(row)==3 and type(row[0]) is str and
              type(row[1]) is int and row[1]>=0)
        _hex64(row[2])
    _need(tuple(r[0] for r in rows)==_A_RELATIONS)
    clinical=[r for r in rows if r[0].startswith(_A_CLINICAL_PREFIX) or r[0] in _A_CLINICAL_CORE]
    _need(len(clinical)==23)
    # PostgreSQL jsonb array text style: exact commas+spaces; elements
    # only ASCII relation names, integers and 64-hex digests.
    _need(sha256(json.dumps(rows,ensure_ascii=True).encode("ascii")).hexdigest()==manifest["full39"])
    _need(sha256(json.dumps(clinical,ensure_ascii=True).encode("ascii")).hexdigest()==manifest["clinical23"])
    _need(sha256(_canonical_json(manifest)).hexdigest()==pin["source_digest"])
    payload={"version":1,"reference":pin["reference"],"operation":req.operation,
        "owner_reference":w.B_REFERENCE,"scope":w.SCOPE,"policy":w.POLICY,
        "kind":"A_PREWORKER_SUCCESSOR","outcome":"VERIFIED","source_digest":pin["source_digest"],
        "observed_at":manifest["observed_at"],"expires_at":pin["expires_at"]}
    _need(sha256(ev.canonical_payload(payload)).hexdigest()==pin["payload_digest"])
    _need(req.local_disposition_at is not None and req.requested_at<=req.local_disposition_at<=
          ev._utc_text(manifest["observed_at"])<ev._utc_text(pin["expires_at"])<=req.expires_at)
    return pin

def a_successor_binding(req):
    pin=_successor_pin(req)
    if pin is None:return None
    return {"reference":pin["reference"],"source_digest":pin["source_digest"],
            "payload_digest":pin["payload_digest"]}

def _a_verify_signed_row(ledger,req,reference,kind,source,payload_digest,now):
    row=ledger.read_signed_row(reference,req.operation,kind,_clock(now))
    actual,digest,observed_source,outcome=led.decode_row(row,ledger.public_key,req.operation,kind,_clock(now),ev.verify_bound)
    _need(actual==reference and digest==payload_digest and observed_source==source and outcome==ev.KINDS[kind])
    observed=led._utc(row[6])
    _need(req.requested_at<=observed<req.expires_at and observed<=_clock(now))
    return observed

def require_a_successor(ledger,req,now):
    pin=_successor_pin(req)
    if pin is None:return None
    m=pin["manifest"]
    b_at=_a_verify_signed_row(ledger,req,m["local_b_ref"],"LOCAL_B_DISPOSITION",m["local_b_source"],m["local_b_payload"],now)
    a_at=_a_verify_signed_row(ledger,req,m["local_a_ref"],"LOCAL_A_UNCHANGED",m["local_a_source"],m["local_a_payload"],now)
    observed=_a_verify_signed_row(ledger,req,pin["reference"],"A_PREWORKER_SUCCESSOR",pin["source_digest"],pin["payload_digest"],now)
    _need(b_at<=a_at<=req.local_disposition_at<=observed and observed==ev._utc_text(m["observed_at"]))
    return observed

def _successor_state_value(value):
    if type(value) is datetime:return _clock(value).isoformat()
    if type(value) is w.Stage:return value.value
    if type(value) is dict:return {k:_successor_state_value(v) for k,v in value.items()}
    if type(value) in (tuple,list):return [_successor_state_value(v) for v in value]
    _need(value is None or type(value) in (str,int))
    return value

# Additional immutable B inventory/backup successor; historical inventory and
# receipt remain unchanged. Exact current counts are enforced only at worker.
B_SUCCESSOR_PIN_SHA="1642153bfb090c9f81be59b93243c6684a2e404e504f8930a98f02c66a1ea5b4"
B_SUCCESSOR_ENV="IAMINA_D1_REVIEW_B_INVENTORY_SUCCESSOR_PIN"

def _private_b_successor_pin():
    raw=os.environ.get(B_SUCCESSOR_ENV)
    _need(type(raw) is str and 1<=len(raw)<=10000)
    _need(sha256(raw.encode("utf-8")).hexdigest()==B_SUCCESSOR_PIN_SHA)
    try:return json.loads(raw)
    except (ValueError,TypeError):raise ErasureContractRefused("ERASURE_R2_EVIDENCE_GATE_REFUSED") from None
def _b_successor_pin(req,inv):
    if not _is_successor_operation(req):return None
    pin=_private_b_successor_pin()
    _need(type(pin) is dict and set(pin)=={"reference","source_digest","payload_digest","manifest","expires_at"})
    m=pin["manifest"]
    _need(type(m) is dict and set(m)=={"domain","operation","request_ref","inventory_ref","inventory_source","inventory_payload",
        "backup_ref","backup_source","backup_payload","a_successor_ref","a_successor_payload","full39","relations",
        "audit_additions","recovery_branches","pitr_seconds","retained_no_restore","observed_at"})
    _need(m["domain"]=="IAMINA_D1_R2_B_PREWORKER_INVENTORY_SUCCESSOR_V1" and
          m["operation"]==req.operation and m["request_ref"]==req.request_ref and
          m["inventory_ref"]==req.manifest_ref and m["backup_ref"]==req.backup_restriction_ref and
          m["inventory_source"]==inventory_source_digest(inv))
    a=_successor_pin(req)
    _need(m["a_successor_ref"]==a["reference"] and m["a_successor_payload"]==a["payload_digest"])
    _uuid(pin["reference"])
    _need(pin["reference"] not in {req.operation,req.request_ref,req.manifest_ref,req.backup_restriction_ref,
        req.owner_evidence_ref,req.native_provider_evidence_ref,req.custody_ref,req.local_disposition_ref,
        req.terminal_authorization_ref,req.terminal_dispatch_ref,a["reference"],a["manifest"]["local_a_ref"]})
    for k in ("inventory_source","inventory_payload","backup_source","backup_payload","full39"):_hex64(m[k])
    _hex64(pin["source_digest"]);_hex64(pin["payload_digest"])
    rows=m["relations"];_need(type(rows) is list and len(rows)==39)
    for row in rows:
        _need(type(row) is list and len(row)==3 and type(row[0]) is str and type(row[1]) is int and row[1]>=0)
        _hex64(row[2])
    _need(tuple(r[0] for r in rows)==_A_RELATIONS)
    current={r[0]:r[1] for r in rows if r[1]}
    expected=dict(w.EXPECTED_COUNTS);_need(expected["core_auditlog"]==5)
    expected["core_auditlog"]=8
    _need(current==expected and len([r for r in rows if not r[1]])==32)
    _need(sha256(json.dumps(rows,ensure_ascii=True).encode("ascii")).hexdigest()==m["full39"])
    adds=m["audit_additions"]
    _need(type(adds) is list and len(adds)==3)
    for row in adds:
        _need(type(row) is list and len(row)==3 and row[1:]==["view","D1ProtectedAccountRights"])
        ev._utc_text(row[0])
    _need(len({row[0] for row in adds})==3 and [row[0] for row in adds]==sorted(row[0] for row in adds))
    _need(all(ev._utc_text(row[0])<=ev._utc_text(m["observed_at"]) for row in adds))
    branches=m["recovery_branches"]
    _need(type(branches) is list and len(branches)==4 and len(set(branches))==4 and branches==sorted(branches)
          and all(type(x) is str and x.startswith("br-") for x in branches))
    _need(m["pitr_seconds"]==21600 and m["retained_no_restore"]=="ENDPOINTLESS_RESTRICTED_NO_AUTOMATIC_RESTORE_NO_PHYSICAL_PURGE_CLAIM")
    _need(sha256(_canonical_json(m)).hexdigest()==pin["source_digest"])
    payload={"version":1,"reference":pin["reference"],"operation":req.operation,"owner_reference":w.B_REFERENCE,
        "scope":w.SCOPE,"policy":w.POLICY,"kind":"B_PREWORKER_INVENTORY_SUCCESSOR","outcome":"VERIFIED",
        "source_digest":pin["source_digest"],"observed_at":m["observed_at"],"expires_at":pin["expires_at"]}
    _need(sha256(ev.canonical_payload(payload)).hexdigest()==pin["payload_digest"])
    _need(ev._utc_text(a["manifest"]["observed_at"])<=ev._utc_text(m["observed_at"])<
          ev._utc_text(pin["expires_at"])<=req.expires_at)
    return pin

def b_successor_binding(req,inv):
    p=_b_successor_pin(req,inv)
    if p is None:return None
    return {"reference":p["reference"],"source_digest":p["source_digest"],"payload_digest":p["payload_digest"]}

def _b_verify_historical(ledger,req,reference,kind,source,payload_digest,now):
    row=ledger.read_signed_row(reference,req.operation,kind,_clock(now))
    actual,digest,observed_source,outcome=led.decode_row(row,ledger.public_key,req.operation,kind,_clock(now),ev.verify_bound)
    _need(actual==reference and digest==payload_digest and observed_source==source and outcome==ev.KINDS[kind])
    observed=led._utc(row[6])
    _need(observed<=req.requested_at and observed<=_clock(now))
    return observed

def require_b_successor(ledger,req,inv,now):
    p=_b_successor_pin(req,inv)
    if p is None:return None
    m=p["manifest"]
    inv_at=_b_verify_historical(ledger,req,m["inventory_ref"],"INVENTORY_37",m["inventory_source"],m["inventory_payload"],now)
    backup_at=_b_verify_historical(ledger,req,m["backup_ref"],"BACKUP_RESTRICTION",m["backup_source"],m["backup_payload"],now)
    at=_a_verify_signed_row(ledger,req,p["reference"],"B_PREWORKER_INVENTORY_SUCCESSOR",p["source_digest"],p["payload_digest"],now)
    _need(inv_at<=req.requested_at and backup_at<=req.requested_at and req.local_disposition_at<=at
          and at==ev._utc_text(m["observed_at"]))
    return at

def successor_state_digest(domain,req,inv,revision):
    _need((domain,revision,req.stage) in (("IAMINA_D1_R2_TERMINAL_GO_V1",2,w.Stage.PENDING_TERMINAL),
        ("IAMINA_D1_R2_DISPATCH_RESERVATION_V1",3,w.Stage.TERMINAL_DISPATCHED)))
    w._check_state(req,req.stage)
    binding=a_successor_binding(req);_need(binding is not None)
    w._check_inventory(inv)
    _need((inv.owner_ref,inv.manifest_ref,inv.owner_evidence_ref,inv.native_provider_evidence_ref,
          inv.backup_restriction_ref,inv.a_witness_digest)==(req.owner_ref,req.manifest_ref,req.owner_evidence_ref,
          req.native_provider_evidence_ref,req.backup_restriction_ref,req.a_witness_digest))
    return sha256(_canonical_json({"domain":domain,"revision":revision,
      "request":_successor_state_value(asdict(req)),"manifest":_successor_state_value(asdict(inv)),
      "a_successor":binding,"b_inventory_successor":b_successor_binding(req,inv)})).hexdigest()

def a_unchanged_source_digest(req,reference,closure_ref,anchor,observed_at,row_id,*,
        pre_full39,post_full39,pre_clinical23,post_clinical23):
    pin=_successor_pin(req);_need(pin is not None)
    m=pin["manifest"];_uuid(reference);_uuid(closure_ref);_hex64(anchor)
    _need(pre_full39==post_full39==m["full39"] and pre_clinical23==post_clinical23==m["clinical23"])
    at=_clock(observed_at);_need(req.terminal_dispatch_at<=at<req.expires_at and type(row_id) is int and row_id>0)
    # Issuer may sign only after independent direct A39 and clinical23
    # rereads immediately before worker and after worker closure match
    # these exact pinned values. Runtime validates the signed composite.
    obj={"domain":"IAMINA_D1_R2_A_UNCHANGED_COMPOSITE_V1","operation":req.operation,
      "receipt_id":row_id,"historical_digest":req.a_witness_digest,
      "successor":a_successor_binding(req),"dispatch_ref":req.terminal_dispatch_ref,
      "authorization_ref":req.terminal_authorization_ref,"closure_ref":closure_ref,
      "worker_observation_digest":anchor,"reference":reference,"observed_at":at.isoformat(),
      "pre_observed_at":m["observed_at"],"pre_full39":pre_full39,"post_full39":post_full39,
      "pre_clinical23":pre_clinical23,"post_clinical23":post_clinical23}
    return sha256(_canonical_json(obj)).hexdigest()

def inventory_source_digest(inv):
    w._check_inventory(inv)
    obj={"scope":w.SCOPE,"policy":w.POLICY,"owner":inv.owner_ref,
         "counts":inv.counts,"zero_fk":inv.zero_fk,"a_witness_digest":inv.a_witness_digest,
         "owner_evidence_ref":inv.owner_evidence_ref,
         "native_provider_evidence_ref":inv.native_provider_evidence_ref,
         "backup_restriction_ref":inv.backup_restriction_ref}
    return sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")).hexdigest()

def _verify(ledger,reference,operation,kind,now):
    ref,digest,source,outcome=ledger.read_verified(_uuid(reference),_uuid(operation),kind,_clock(now))
    _need(ref==reference and outcome==ev.KINDS[kind])
    _hex64(digest);_hex64(source)
    return source

def verify_inventory_plan(ledger,inv,operation,now):
    """Pure composition; real ledger verifies cryptographic signatures."""
    w._check_inventory(inv)
    _verify(ledger,inv.owner_evidence_ref,operation,"OWNER_SCOPE",now)
    _verify(ledger,inv.native_provider_evidence_ref,operation,"NATIVE_PROVIDER",now)
    _verify(ledger,inv.backup_restriction_ref,operation,"BACKUP_RESTRICTION",now)
    digest=_verify(ledger,inv.manifest_ref,operation,"INVENTORY_37",now)
    _need(digest==inventory_source_digest(inv))
    return inv

# One canonical domain for terminal component attestations. LOCAL_COMMIT's
# signed source_digest is the independently observed worker observation digest;
# that worker digest already covers actual operation, dispatch and counts.
# This gate does not create evidence or infer truth from an unobserved label.
TERMINAL_BOUND_KINDS=frozenset((
    "AUDIT_CONFIRMED","COMPLETION_RECORD","SESSION_INVALIDATED",
    "CLEANUP_CONFIRMED","WORKER_CLOSURE","B_ACTIVE_ABSENT"))
TERMINAL_DOMAIN="IAMINA_D1_R2_TERMINAL_COMPONENT_V2"

def terminal_component_source_digest(req,kind,reference,observation_digest,observed_at,completion_record):
    """Issuer computes this only after the actual named observation is verified.

    Bind the signed component to the committed worker-observation anchor and
    exact operation/dispatch/receipt, not a reusable digest from another test.
    """
    w._check_state(req,w.Stage.TERMINAL_DISPATCHED)
    _need(type(kind) is str and kind in TERMINAL_BOUND_KINDS)
    _uuid(reference);_hex64(observation_digest)
    _need(observation_digest!="0"*64 and type(completion_record) is int and completion_record>0)
    at=_clock(observed_at)
    _need(req.terminal_dispatch_at<=at<req.expires_at)
    obj={"domain":TERMINAL_DOMAIN,"scope":w.SCOPE,"policy":w.POLICY,
         "operation":req.operation,"dispatch_ref":req.terminal_dispatch_ref,
         "authorization_ref":req.terminal_authorization_ref,"manifest_ref":req.manifest_ref,
         "worker_observation_digest":observation_digest,"reference":reference,
         "kind":kind,"observed_at":at.isoformat(),"receipt_id":completion_record}
    return sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")).hexdigest()

def _signed_attestation(ledger,req,reference,kind,now):
    """Return source digest and timestamp from the same cryptographically verified row.

    Reverify the immutable signed envelope and its exact DB timestamp. Do not
    accept a caller-supplied timestamp or a separate unverified lookup.
    """
    ref=_uuid(reference);_need(kind in ev.KINDS)
    row=ledger.read_signed_row(ref,req.operation,kind,_clock(now))
    actual,digest,source,outcome=led.decode_row(row,ledger.public_key,req.operation,kind,_clock(now),ev.verify_bound)
    _need(actual==ref and outcome==ev.KINDS[kind])
    _hex64(digest);_hex64(source)
    observed=led._utc(row[6])
    _need(req.requested_at<=observed<req.expires_at and observed<=_clock(now))
    return source,observed

def _terminal_attestation(ledger,req,reference,kind,now):
    source,observed=_signed_attestation(ledger,req,reference,kind,now)
    _need(req.terminal_dispatch_at<=observed)
    return source,observed

def continuation_required(req):
    return _is_successor_operation(req)

def continuation_reference(req):
    w._check_state(req,w.Stage.TERMINAL_DISPATCHED)
    _need(continuation_required(req))
    return str(uuid5(UUID(_uuid(req.terminal_dispatch_ref)), "IAMINA_D1_R2_TERMINAL_CONTINUATION_V1"))

def continuation_source_digest(req,inv,go_digest):
    _need(continuation_required(req))
    state=successor_state_digest("IAMINA_D1_R2_DISPATCH_RESERVATION_V1",req,inv,3)
    obj={"domain":"IAMINA_D1_R2_TERMINAL_CONTINUATION_V1",
         "operation":req.operation,"scope":w.SCOPE,"policy":w.POLICY,"revision":3,
         "dispatch_ref":req.terminal_dispatch_ref,"terminal_dispatch_at":req.terminal_dispatch_at.isoformat(),
         "old_go_ref":req.terminal_authorization_ref,"old_go_payload_digest":_hex64(go_digest),
         "dispatch_state_digest":state,"continuation_ref":continuation_reference(req)}
    return sha256(_canonical_json(obj)).hexdigest()

def verify_continuation_row(req,inv,go_row,reservation_at,row,public_key,now):
    """Historical GO is only proof at immutable dispatch; continuation is present authority."""
    _need(continuation_required(req))
    w._check_state(req,w.Stage.TERMINAL_DISPATCHED)
    now=_clock(now)
    dispatch_at=_clock(req.terminal_dispatch_at)
    pending=replace(req,stage=w.Stage.PENDING_TERMINAL,terminal_authorization_ref=None,
                    terminal_dispatch_ref=None,terminal_dispatch_at=None)
    old=led.decode_row(go_row,public_key,req.operation,"TERMINAL_GO",dispatch_at,ev.verify_bound)
    _need(old[0]==req.terminal_authorization_ref and old[2]==successor_state_digest("IAMINA_D1_R2_TERMINAL_GO_V1",pending,inv,2)
          and old[3]==ev.KINDS["TERMINAL_GO"])
    result=led.decode_row(row,public_key,req.operation,"TERMINAL_CONTINUATION",now,ev.verify_bound)
    observed=led._utc(row[6])
    expires=led._utc(row[7])
    _need(result[0]==continuation_reference(req) and result[2]==continuation_source_digest(req,inv,old[1]) and
          result[3]==ev.KINDS["TERMINAL_CONTINUATION"] and
          req.local_disposition_at<=led._utc(go_row[6])<=dispatch_at<=_clock(reservation_at)<=observed and
          led._utc(go_row[7])<=observed<=now<expires<=observed+timedelta(minutes=30) and
          expires<=req.expires_at)
    return observed

def continuation_successor_reference(req):
    w._check_state(req,w.Stage.TERMINAL_DISPATCHED)
    _need(continuation_required(req))
    return str(uuid5(UUID(_uuid(req.terminal_dispatch_ref)), "IAMINA_D1_R2_TERMINAL_CONTINUATION_SUCCESSOR_V1"))

def _row_signature(row):
    sig=bytes(row[4]) if type(row[4]) is memoryview else row[4]
    _need(type(sig) is bytes and len(sig)==64)
    return sig

def read_continuation_predecessor(ledger,req):
    # Exact original reference only. Read historical clock from that immutable
    # candidate then verify it cryptographically against signed payload.
    _need(type(ledger) is led.EvidenceLedger and ledger.role in ("iamina_d1_erase_finality_b_v1","iamina_d1_erase_status_v1"))
    ledger.c.execute("SELECT "+",".join(led.FIELDS)+" FROM "+led.TABLE+
        " WHERE scope_slot='SYNTHETIC_B_V1' AND reference=%s AND operation=%s AND kind=%s",
        [UUID(continuation_reference(req)),UUID(req.operation),"TERMINAL_CONTINUATION"])
    row=ledger.c.fetchone()
    _need(type(row) is tuple and len(row)==len(led.FIELDS) and ledger.c.fetchone() is None)
    led.decode_row(row,ledger.public_key,req.operation,"TERMINAL_CONTINUATION",led._utc(row[6]),ev.verify_bound)
    return row

def continuation_successor_source_digest(req,inv,go_digest,predecessor):
    a=a_successor_binding(req);b=b_successor_binding(req,inv)
    _need(type(a) is dict and type(b) is dict)
    obj={"domain":"IAMINA_D1_R2_TERMINAL_CONTINUATION_SUCCESSOR_V1",
         "initial_source":continuation_source_digest(req,inv,go_digest),
         "predecessor_ref":str(predecessor[0]),"predecessor_payload":_hex64(predecessor[5]),
         "predecessor_signature_sha":sha256(_row_signature(predecessor)).hexdigest(),
         "predecessor_observed":led._utc(predecessor[6]).isoformat(),
         "predecessor_expires":led._utc(predecessor[7]).isoformat(),
         "a_binding":a,"b_binding":b,"successor_ref":continuation_successor_reference(req)}
    return sha256(_canonical_json(obj)).hexdigest()

def verify_continuation_successor_row(req,inv,go_row,reservation_at,predecessor,row,public_key,now,*,max_expiry):
    _need(continuation_required(req))
    now=_clock(now)
    # Expired predecessor does not confer current authority.
    verify_continuation_row(req,inv,go_row,reservation_at,predecessor,public_key,led._utc(predecessor[6]))
    result=led.decode_row(row,public_key,req.operation,"TERMINAL_CONTINUATION_SUCCESSOR",now,ev.verify_bound)
    observed=led._utc(row[6]);expires=led._utc(row[7])
    _need(result[0]==continuation_successor_reference(req) and result[0]!=str(predecessor[0])
          and result[2]==continuation_successor_source_digest(req,inv,go_row[5],predecessor)
          and result[3]==ev.KINDS["TERMINAL_CONTINUATION_SUCCESSOR"]
          and led._utc(predecessor[7])<=observed<=now<expires<=observed+timedelta(minutes=30)
          and expires<=min(req.expires_at,_clock(max_expiry)))
    return observed

def _continuation_expiry_limit(ledger,req,inv,proof_clock):
    # Exact signed and still-current prerequisite rows; historical GO and old
    # continuation excluded, but no new expiry is granted to those proofs.
    a=_successor_pin(req);b=_b_successor_pin(req,inv)
    refs=((req.owner_evidence_ref,"OWNER_SCOPE"),(req.native_provider_evidence_ref,"NATIVE_PROVIDER"),
          (req.backup_restriction_ref,"BACKUP_RESTRICTION"),(req.manifest_ref,"INVENTORY_37"),
          (req.request_ref,"DURABLE_REQUEST"),(req.custody_ref,"STATUS_POSSESSION"),
          (req.local_disposition_ref,"LOCAL_B_DISPOSITION"),(a["manifest"]["local_a_ref"],"LOCAL_A_UNCHANGED"),
          (a["reference"],"A_PREWORKER_SUCCESSOR"),(b["reference"],"B_PREWORKER_INVENTORY_SUCCESSOR"),
          (req.terminal_dispatch_ref,"DISPATCH_RESERVATION"))
    return min([req.expires_at]+[led._utc(ledger.read_signed_row(ref,req.operation,kind,proof_clock)[7]) for ref,kind in refs])

MARKER_FIELDS=frozenset(("receipt_id","operation","dispatch_ref","old_go_ref","continuation_ref",
    "continuation_source_digest","continuation_payload_digest","continuation_signature_digest",
    "continuation_expires_at","xid","revision","phase","prepared_at","authorized_at",
    "worker_observation_digest","retention_until"))

def _marker_time(value):
    _need(type(value) is str)
    try:at=datetime.fromisoformat(value)
    except ValueError:raise ErasureContractRefused("ERASURE_R2_EVIDENCE_GATE_REFUSED") from None
    _need(at.utcoffset()==timedelta(0))
    return _clock(at)

def marker_source_digest(marker):
    _need(type(marker) is dict and set(marker)==MARKER_FIELDS)
    return sha256(b"IAMINA_D1_R2_ATOMIC_WORKER_MARKER_V1\x00"+_canonical_json(marker)).hexdigest()

def _verified_commit_marker(ledger,req,anchor,observed_at,now,row_id):
    # No direct marker grant. The reviewed exclusive FINALITY window installs
    # one exact read-only SECURITY DEFINER function bound to this receipt.
    _need(type(ledger) is led.EvidenceLedger and ledger.role in ("iamina_d1_erase_finality_b_v1","iamina_d1_erase_status_v1")
          and continuation_required(req) and type(row_id) is int and row_id>0)
    if ledger.role=="iamina_d1_erase_status_v1":
        ledger.c.execute("SELECT public.d1_r2_read_completed_status_marker_v1()")
    else:
        ledger.c.execute("SELECT public.d1_r2_read_worker_commit_marker_v1()")
    row=ledger.c.fetchone();_need(type(row) is tuple and len(row)==1 and ledger.c.fetchone() is None)
    marker=row[0]
    if type(marker) is str:
        marker=json.loads(marker)
    _need(type(marker) is dict and set(marker)==MARKER_FIELDS and marker_source_digest(marker)==_hex64(anchor))
    _need(type(marker["receipt_id"]) is int and marker["receipt_id"]==row_id and
          type(marker["revision"]) is int and marker["revision"]==3 and marker["phase"]=="FINALIZED" and
          marker["operation"]==req.operation and marker["dispatch_ref"]==req.terminal_dispatch_ref and
          marker["old_go_ref"]==req.terminal_authorization_ref and marker["continuation_ref"] in (continuation_reference(req),continuation_successor_reference(req)))
    xid=marker["xid"]
    _need(type(xid) is str and xid.isascii() and xid.isdecimal() and 1<=len(xid)<=20 and 0<int(xid)<2**64)
    for k in ("continuation_source_digest","continuation_payload_digest","continuation_signature_digest","worker_observation_digest"):
        _need(_hex64(marker[k])!="0"*64)
    prepared=_marker_time(marker["prepared_at"]);authorized=_marker_time(marker["authorized_at"])
    expires=_marker_time(marker["continuation_expires_at"]);retention=_marker_time(marker["retention_until"])
    _need(req.terminal_dispatch_at<=prepared<=authorized<expires and authorized<=_clock(observed_at)<=_clock(now)<retention
          and authorized<req.expires_at and retention==authorized+timedelta(hours=720))
    return marker,authorized

def verify_terminal_dispatch_chronology(ledger,req,commit_at,now,*,marker=None,marker_authorized_at=None):
    """Shared by finality and operator pre-audit after signed LOCAL_COMMIT read.

    GO is evidence before durable dispatch, reservation evidence is observed
    only after dispatch committed and before actual worker commit observation.
    """
    w._check_state(req,w.Stage.TERMINAL_DISPATCHED)
    commit_at=_clock(commit_at)
    _need(req.terminal_dispatch_at<=commit_at<req.expires_at and commit_at<=_clock(now))
    if continuation_required(req):
        _need(type(marker) is dict and marker_authorized_at is not None and _clock(marker_authorized_at)<=commit_at)
        proof_clock=_clock(marker_authorized_at)
    else:
        _need(marker is None and marker_authorized_at is None);proof_clock=now
    historical_clock=req.terminal_dispatch_at if continuation_required(req) else now
    go_source,go_at=_signed_attestation(ledger,req,req.terminal_authorization_ref,"TERMINAL_GO",historical_clock)
    reservation_source,reservation_at=_signed_attestation(ledger,req,req.terminal_dispatch_ref,"DISPATCH_RESERVATION",proof_clock)
    _need(req.local_disposition_at<=go_at<=req.terminal_dispatch_at<=reservation_at<commit_at)
    if _is_successor_operation(req):
        successor_at=require_a_successor(ledger,req,proof_clock)
        _need(successor_at<=go_at)
        pending=replace(req,stage=w.Stage.PENDING_TERMINAL,terminal_authorization_ref=None,
                        terminal_dispatch_ref=None,terminal_dispatch_at=None)
        inv=w.Inventory(req.owner_ref,req.manifest_ref,req.owner_evidence_ref,w.EXPECTED_COUNTS,
            w.EXPECTED_ZERO_FK,req.a_witness_digest,req.native_provider_evidence_ref,req.backup_restriction_ref)
        b_at=require_b_successor(ledger,req,inv,proof_clock)
        _need(successor_at<=b_at<=go_at)
        _need(go_source==successor_state_digest("IAMINA_D1_R2_TERMINAL_GO_V1",pending,inv,2)
              and reservation_source==successor_state_digest("IAMINA_D1_R2_DISPATCH_RESERVATION_V1",req,inv,3))
        go_row=ledger.read_signed_row(req.terminal_authorization_ref,req.operation,"TERMINAL_GO",req.terminal_dispatch_at)
        # Only an exact signed durable marker provides the historical
        # authorization clock; LOCAL_COMMIT observed_at remains actual later.
        if marker["continuation_ref"]==continuation_successor_reference(req):
            kind="TERMINAL_CONTINUATION_SUCCESSOR"
            predecessor=read_continuation_predecessor(ledger,req)
            fresh=ledger.read_signed_row(continuation_successor_reference(req),req.operation,kind,proof_clock)
            continuation_at=verify_continuation_successor_row(req,inv,go_row,reservation_at,predecessor,fresh,ledger.public_key,proof_clock,
                max_expiry=_continuation_expiry_limit(ledger,req,inv,proof_clock))
        else:
            _need(marker["continuation_ref"]==continuation_reference(req))
            kind="TERMINAL_CONTINUATION"
            fresh=ledger.read_signed_row(continuation_reference(req),req.operation,kind,proof_clock)
            continuation_at=verify_continuation_row(req,inv,go_row,reservation_at,fresh,ledger.public_key,proof_clock)
        ref,digest,source,_=led.decode_row(fresh,ledger.public_key,req.operation,kind,proof_clock,ev.verify_bound)
        sig=bytes(fresh[4]) if type(fresh[4]) is memoryview else fresh[4]
        _need(ref==marker["continuation_ref"] and digest==marker["continuation_payload_digest"] and
              source==marker["continuation_source_digest"] and type(sig) is bytes and len(sig)==64 and
              sha256(sig).hexdigest()==marker["continuation_signature_digest"] and
              led._utc(fresh[7])==_marker_time(marker["continuation_expires_at"]) and continuation_at<=proof_clock)
    return proof_clock

PRE_AUDIT_FIELDS=frozenset(("closure_ref","local_commit_ref","b_active_absent_ref",
    "a_unchanged_ref","session_invalidated_ref","cleanup_confirmed_ref","hooks_ref"))

def verify_terminal_pre_audit_plan(ledger,req,packet,row_id,now):
    """Shared signed post-worker observations, before any TERMINAL_COMMIT_AUDITED row.

    External operator independently verifies actual closure/absence/session/
    cleanup and A witness before issuing evidence; hooks and backup signatures
    retain their separate exact source-pin checks.
    """
    w._check_state(req,w.Stage.TERMINAL_DISPATCHED)
    _need(type(packet) is dict and set(packet)==PRE_AUDIT_FIELDS and type(row_id) is int and row_id>0)
    for ref in packet.values():_uuid(ref)
    _need(len(set(packet.values()))==len(PRE_AUDIT_FIELDS))
    anchor,commit_at=_terminal_attestation(ledger,req,packet["local_commit_ref"],"LOCAL_COMMIT",now)
    _need(anchor!="0"*64)
    marker,authorized=_verified_commit_marker(ledger,req,anchor,commit_at,now,row_id) if continuation_required(req) else (None,None)
    proof_clock=verify_terminal_dispatch_chronology(ledger,req,commit_at,now,marker=marker,marker_authorized_at=authorized)
    checks=(("WORKER_CLOSURE","closure_ref"),("B_ACTIVE_ABSENT","b_active_absent_ref"),
            ("SESSION_INVALIDATED","session_invalidated_ref"),("CLEANUP_CONFIRMED","cleanup_confirmed_ref"))
    times={}
    for kind,key in checks:
        ref=packet[key]
        source,at=_terminal_attestation(ledger,req,ref,kind,now)
        _need(source==terminal_component_source_digest(req,kind,ref,anchor,at,row_id))
        times[kind]=at
    closure_at=times["WORKER_CLOSURE"]
    _need(commit_at<=closure_at)
    for kind in ("B_ACTIVE_ABSENT","SESSION_INVALIDATED","CLEANUP_CONFIRMED"):
        _need(closure_at<=times[kind])
    witness,a_at=_terminal_attestation(ledger,req,packet["a_unchanged_ref"],"A_UNCHANGED",now)
    _need(closure_at<=a_at)
    if _is_successor_operation(req):
        m=_successor_pin(req)["manifest"]
        _need(witness==a_unchanged_source_digest(req,packet["a_unchanged_ref"],
              packet["closure_ref"],anchor,a_at,row_id,pre_full39=m["full39"],post_full39=m["full39"],
              pre_clinical23=m["clinical23"],post_clinical23=m["clinical23"]))
    else:_need(witness==req.a_witness_digest)
    return anchor,commit_at,max((*times.values(),a_at)),proof_clock

def _verify_terminal_observations(ledger,req,proof,now):
    refs=dict(proof.refs)
    packet={"closure_ref":proof.worker_closure_ref,"local_commit_ref":refs["local_commit"],
            "b_active_absent_ref":proof.b_active_absent_ref,"a_unchanged_ref":proof.a_unchanged_ref,
            "session_invalidated_ref":refs["session_invalidated"],"cleanup_confirmed_ref":refs["cleanup_confirmed"],
            "hooks_ref":proof.hooks_ref}
    anchor,commit_at,last_post_at,proof_clock=verify_terminal_pre_audit_plan(ledger,req,packet,proof.completion_record,now)
    _need(commit_at==_clock(proof.local_commit_at))
    times={}
    for kind,ref in (("AUDIT_CONFIRMED",refs["audit_confirmed"]),("COMPLETION_RECORD",refs["completion_record"])):
        source,at=_terminal_attestation(ledger,req,ref,kind,now)
        _need(source==terminal_component_source_digest(req,kind,ref,anchor,at,proof.completion_record))
        times[kind]=at
    _need(times["AUDIT_CONFIRMED"]==_clock(proof.audited_at)
          and times["COMPLETION_RECORD"]==_clock(proof.reread_at))
    _need(last_post_at<=times["AUDIT_CONFIRMED"]<=times["COMPLETION_RECORD"])
    return proof_clock

def verify_terminal_proof_plan(ledger,req,proof,closure_ref,now):
    """Actual issuer must sign observed facts; kind labels alone not evidence."""
    final=w.plan_completion(req,proof)
    _need(_clock(final.completed_at)<=_clock(now))
    _need(proof.worker_closure_ref==closure_ref)
    proof_clock=_verify_terminal_observations(ledger,req,proof,now)
    for part,ref in proof.refs:
        if FINAL_KIND[part] not in TERMINAL_BOUND_KINDS and part!="local_commit":
            _verify(ledger,ref,req.operation,FINAL_KIND[part],proof_clock)
    _verify(ledger,req.manifest_ref,req.operation,"INVENTORY_37",proof_clock)
    _verify(ledger,req.custody_ref,req.operation,"STATUS_POSSESSION",proof_clock)
    _verify(ledger,proof.hooks_ref,req.operation,"HOOKS_CONFIRMED",proof_clock)
    _verify(ledger,proof.backup_restriction_ref,req.operation,"BACKUP_RESTRICTION",proof_clock)
    return final

def require_inventory_gate(ledger,inv,operation,now):
    _need(GATE_BOUND is True and ev.EVIDENCE_BINDING_APPROVED is True)
    return verify_inventory_plan(ledger,inv,operation,now)

def require_terminal_gate(ledger,req,proof,closure_ref,now):
    _need(GATE_BOUND is True and ev.EVIDENCE_BINDING_APPROVED is True)
    _need(type(ledger) is led.EvidenceLedger)
    return verify_terminal_proof_plan(ledger,req,proof,closure_ref,now)

