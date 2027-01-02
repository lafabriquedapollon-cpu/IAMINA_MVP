"""R2 durable signed-evidence ledger, source-only. No live role or connection.

Writer cannot create a valid signature without separate operator-side signing key.
Readers reverify exact durable signature/op/kind/digest/expiry before use.
No raw clinical data, account identifier, password, token or private signing key.
"""
from uuid import UUID
from datetime import datetime,timezone
import json
from hashlib import sha256

from . import d1_erasure_r2_evidence as ev
from .d1_erasure_review_contract import ErasureContractRefused,_uuid,_clock,_hex64

LEDGER_BOUND=True
TABLE="public.core_d1_erasure_r2_evidence"
FIELDS=("reference","operation","kind","payload","signature","payload_digest","observed_at","expires_at")
WRITER="iamina_d1_erase_evidence_v1"
READERS=("iamina_d1_erase_request_b_v1","iamina_d1_erase_finality_b_v1",
         "iamina_d1_erase_status_v1")


def _need(ok):
    if ok is not True: raise ErasureContractRefused("ERASURE_EVIDENCE_LEDGER_REFUSED")

def _utc(value):
    _need(type(value) is datetime and value.utcoffset() is not None)
    return value.astimezone(timezone.utc)

def decode_row(row,public_key,operation,kind,now,verify):
    _need(type(row) is tuple and len(row)==len(FIELDS))
    ref,op,key,payload,sig,digest,observed,expires=row
    _need(type(ref) is UUID and type(op) is UUID)
    if type(payload) is str: payload=json.loads(payload)
    _need(type(payload) is dict and str(op)==operation and key==kind)
    if type(sig) is memoryview:sig=bytes(sig)
    actual_ref,actual_digest=verify(payload,sig,public_key,operation=operation,kind=kind,now=now)
    _need(actual_ref==str(ref) and actual_digest==_hex64(digest))
    _need(ev._utc_text(payload["observed_at"])==_utc(observed)
          and ev._utc_text(payload["expires_at"])==_utc(expires))
    return actual_ref,actual_digest,payload['source_digest'],payload['outcome']

class EvidenceLedger:
    """Cursor comes from separately reviewed role/TLS/transaction binding."""
    def __init__(self,cursor,role,public_key):
        _need(LEDGER_BOUND is True and role in (WRITER,)+READERS)
        _need(type(public_key) is bytes and len(public_key)==32 and sha256(public_key).hexdigest()==ev.PINNED_PUBLIC_KEY_SHA)
        self.c=cursor;self.role=role;self.public_key=public_key

    def read_signed_row(self,reference,operation,kind,now):
        """Exact signed row for offline worker check; never raw account data."""
        _uuid(reference);_uuid(operation);_clock(now)
        _need(type(kind) is str and kind in ev.KINDS)
        self.c.execute("SELECT "+",".join(FIELDS)+" FROM "+TABLE+
          " WHERE scope_slot='SYNTHETIC_B_V1' AND reference=%s AND operation=%s AND kind=%s",
          [UUID(reference),UUID(operation),kind])
        row=self.c.fetchone()
        _need(row is not None and self.c.fetchone() is None)
        decode_row(row,self.public_key,operation,kind,now,ev.verify_bound)
        return row

    def read_verified(self,reference,operation,kind,now):
        row=self.read_signed_row(reference,operation,kind,now)
        return decode_row(row,self.public_key,operation,kind,now,ev.verify_bound)

    def read_signed_envelope_kind(self,operation,kind,now):
        """Exact one pre-existing signed envelope by fixed kind, request role only."""
        _need(self.role=="iamina_d1_erase_request_b_v1")
        _uuid(operation);now=_clock(now)
        _need(kind in ("STATUS_POSSESSION","LOCAL_DEVICE_INTENT","LOCAL_B_DISPOSITION"))
        query="SELECT "+",".join(FIELDS)+" FROM "+TABLE+" WHERE scope_slot='SYNTHETIC_B_V1' AND operation=%s AND kind=%s"
        params=[UUID(operation),kind]
        if kind=="LOCAL_DEVICE_INTENT":
            query+=" AND observed_at<=%s AND expires_at>%s"
            params.extend((now,now))
        self.c.execute(query,params)
        row=self.c.fetchone()
        _need(row is not None and self.c.fetchone() is None)
        decode_row(row,self.public_key,operation,kind,now,ev.verify_bound)
        payload=row[3];signature=row[4]
        if type(payload) is str:payload=json.loads(payload)
        if type(signature) is memoryview:signature=bytes(signature)
        _need(type(payload) is dict and type(signature) is bytes and len(signature)==64)
        return {"payload":payload,"signature":signature.hex()}

    def insert_signed(self,payload,signature,operation,kind,now):
        _need(self.role==WRITER)
        ref,digest=ev.verify_bound(payload,signature,self.public_key,
                                   operation=operation,kind=kind,now=now)
        self.c.execute("INSERT INTO "+TABLE+
            " (reference,operation,scope_slot,kind,payload,signature,payload_digest,observed_at,expires_at)"
            " VALUES (%s,%s,'SYNTHETIC_B_V1',%s,%s::jsonb,%s,%s,%s,%s) RETURNING reference",
            [UUID(ref),UUID(operation),kind,json.dumps(payload,sort_keys=True,separators=(",",":")),
             signature,digest,ev._utc_text(payload["observed_at"]),ev._utc_text(payload["expires_at"])])
        _need(self.c.fetchone()==(UUID(ref),))
        _need(self.read_verified(ref,operation,kind,now)==(ref,digest,payload['source_digest'],payload['outcome']))
        return ref,digest

def candidate_grants():
    """Fixed isolated table only, actual role OID pins/ACL review still required."""
    read=("scope_slot",)+FIELDS
    plan=[]
    for i,role in enumerate((WRITER,)+READERS):
        plan.extend((
            f"CREATE POLICY d1r2_evidence_read_{i} ON {TABLE} FOR SELECT TO {role} USING (scope_slot='SYNTHETIC_B_V1')",
            f"GRANT SELECT ({','.join(read)}) ON TABLE {TABLE} TO {role}",
        ))
    plan.extend((
        f"CREATE POLICY d1r2_evidence_insert ON {TABLE} FOR INSERT TO {WRITER} WITH CHECK (scope_slot='SYNTHETIC_B_V1')",
        f"GRANT INSERT ({','.join(read)}) ON TABLE {TABLE} TO {WRITER}",
    ))
    return tuple(plan)
