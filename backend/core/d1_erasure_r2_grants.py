"""R2 isolated receipt roles/guards static SQL plan (source-only).
No execution, no OID binding, no live permission. Existing 0034 tables untouched.
Request role handles PENDING/custody/local; finality role handles dispatch and
terminal proof after worker closure; status role read-only; old worker no grants
to this receipt plane. All SQL identifiers fixed; no caller-supplied SQL.
"""
from .d1_erasure_review_contract import ErasureContractRefused
from .d1_erasure_r2_repository import _COLUMNS,_INITIAL_COLUMNS
SOURCE_APPROVED=False
BOUND_OIDS={'iamina_d1_erase_request_b_v1':286798,'iamina_d1_erase_finality_b_v1':286802,'iamina_d1_erase_status_v1':286804}
REQUEST="iamina_d1_erase_request_b_v1"
FINALITY="iamina_d1_erase_finality_b_v1"
STATUS="iamina_d1_erase_status_v1"
RECEIPT="public.core_d1_erasure_r2_receipt"
AUDIT="public.core_d1_erasure_r2_audit"
RECEIPT_SEQ="public.core_d1_erasure_r2_receipt_id_seq"
AUDIT_SEQ="public.core_d1_erasure_r2_audit_id_seq"
SCOPE="scope_slot='SYNTHETIC_B_V1'"

def _need(ok):
    if ok is not True: raise ErasureContractRefused("ERASURE_R2_RECEIPT_ROLE_REFUSED")

def candidate_grants():
    plan=[]
    headers=("id","revision","scope_slot")+_COLUMNS
    for n,role in (("request",REQUEST),("finality",FINALITY),("status",STATUS)):
        read=headers+(("final_proof",) if n!="request" else ())
        plan.extend((
            f"CREATE POLICY d1r2_{n}_read ON {RECEIPT} FOR SELECT TO {role} USING ({SCOPE})",
            f"GRANT SELECT ({','.join(read)}) ON TABLE {RECEIPT} TO {role}",
        ))
    initial=("scope_slot","revision")+_INITIAL_COLUMNS
    plan.extend((
        f"CREATE POLICY d1r2_request_insert ON {RECEIPT} FOR INSERT TO {REQUEST} WITH CHECK ({SCOPE} AND stage='PENDING_CUSTODY')",
        f"GRANT INSERT ({','.join(initial)}) ON TABLE {RECEIPT} TO {REQUEST}",
        f"GRANT USAGE ON SEQUENCE {RECEIPT_SEQ} TO {REQUEST}",
    ))
    request_updates=("stage","revision","custody_ref","custody_at","local_disposition_ref","local_disposition_at")
    final_updates=("stage","revision","terminal_authorization_ref","terminal_dispatch_ref","terminal_dispatch_at",
                   "completion_proof_digest","completed_at","receipt_retention_until","final_proof")
    for n,role,cols in (("request",REQUEST,request_updates),("finality",FINALITY,final_updates)):
        plan.extend((
            f"CREATE POLICY d1r2_{n}_update ON {RECEIPT} FOR UPDATE TO {role} USING ({SCOPE}) WITH CHECK ({SCOPE})",
            f"GRANT UPDATE ({','.join(cols)}) ON TABLE {RECEIPT} TO {role}",
            f"CREATE POLICY d1r2_{n}_audit_read ON {AUDIT} FOR SELECT TO {role} USING (receipt_id IN (SELECT id FROM {RECEIPT} WHERE {SCOPE}))",
            f"CREATE POLICY d1r2_{n}_audit_insert ON {AUDIT} FOR INSERT TO {role} WITH CHECK (receipt_id IN (SELECT id FROM {RECEIPT} WHERE {SCOPE}))",
            f"GRANT SELECT (id,receipt_id,event,evidence_ref,occurred_at) ON TABLE {AUDIT} TO {role}",
            f"GRANT INSERT (receipt_id,event,evidence_ref,occurred_at{',actor_evidence_ref' if n=='request' else ''}) ON TABLE {AUDIT} TO {role}",
            f"GRANT USAGE ON SEQUENCE {AUDIT_SEQ} TO {role}",
        ))
    return tuple(plan)


def candidate_guards(oids):
    _need(type(oids) is dict and set(oids)=={REQUEST,FINALITY,STATUS})
    _need(all(type(v) is int and v>0 for v in oids.values()) and len(set(oids.values()))==3)
    rq,fn=oids[REQUEST],oids[FINALITY]
    # Exact invoker guard: no runtime DELETE grant; transition matrix + immutable
    # JSON row diff forces only stage-specific public columns to change.
    body=f"""CREATE FUNCTION public.d1_r2_receipt_stage_guard()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $r2$
DECLARE who oid; permitted text[]; refs uuid[]; proof_refs jsonb; audit_ref uuid;
BEGIN
 IF CURRENT_USER<>SESSION_USER OR current_database()<>'neondb'
    OR pg_is_in_recovery() OR current_setting('session_replication_role')<>'origin'
 THEN RAISE EXCEPTION 'D1_R2_RECEIPT_SCOPE_REFUSED'; END IF;
 who:=to_regrole(quote_ident(CURRENT_USER))::oid;
 IF (who={rq}::oid AND CURRENT_USER<>'{REQUEST}')
    OR (who={fn}::oid AND CURRENT_USER<>'{FINALITY}')
 THEN RAISE EXCEPTION 'D1_R2_RECEIPT_ROLE_REFUSED'; END IF;
 IF NEW.scope_slot<>'SYNTHETIC_B_V1' OR NEW.policy<>'D1_R2_SYNTHETIC_B_30D'
 THEN RAISE EXCEPTION 'D1_R2_RECEIPT_SCOPE_REFUSED'; END IF;
 refs:=array_remove(ARRAY[NEW.operation,NEW.request_ref,NEW.manifest_ref,
    NEW.owner_evidence_ref,NEW.native_provider_evidence_ref,NEW.backup_restriction_ref,
    NEW.custody_ref,NEW.local_disposition_ref,NEW.terminal_authorization_ref,NEW.terminal_dispatch_ref],NULL);
 IF '00000000-0000-0000-0000-000000000000'::uuid=ANY(refs)
    OR cardinality(refs)<>(SELECT count(DISTINCT x) FROM unnest(refs) AS v(x))
 THEN RAISE EXCEPTION 'D1_R2_RECEIPT_REFS_REFUSED'; END IF;
 IF TG_OP='INSERT' THEN
   IF who<>{rq}::oid OR NEW.stage<>'PENDING_CUSTODY' OR NEW.revision<>0
   THEN RAISE EXCEPTION 'D1_R2_RECEIPT_INSERT_REFUSED'; END IF;
   RETURN NEW;
 END IF;
 IF TG_OP<>'UPDATE' OR NEW.revision<>OLD.revision+1
 THEN RAISE EXCEPTION 'D1_R2_RECEIPT_TRANSITION_REFUSED'; END IF;
 IF who={rq}::oid AND OLD.stage='PENDING_CUSTODY' AND NEW.stage='PENDING_LOCAL' THEN
    permitted:=ARRAY['revision','stage','custody_ref','custody_at'];
 ELSIF who={rq}::oid AND OLD.stage='PENDING_LOCAL' AND NEW.stage='PENDING_TERMINAL' THEN
    permitted:=ARRAY['revision','stage','local_disposition_ref','local_disposition_at'];
 ELSIF who={fn}::oid AND OLD.stage='PENDING_TERMINAL' AND NEW.stage='TERMINAL_DISPATCHED' THEN
    permitted:=ARRAY['revision','stage','terminal_authorization_ref','terminal_dispatch_ref','terminal_dispatch_at'];
 ELSIF who={fn}::oid AND OLD.stage='TERMINAL_DISPATCHED' AND NEW.stage='REVIEW_REQUIRED' THEN
    permitted:=ARRAY['revision','stage'];
 ELSIF who={fn}::oid AND OLD.stage='TERMINAL_DISPATCHED' AND NEW.stage='COMPLETED' THEN
    permitted:=ARRAY['revision','stage','completion_proof_digest','completed_at','receipt_retention_until','final_proof'];
    IF jsonb_typeof(NEW.final_proof)<>'object' OR octet_length(NEW.final_proof::text)>8192
      OR NOT NEW.final_proof ?& ARRAY['refs','external_outcome','completion_record','local_commit_at','audited_at','reread_at','a_witness_digest','terminal_dispatch_ref','terminal_authorization_ref','manifest_ref','b_active_absent_ref','hooks_ref','backup_restriction_ref','a_unchanged_ref','worker_closure_ref']
      OR NEW.final_proof - ARRAY['refs','external_outcome','completion_record','local_commit_at','audited_at','reread_at','a_witness_digest','terminal_dispatch_ref','terminal_authorization_ref','manifest_ref','b_active_absent_ref','hooks_ref','backup_restriction_ref','a_unchanged_ref','worker_closure_ref'] <> '{{}}'::jsonb
    THEN RAISE EXCEPTION 'D1_R2_RECEIPT_PROOF_REFUSED'; END IF;
    proof_refs:=NEW.final_proof->'refs';
    IF jsonb_typeof(proof_refs)<>'array' OR jsonb_array_length(proof_refs)<>9
    THEN RAISE EXCEPTION 'D1_R2_RECEIPT_PROOF_REFS_REFUSED'; END IF;
    IF EXISTS(SELECT 1 FROM jsonb_array_elements(proof_refs) AS p(x)
        WHERE jsonb_typeof(x)<>'array' OR jsonb_array_length(x)<>2
        OR jsonb_typeof(x->0)<>'string' OR jsonb_typeof(x->1)<>'string'
        OR x->>1 !~ '^[0-9a-f]{{8}}-[0-9a-f]{{4}}-[0-9a-f]{{4}}-[0-9a-f]{{4}}-[0-9a-f]{{12}}$'
        OR x->>1='00000000-0000-0000-0000-000000000000')
      OR (SELECT array_agg(x->>0 ORDER BY x->>0) FROM jsonb_array_elements(proof_refs) p(x))
        IS DISTINCT FROM ARRAY['audit_confirmed','cleanup_confirmed','completion_record','durable_request',
             'external_outcome','local_commit','owner','session_invalidated','vault_disposition']
      OR (SELECT count(DISTINCT x->>1) FROM jsonb_array_elements(proof_refs) p(x))<>9
    THEN RAISE EXCEPTION 'D1_R2_RECEIPT_PROOF_REFS_REFUSED'; END IF;
    SELECT (x->>1)::uuid INTO STRICT audit_ref FROM jsonb_array_elements(proof_refs) p(x)
        WHERE x->>0='audit_confirmed';
    IF (SELECT count(*) FROM public.core_d1_erasure_r2_audit
        WHERE receipt_id=NEW.id AND event='TERMINAL_COMMIT_AUDITED' AND evidence_ref=audit_ref)<>1
      OR NEW.final_proof->'completion_record' IS DISTINCT FROM to_jsonb(NEW.id)
      OR NEW.final_proof->>'terminal_dispatch_ref' IS DISTINCT FROM NEW.terminal_dispatch_ref::text
      OR NEW.final_proof->>'terminal_authorization_ref' IS DISTINCT FROM NEW.terminal_authorization_ref::text
      OR NEW.final_proof->>'manifest_ref' IS DISTINCT FROM NEW.manifest_ref::text
      OR NEW.final_proof->>'backup_restriction_ref' IS DISTINCT FROM NEW.backup_restriction_ref::text
      OR NEW.final_proof->>'a_witness_digest' IS DISTINCT FROM NEW.a_witness_digest::text
      OR NEW.final_proof->>'external_outcome' IS DISTINCT FROM 'VERIFIED_NOT_APPLICABLE'
      OR (SELECT x->>1 FROM jsonb_array_elements(proof_refs) p(x) WHERE x->>0='owner') IS DISTINCT FROM NEW.owner_evidence_ref::text
      OR (SELECT x->>1 FROM jsonb_array_elements(proof_refs) p(x) WHERE x->>0='external_outcome') IS DISTINCT FROM NEW.native_provider_evidence_ref::text
      OR (SELECT x->>1 FROM jsonb_array_elements(proof_refs) p(x) WHERE x->>0='durable_request') IS DISTINCT FROM NEW.request_ref::text
      OR (SELECT x->>1 FROM jsonb_array_elements(proof_refs) p(x) WHERE x->>0='vault_disposition') IS DISTINCT FROM NEW.local_disposition_ref::text
    THEN RAISE EXCEPTION 'D1_R2_RECEIPT_TERMINAL_AUDIT_REFUSED'; END IF;
 ELSE RAISE EXCEPTION 'D1_R2_RECEIPT_TRANSITION_REFUSED'; END IF;
 IF to_jsonb(OLD)-permitted IS DISTINCT FROM to_jsonb(NEW)-permitted
 THEN RAISE EXCEPTION 'D1_R2_RECEIPT_IMMUTABLE_REFUSED'; END IF;
 RETURN NEW;
END
$r2$"""
    audit=f"""CREATE FUNCTION public.d1_r2_audit_stage_guard()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $r2$
DECLARE who oid; s text; req_ref uuid; cust_ref uuid; local_ref uuid; dispatch_ref uuid; final_refs jsonb; completion_ref uuid;
BEGIN
 IF CURRENT_USER<>SESSION_USER OR current_database()<>'neondb' OR pg_is_in_recovery()
    OR current_setting('session_replication_role')<>'origin'
 THEN RAISE EXCEPTION 'D1_R2_AUDIT_SCOPE_REFUSED'; END IF;
 who:=to_regrole(quote_ident(CURRENT_USER))::oid;
 SELECT stage,request_ref,custody_ref,local_disposition_ref,terminal_dispatch_ref
 INTO STRICT s,req_ref,cust_ref,local_ref,dispatch_ref FROM public.core_d1_erasure_r2_receipt
 WHERE id=NEW.receipt_id AND scope_slot='SYNTHETIC_B_V1';
 IF NOT (
 (who={rq}::oid AND CURRENT_USER='{REQUEST}' AND
   ((s='PENDING_CUSTODY' AND NEW.event='PENDING_COMMITTED') OR
    (s='PENDING_LOCAL' AND NEW.event='CUSTODY_VERIFIED') OR
    (s='PENDING_TERMINAL' AND NEW.event='LOCAL_DISPOSITION_VERIFIED'))) OR
 (who={fn}::oid AND CURRENT_USER='{FINALITY}' AND
   ((s='TERMINAL_DISPATCHED' AND NEW.event IN ('DISPATCH_RESERVED','TERMINAL_COMMIT_AUDITED')) OR
    (s='REVIEW_REQUIRED' AND NEW.event='REVIEW_REQUIRED') OR
    (s='COMPLETED' AND NEW.event='FINALITY_VERIFIED'))))
 OR (who={rq}::oid AND (NEW.actor_evidence_ref IS NULL OR NEW.actor_evidence_ref=NEW.evidence_ref OR NEW.actor_evidence_ref='00000000-0000-0000-0000-000000000000'::uuid))
 OR (who={fn}::oid AND NEW.actor_evidence_ref IS NOT NULL)
 OR NEW.evidence_ref='00000000-0000-0000-0000-000000000000'::uuid
 OR (NEW.event='PENDING_COMMITTED' AND NEW.evidence_ref<>req_ref)
 OR (NEW.event='CUSTODY_VERIFIED' AND NEW.evidence_ref<>cust_ref)
 OR (NEW.event='LOCAL_DISPOSITION_VERIFIED' AND NEW.evidence_ref<>local_ref)
 OR (NEW.event='DISPATCH_RESERVED' AND NEW.evidence_ref<>dispatch_ref)
 THEN RAISE EXCEPTION 'D1_R2_AUDIT_EVENT_REFUSED'; END IF;
 IF who={fn}::oid AND NEW.event='FINALITY_VERIFIED' THEN
   SELECT final_proof->'refs' INTO STRICT final_refs FROM public.core_d1_erasure_r2_receipt
     WHERE id=NEW.receipt_id AND scope_slot='SYNTHETIC_B_V1' AND stage='COMPLETED';
   SELECT (x->>1)::uuid INTO STRICT completion_ref FROM jsonb_array_elements(final_refs) p(x)
     WHERE x->>0='completion_record';
   IF NEW.evidence_ref IS DISTINCT FROM completion_ref
   THEN RAISE EXCEPTION 'D1_R2_FINALITY_AUDIT_REFUSED'; END IF;
 END IF;
 RETURN NEW;
END
$r2$"""
    return (body,"REVOKE ALL ON FUNCTION public.d1_r2_receipt_stage_guard() FROM PUBLIC",
        "CREATE TRIGGER d1_r2_receipt_stage_guard BEFORE INSERT OR UPDATE ON "+RECEIPT+
        " FOR EACH ROW EXECUTE FUNCTION public.d1_r2_receipt_stage_guard()",
        audit,"REVOKE ALL ON FUNCTION public.d1_r2_audit_stage_guard() FROM PUBLIC",
        "CREATE TRIGGER d1_r2_audit_stage_guard BEFORE INSERT ON "+AUDIT+
        " FOR EACH ROW EXECUTE FUNCTION public.d1_r2_audit_stage_guard()")

def bound_plan():
    _need(SOURCE_APPROVED is True)
    return candidate_guards(BOUND_OIDS)+candidate_grants()
