"""0036 exact isolated D1 R2 receipt/evidence ACL and invoker guards.

No old tables/policies/roles are changed, no credentials, no LOGIN, no data
creation or erasure. 0035 remains intact if atomic apply rolls back. The
existing recovery point is retained; it predates 0035, not a new point.
"""
from django.db import migrations
import hashlib,json,re
from importlib import import_module

APPLY_APPROVED=True
LAST_STAGE='entry'
OLD_DIGEST='729398ca4423015cdc6d6cda5c700e5889dbc0023c3ed34b43f72e0d82735fac'
OLD_SCOPE='eb853fcd0a16034626b489f853781afdca2854fefe232d1fed091085a01071d1'
PRE_CATALOG='846154d0e6d5304eba2eb1f3a11ea36371e01a9fccba1c57ea20b6256d5a111e'
TARGET_SHA='16c0f47d83b17bbbf2746fd334d7a5b52d3130e904f7e725f8ec290ca81fcd9b'
BACKUP_ID='br-misty-sun-b10oyfnu'
BACKUP_LSN='0/3B57200'
BACKUP_EXPIRES='2027-01-01T10:08:05.911822+00:00'
PLAN_SHA='cc49c06d7ffebfa58ddb6af157fd05d5e261710aaa2c94040a4d6ec82dfefacf'
ROLES={'iamina_d1_erase_request_b_v1':286798,'iamina_d1_erase_worker_b_v1':286800,
       'iamina_d1_erase_finality_b_v1':286802,'iamina_d1_erase_status_v1':286804,
       'iamina_d1_erase_evidence_v1':286806}
TABLES={'core_d1_erasure_r2_receipt':286736,'core_d1_erasure_r2_audit':286781,'core_d1_erasure_r2_evidence':286720}
SEQUENCES={'core_d1_erasure_r2_receipt_id_seq':286735,'core_d1_erasure_r2_audit_id_seq':286780}
PLAN=(
    "CREATE FUNCTION public.d1_r2_receipt_stage_guard()\nRETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $r2$\nDECLARE who oid; permitted text[]; refs uuid[]; proof_refs jsonb; audit_ref uuid;\nBEGIN\n IF CURRENT_USER<>SESSION_USER OR current_database()<>'neondb'\n    OR pg_is_in_recovery() OR current_setting('session_replication_role')<>'origin'\n THEN RAISE EXCEPTION 'D1_R2_RECEIPT_SCOPE_REFUSED'; END IF;\n who:=to_regrole(quote_ident(CURRENT_USER))::oid;\n IF (who=286798::oid AND CURRENT_USER<>'iamina_d1_erase_request_b_v1')\n    OR (who=286802::oid AND CURRENT_USER<>'iamina_d1_erase_finality_b_v1')\n THEN RAISE EXCEPTION 'D1_R2_RECEIPT_ROLE_REFUSED'; END IF;\n IF NEW.scope_slot<>'SYNTHETIC_B_V1' OR NEW.policy<>'D1_R2_SYNTHETIC_B_30D'\n THEN RAISE EXCEPTION 'D1_R2_RECEIPT_SCOPE_REFUSED'; END IF;\n refs:=array_remove(ARRAY[NEW.operation,NEW.request_ref,NEW.manifest_ref,\n    NEW.owner_evidence_ref,NEW.native_provider_evidence_ref,NEW.backup_restriction_ref,\n    NEW.custody_ref,NEW.local_disposition_ref,NEW.terminal_authorization_ref,NEW.terminal_dispatch_ref],NULL);\n IF '00000000-0000-0000-0000-000000000000'::uuid=ANY(refs)\n    OR cardinality(refs)<>(SELECT count(DISTINCT x) FROM unnest(refs) AS v(x))\n THEN RAISE EXCEPTION 'D1_R2_RECEIPT_REFS_REFUSED'; END IF;\n IF TG_OP='INSERT' THEN\n   IF who<>286798::oid OR NEW.stage<>'PENDING_CUSTODY' OR NEW.revision<>0\n   THEN RAISE EXCEPTION 'D1_R2_RECEIPT_INSERT_REFUSED'; END IF;\n   RETURN NEW;\n END IF;\n IF TG_OP<>'UPDATE' OR NEW.revision<>OLD.revision+1\n THEN RAISE EXCEPTION 'D1_R2_RECEIPT_TRANSITION_REFUSED'; END IF;\n IF who=286798::oid AND OLD.stage='PENDING_CUSTODY' AND NEW.stage='PENDING_LOCAL' THEN\n    permitted:=ARRAY['revision','stage','custody_ref','custody_at'];\n ELSIF who=286798::oid AND OLD.stage='PENDING_LOCAL' AND NEW.stage='PENDING_TERMINAL' THEN\n    permitted:=ARRAY['revision','stage','local_disposition_ref','local_disposition_at'];\n ELSIF who=286802::oid AND OLD.stage='PENDING_TERMINAL' AND NEW.stage='TERMINAL_DISPATCHED' THEN\n    permitted:=ARRAY['revision','stage','terminal_authorization_ref','terminal_dispatch_ref','terminal_dispatch_at'];\n ELSIF who=286802::oid AND OLD.stage='TERMINAL_DISPATCHED' AND NEW.stage='REVIEW_REQUIRED' THEN\n    permitted:=ARRAY['revision','stage'];\n ELSIF who=286802::oid AND OLD.stage='TERMINAL_DISPATCHED' AND NEW.stage='COMPLETED' THEN\n    permitted:=ARRAY['revision','stage','completion_proof_digest','completed_at','receipt_retention_until','final_proof'];\n    IF jsonb_typeof(NEW.final_proof)<>'object' OR octet_length(NEW.final_proof::text)>8192\n      OR NOT NEW.final_proof ?& ARRAY['refs','external_outcome','completion_record','local_commit_at','audited_at','reread_at','a_witness_digest','terminal_dispatch_ref','terminal_authorization_ref','manifest_ref','b_active_absent_ref','hooks_ref','backup_restriction_ref','a_unchanged_ref','worker_closure_ref']\n      OR NEW.final_proof - ARRAY['refs','external_outcome','completion_record','local_commit_at','audited_at','reread_at','a_witness_digest','terminal_dispatch_ref','terminal_authorization_ref','manifest_ref','b_active_absent_ref','hooks_ref','backup_restriction_ref','a_unchanged_ref','worker_closure_ref'] <> '{}'::jsonb\n    THEN RAISE EXCEPTION 'D1_R2_RECEIPT_PROOF_REFUSED'; END IF;\n    proof_refs:=NEW.final_proof->'refs';\n    IF jsonb_typeof(proof_refs)<>'array' OR jsonb_array_length(proof_refs)<>9\n    THEN RAISE EXCEPTION 'D1_R2_RECEIPT_PROOF_REFS_REFUSED'; END IF;\n    IF EXISTS(SELECT 1 FROM jsonb_array_elements(proof_refs) AS p(x)\n        WHERE jsonb_typeof(x)<>'array' OR jsonb_array_length(x)<>2\n        OR jsonb_typeof(x->0)<>'string' OR jsonb_typeof(x->1)<>'string'\n        OR x->>1 !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'\n        OR x->>1='00000000-0000-0000-0000-000000000000')\n      OR (SELECT array_agg(x->>0 ORDER BY x->>0) FROM jsonb_array_elements(proof_refs) p(x))\n        IS DISTINCT FROM ARRAY['audit_confirmed','cleanup_confirmed','completion_record','durable_request',\n             'external_outcome','local_commit','owner','session_invalidated','vault_disposition']\n      OR (SELECT count(DISTINCT x->>1) FROM jsonb_array_elements(proof_refs) p(x))<>9\n    THEN RAISE EXCEPTION 'D1_R2_RECEIPT_PROOF_REFS_REFUSED'; END IF;\n    SELECT (x->>1)::uuid INTO STRICT audit_ref FROM jsonb_array_elements(proof_refs) p(x)\n        WHERE x->>0='audit_confirmed';\n    IF (SELECT count(*) FROM public.core_d1_erasure_r2_audit\n        WHERE receipt_id=NEW.id AND event='TERMINAL_COMMIT_AUDITED' AND evidence_ref=audit_ref)<>1\n      OR NEW.final_proof->'completion_record' IS DISTINCT FROM to_jsonb(NEW.id)\n      OR NEW.final_proof->>'terminal_dispatch_ref' IS DISTINCT FROM NEW.terminal_dispatch_ref::text\n      OR NEW.final_proof->>'terminal_authorization_ref' IS DISTINCT FROM NEW.terminal_authorization_ref::text\n      OR NEW.final_proof->>'manifest_ref' IS DISTINCT FROM NEW.manifest_ref::text\n      OR NEW.final_proof->>'backup_restriction_ref' IS DISTINCT FROM NEW.backup_restriction_ref::text\n      OR NEW.final_proof->>'a_witness_digest' IS DISTINCT FROM NEW.a_witness_digest::text\n      OR NEW.final_proof->>'external_outcome' IS DISTINCT FROM 'VERIFIED_NOT_APPLICABLE'\n      OR (SELECT x->>1 FROM jsonb_array_elements(proof_refs) p(x) WHERE x->>0='owner') IS DISTINCT FROM NEW.owner_evidence_ref::text\n      OR (SELECT x->>1 FROM jsonb_array_elements(proof_refs) p(x) WHERE x->>0='external_outcome') IS DISTINCT FROM NEW.native_provider_evidence_ref::text\n      OR (SELECT x->>1 FROM jsonb_array_elements(proof_refs) p(x) WHERE x->>0='durable_request') IS DISTINCT FROM NEW.request_ref::text\n      OR (SELECT x->>1 FROM jsonb_array_elements(proof_refs) p(x) WHERE x->>0='vault_disposition') IS DISTINCT FROM NEW.local_disposition_ref::text\n    THEN RAISE EXCEPTION 'D1_R2_RECEIPT_TERMINAL_AUDIT_REFUSED'; END IF;\n ELSE RAISE EXCEPTION 'D1_R2_RECEIPT_TRANSITION_REFUSED'; END IF;\n IF to_jsonb(OLD)-permitted IS DISTINCT FROM to_jsonb(NEW)-permitted\n THEN RAISE EXCEPTION 'D1_R2_RECEIPT_IMMUTABLE_REFUSED'; END IF;\n RETURN NEW;\nEND\n$r2$",
    "REVOKE ALL ON FUNCTION public.d1_r2_receipt_stage_guard() FROM PUBLIC",
    "CREATE TRIGGER d1_r2_receipt_stage_guard BEFORE INSERT OR UPDATE ON public.core_d1_erasure_r2_receipt FOR EACH ROW EXECUTE FUNCTION public.d1_r2_receipt_stage_guard()",
    "CREATE FUNCTION public.d1_r2_audit_stage_guard()\nRETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $r2$\nDECLARE who oid; s text; req_ref uuid; cust_ref uuid; local_ref uuid; dispatch_ref uuid; final_refs jsonb; completion_ref uuid;\nBEGIN\n IF CURRENT_USER<>SESSION_USER OR current_database()<>'neondb' OR pg_is_in_recovery()\n    OR current_setting('session_replication_role')<>'origin'\n THEN RAISE EXCEPTION 'D1_R2_AUDIT_SCOPE_REFUSED'; END IF;\n who:=to_regrole(quote_ident(CURRENT_USER))::oid;\n SELECT stage,request_ref,custody_ref,local_disposition_ref,terminal_dispatch_ref\n INTO STRICT s,req_ref,cust_ref,local_ref,dispatch_ref FROM public.core_d1_erasure_r2_receipt\n WHERE id=NEW.receipt_id AND scope_slot='SYNTHETIC_B_V1';\n IF NOT (\n (who=286798::oid AND CURRENT_USER='iamina_d1_erase_request_b_v1' AND\n   ((s='PENDING_CUSTODY' AND NEW.event='PENDING_COMMITTED') OR\n    (s='PENDING_LOCAL' AND NEW.event='CUSTODY_VERIFIED') OR\n    (s='PENDING_TERMINAL' AND NEW.event='LOCAL_DISPOSITION_VERIFIED'))) OR\n (who=286802::oid AND CURRENT_USER='iamina_d1_erase_finality_b_v1' AND\n   ((s='TERMINAL_DISPATCHED' AND NEW.event IN ('DISPATCH_RESERVED','TERMINAL_COMMIT_AUDITED')) OR\n    (s='REVIEW_REQUIRED' AND NEW.event='REVIEW_REQUIRED') OR\n    (s='COMPLETED' AND NEW.event='FINALITY_VERIFIED'))))\n OR (who=286798::oid AND (NEW.actor_evidence_ref IS NULL OR NEW.actor_evidence_ref=NEW.evidence_ref OR NEW.actor_evidence_ref='00000000-0000-0000-0000-000000000000'::uuid))\n OR (who=286802::oid AND NEW.actor_evidence_ref IS NOT NULL)\n OR NEW.evidence_ref='00000000-0000-0000-0000-000000000000'::uuid\n OR (NEW.event='PENDING_COMMITTED' AND NEW.evidence_ref<>req_ref)\n OR (NEW.event='CUSTODY_VERIFIED' AND NEW.evidence_ref<>cust_ref)\n OR (NEW.event='LOCAL_DISPOSITION_VERIFIED' AND NEW.evidence_ref<>local_ref)\n OR (NEW.event='DISPATCH_RESERVED' AND NEW.evidence_ref<>dispatch_ref)\n THEN RAISE EXCEPTION 'D1_R2_AUDIT_EVENT_REFUSED'; END IF;\n IF who=286802::oid AND NEW.event='FINALITY_VERIFIED' THEN\n   SELECT final_proof->'refs' INTO STRICT final_refs FROM public.core_d1_erasure_r2_receipt\n     WHERE id=NEW.receipt_id AND scope_slot='SYNTHETIC_B_V1' AND stage='COMPLETED';\n   SELECT (x->>1)::uuid INTO STRICT completion_ref FROM jsonb_array_elements(final_refs) p(x)\n     WHERE x->>0='completion_record';\n   IF NEW.evidence_ref IS DISTINCT FROM completion_ref\n   THEN RAISE EXCEPTION 'D1_R2_FINALITY_AUDIT_REFUSED'; END IF;\n END IF;\n RETURN NEW;\nEND\n$r2$",
    "REVOKE ALL ON FUNCTION public.d1_r2_audit_stage_guard() FROM PUBLIC",
    "CREATE TRIGGER d1_r2_audit_stage_guard BEFORE INSERT ON public.core_d1_erasure_r2_audit FOR EACH ROW EXECUTE FUNCTION public.d1_r2_audit_stage_guard()",
    "CREATE POLICY d1r2_request_read ON public.core_d1_erasure_r2_receipt FOR SELECT TO iamina_d1_erase_request_b_v1 USING (scope_slot='SYNTHETIC_B_V1')",
    "GRANT SELECT (id,revision,scope_slot,operation,policy,stage,requested_at,capability_expires_at,capability_digest,a_witness_digest,request_ref,manifest_ref,owner_evidence_ref,native_provider_evidence_ref,backup_restriction_ref,custody_ref,custody_at,local_disposition_ref,local_disposition_at,terminal_authorization_ref,terminal_dispatch_ref,terminal_dispatch_at,completion_proof_digest,completed_at,receipt_retention_until) ON TABLE public.core_d1_erasure_r2_receipt TO iamina_d1_erase_request_b_v1",
    "CREATE POLICY d1r2_finality_read ON public.core_d1_erasure_r2_receipt FOR SELECT TO iamina_d1_erase_finality_b_v1 USING (scope_slot='SYNTHETIC_B_V1')",
    "GRANT SELECT (id,revision,scope_slot,operation,policy,stage,requested_at,capability_expires_at,capability_digest,a_witness_digest,request_ref,manifest_ref,owner_evidence_ref,native_provider_evidence_ref,backup_restriction_ref,custody_ref,custody_at,local_disposition_ref,local_disposition_at,terminal_authorization_ref,terminal_dispatch_ref,terminal_dispatch_at,completion_proof_digest,completed_at,receipt_retention_until,final_proof) ON TABLE public.core_d1_erasure_r2_receipt TO iamina_d1_erase_finality_b_v1",
    "CREATE POLICY d1r2_status_read ON public.core_d1_erasure_r2_receipt FOR SELECT TO iamina_d1_erase_status_v1 USING (scope_slot='SYNTHETIC_B_V1')",
    "GRANT SELECT (id,revision,scope_slot,operation,policy,stage,requested_at,capability_expires_at,capability_digest,a_witness_digest,request_ref,manifest_ref,owner_evidence_ref,native_provider_evidence_ref,backup_restriction_ref,custody_ref,custody_at,local_disposition_ref,local_disposition_at,terminal_authorization_ref,terminal_dispatch_ref,terminal_dispatch_at,completion_proof_digest,completed_at,receipt_retention_until,final_proof) ON TABLE public.core_d1_erasure_r2_receipt TO iamina_d1_erase_status_v1",
    "CREATE POLICY d1r2_request_insert ON public.core_d1_erasure_r2_receipt FOR INSERT TO iamina_d1_erase_request_b_v1 WITH CHECK (scope_slot='SYNTHETIC_B_V1' AND stage='PENDING_CUSTODY')",
    "GRANT INSERT (scope_slot,revision,operation,policy,stage,requested_at,capability_expires_at,capability_digest,a_witness_digest,request_ref,manifest_ref,owner_evidence_ref,native_provider_evidence_ref,backup_restriction_ref) ON TABLE public.core_d1_erasure_r2_receipt TO iamina_d1_erase_request_b_v1",
    "GRANT USAGE ON SEQUENCE public.core_d1_erasure_r2_receipt_id_seq TO iamina_d1_erase_request_b_v1",
    "CREATE POLICY d1r2_request_update ON public.core_d1_erasure_r2_receipt FOR UPDATE TO iamina_d1_erase_request_b_v1 USING (scope_slot='SYNTHETIC_B_V1') WITH CHECK (scope_slot='SYNTHETIC_B_V1')",
    "GRANT UPDATE (stage,revision,custody_ref,custody_at,local_disposition_ref,local_disposition_at) ON TABLE public.core_d1_erasure_r2_receipt TO iamina_d1_erase_request_b_v1",
    "CREATE POLICY d1r2_request_audit_read ON public.core_d1_erasure_r2_audit FOR SELECT TO iamina_d1_erase_request_b_v1 USING (receipt_id IN (SELECT id FROM public.core_d1_erasure_r2_receipt WHERE scope_slot='SYNTHETIC_B_V1'))",
    "CREATE POLICY d1r2_request_audit_insert ON public.core_d1_erasure_r2_audit FOR INSERT TO iamina_d1_erase_request_b_v1 WITH CHECK (receipt_id IN (SELECT id FROM public.core_d1_erasure_r2_receipt WHERE scope_slot='SYNTHETIC_B_V1'))",
    "GRANT SELECT (id,receipt_id,event,evidence_ref,occurred_at) ON TABLE public.core_d1_erasure_r2_audit TO iamina_d1_erase_request_b_v1",
    "GRANT INSERT (receipt_id,event,evidence_ref,occurred_at,actor_evidence_ref) ON TABLE public.core_d1_erasure_r2_audit TO iamina_d1_erase_request_b_v1",
    "GRANT USAGE ON SEQUENCE public.core_d1_erasure_r2_audit_id_seq TO iamina_d1_erase_request_b_v1",
    "CREATE POLICY d1r2_finality_update ON public.core_d1_erasure_r2_receipt FOR UPDATE TO iamina_d1_erase_finality_b_v1 USING (scope_slot='SYNTHETIC_B_V1') WITH CHECK (scope_slot='SYNTHETIC_B_V1')",
    "GRANT UPDATE (stage,revision,terminal_authorization_ref,terminal_dispatch_ref,terminal_dispatch_at,completion_proof_digest,completed_at,receipt_retention_until,final_proof) ON TABLE public.core_d1_erasure_r2_receipt TO iamina_d1_erase_finality_b_v1",
    "CREATE POLICY d1r2_finality_audit_read ON public.core_d1_erasure_r2_audit FOR SELECT TO iamina_d1_erase_finality_b_v1 USING (receipt_id IN (SELECT id FROM public.core_d1_erasure_r2_receipt WHERE scope_slot='SYNTHETIC_B_V1'))",
    "CREATE POLICY d1r2_finality_audit_insert ON public.core_d1_erasure_r2_audit FOR INSERT TO iamina_d1_erase_finality_b_v1 WITH CHECK (receipt_id IN (SELECT id FROM public.core_d1_erasure_r2_receipt WHERE scope_slot='SYNTHETIC_B_V1'))",
    "GRANT SELECT (id,receipt_id,event,evidence_ref,occurred_at) ON TABLE public.core_d1_erasure_r2_audit TO iamina_d1_erase_finality_b_v1",
    "GRANT INSERT (receipt_id,event,evidence_ref,occurred_at) ON TABLE public.core_d1_erasure_r2_audit TO iamina_d1_erase_finality_b_v1",
    "GRANT USAGE ON SEQUENCE public.core_d1_erasure_r2_audit_id_seq TO iamina_d1_erase_finality_b_v1",
    "CREATE POLICY d1r2_evidence_read_0 ON public.core_d1_erasure_r2_evidence FOR SELECT TO iamina_d1_erase_evidence_v1 USING (scope_slot='SYNTHETIC_B_V1')",
    "GRANT SELECT (scope_slot,reference,operation,kind,payload,signature,payload_digest,observed_at,expires_at) ON TABLE public.core_d1_erasure_r2_evidence TO iamina_d1_erase_evidence_v1",
    "CREATE POLICY d1r2_evidence_read_1 ON public.core_d1_erasure_r2_evidence FOR SELECT TO iamina_d1_erase_request_b_v1 USING (scope_slot='SYNTHETIC_B_V1')",
    "GRANT SELECT (scope_slot,reference,operation,kind,payload,signature,payload_digest,observed_at,expires_at) ON TABLE public.core_d1_erasure_r2_evidence TO iamina_d1_erase_request_b_v1",
    "CREATE POLICY d1r2_evidence_read_2 ON public.core_d1_erasure_r2_evidence FOR SELECT TO iamina_d1_erase_finality_b_v1 USING (scope_slot='SYNTHETIC_B_V1')",
    "GRANT SELECT (scope_slot,reference,operation,kind,payload,signature,payload_digest,observed_at,expires_at) ON TABLE public.core_d1_erasure_r2_evidence TO iamina_d1_erase_finality_b_v1",
    "CREATE POLICY d1r2_evidence_read_3 ON public.core_d1_erasure_r2_evidence FOR SELECT TO iamina_d1_erase_status_v1 USING (scope_slot='SYNTHETIC_B_V1')",
    "GRANT SELECT (scope_slot,reference,operation,kind,payload,signature,payload_digest,observed_at,expires_at) ON TABLE public.core_d1_erasure_r2_evidence TO iamina_d1_erase_status_v1",
    "CREATE POLICY d1r2_evidence_insert ON public.core_d1_erasure_r2_evidence FOR INSERT TO iamina_d1_erase_evidence_v1 WITH CHECK (scope_slot='SYNTHETIC_B_V1')",
    "GRANT INSERT (scope_slot,reference,operation,kind,payload,signature,payload_digest,observed_at,expires_at) ON TABLE public.core_d1_erasure_r2_evidence TO iamina_d1_erase_evidence_v1",
)
SNAPSHOT_SQL="""SELECT encode(sha256(convert_to((to_jsonb(s)||jsonb_build_object('ledger',82,'core_ledger',34,'later',0))::text,'UTF8')),'hex') FROM (WITH roles AS (SELECT oid,rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil,rolconfig IS NULL AS config_clear FROM pg_catalog.pg_roles WHERE rolname IN ('iamina_d1_registrar_v1','iamina_d1_rate_v1','iamina_d1_native_v1','iamina_d1_rights_v1'))
SELECT pg_catalog.current_database() AS db, CURRENT_USER AS effective, SESSION_USER AS session_role, current_setting('server_version_num') AS server_version,
(SELECT count(*) FROM public.django_migrations) AS ledger,
(SELECT count(*) FROM public.django_migrations WHERE app='core') AS core_ledger,
(SELECT count(*) FROM public.django_migrations WHERE app='core' AND name='0034_d1_account_rights_product_review') AS target_once,
(SELECT count(*) FROM public.django_migrations WHERE app='core' AND name>='0035') AS later,
(SELECT count(*) FROM public.auth_user WHERE encode(sha256(convert_to(lower(btrim(email)),'UTF8')),'hex') IN ('d4b15d1b437f5305345d80c63be7fba538e67764c4a03204dbda44563942d6c7','688225bf783b688faf78e7391c523c5f98e38160441178f247c7e8d52ba721fa') OR encode(sha256(convert_to(lower(btrim(username)),'UTF8')),'hex') IN ('d4b15d1b437f5305345d80c63be7fba538e67764c4a03204dbda44563942d6c7','688225bf783b688faf78e7391c523c5f98e38160441178f247c7e8d52ba721fa')) AS fictives_existing,
(SELECT jsonb_agg(to_jsonb(r) ORDER BY oid) FROM roles r) AS roles,
(SELECT jsonb_agg(jsonb_build_array(a.roleid,a.member,a.grantor,a.admin_option,a.inherit_option,a.set_option,m.rolname,g.rolname,g.rolsuper) ORDER BY a.roleid,a.member) FROM pg_catalog.pg_auth_members a JOIN pg_catalog.pg_roles m ON m.oid=a.member JOIN pg_catalog.pg_roles g ON g.oid=a.grantor WHERE a.roleid IN (SELECT oid FROM roles) OR a.member IN (SELECT oid FROM roles)) AS memberships,
(SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE usesysid IN (SELECT oid FROM roles)) AS role_sessions,
(SELECT jsonb_agg(jsonb_build_array(r.oid,n.nspname,c.relname,a.attname,v.privilege) ORDER BY r.oid,n.nspname,c.relname,a.attname,v.privilege) FROM roles r CROSS JOIN pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace CROSS JOIN (VALUES('SELECT'),('INSERT'),('UPDATE'),('REFERENCES')) v(privilege) WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f') AND a.attnum>0 AND NOT a.attisdropped AND pg_catalog.has_column_privilege(r.oid,c.oid,a.attnum,v.privilege)) AS effective_acl,
(SELECT jsonb_agg(jsonb_build_array(x.grantee,n.nspname,c.relname,a.attname,x.privilege_type,x.grantor,x.is_grantable) ORDER BY x.grantee,n.nspname,c.relname,a.attname,x.privilege_type) FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) x WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND x.grantee IN (SELECT oid FROM roles)) AS direct_acl,
(SELECT count(*) FROM roles r CROSS JOIN pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f','S') AND (CASE WHEN c.relkind='S' THEN pg_catalog.has_sequence_privilege(r.oid,c.oid,'USAGE,SELECT,UPDATE') ELSE pg_catalog.has_table_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') END OR EXISTS(SELECT 1 FROM pg_catalog.aclexplode(c.relacl) x WHERE x.grantee IN (0,r.oid)))) AS broad_acl,
(SELECT count(*) FROM roles r CROSS JOIN pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND p.prosecdef AND pg_catalog.has_function_privilege(r.oid,p.oid,'EXECUTE')) AS secdef_acl,
(SELECT jsonb_agg(jsonb_build_array(p.polname,p.polcmd,p.polpermissive,p.polroles,pg_catalog.pg_get_expr(p.polqual,p.polrelid),pg_catalog.pg_get_expr(p.polwithcheck,p.polrelid)) ORDER BY p.polname) FROM pg_catalog.pg_policy p WHERE p.polrelid='public.core_authabusebucket'::regclass) AS rate_policies,
(SELECT jsonb_build_array(c.relrowsecurity,c.relforcerowsecurity,c.relowner) FROM pg_catalog.pg_class c WHERE c.oid='public.core_authabusebucket'::regclass) AS rate_table,
(SELECT count(*) FROM roles r JOIN pg_catalog.pg_authid a ON a.oid=r.oid WHERE a.rolpassword IS NOT NULL) AS password_present_count,
(SELECT jsonb_agg(to_jsonb(a) ORDER BY a.label) FROM (WITH candidates AS (SELECT id, CASE encode(sha256(convert_to(lower(btrim(email)),'UTF8')),'hex') WHEN 'd4b15d1b437f5305345d80c63be7fba538e67764c4a03204dbda44563942d6c7' THEN 'A' WHEN '688225bf783b688faf78e7391c523c5f98e38160441178f247c7e8d52ba721fa' THEN 'B' END AS label FROM public.auth_user WHERE encode(sha256(convert_to(lower(btrim(email)),'UTF8')),'hex') IN ('d4b15d1b437f5305345d80c63be7fba538e67764c4a03204dbda44563942d6c7','688225bf783b688faf78e7391c523c5f98e38160441178f247c7e8d52ba721fa')) SELECT label,count(*) AS accounts,(SELECT count(*) FROM public.core_basepatientprofile p JOIN candidates x ON p.patient_id=x.id WHERE x.label=c.label) AS profiles,(SELECT count(*) FROM public.core_d1accountbirth b JOIN candidates x ON b.owner_id=x.id WHERE x.label=c.label) AS births,(SELECT count(*) FROM public.core_d1accountbirth b JOIN candidates x ON b.owner_id=x.id JOIN public.core_basepatientprofile p ON p.patient_id=x.id AND p.id=b.profile_anchor WHERE x.label=c.label AND b.origin='https://iamina-review.vercel.app' AND NOT b.held AND b.birth_nonce IS NOT NULL AND b.birth_xid IS NOT NULL) AS consistent FROM candidates c GROUP BY label ORDER BY label) a) AS approved_birth_receipts,
(SELECT jsonb_agg(jsonb_build_array(r.oid,n.nspname,c.relname,v.privilege) ORDER BY r.oid,n.nspname,c.relname,v.privilege) FROM roles r CROSS JOIN pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace CROSS JOIN (VALUES('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE'),('REFERENCES'),('TRIGGER')) v(privilege) WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f') AND CASE WHEN c.relkind IN ('r','p','v','m','f') THEN pg_catalog.has_table_privilege(r.oid,c.oid,v.privilege) ELSE FALSE END) AS broad_table_acl,
(SELECT count(*) FROM roles r CROSS JOIN pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND CASE WHEN c.relkind='S' THEN pg_catalog.has_sequence_privilege(r.oid,c.oid,'USAGE,SELECT,UPDATE') ELSE FALSE END) AS sequence_acl,
(SELECT encode(sha256(convert_to(jsonb_agg(to_jsonb(x) ORDER BY x.relname)::text,'UTF8')),'hex') FROM (WITH wanted(relname) AS (VALUES ('auth_user'),('core_basepatientprofile'),('core_d1webauthnceremony'),('core_d1webauthncredential'),('core_d1accountbirth'),('core_d1productinitialconsumption'),('core_d1vaultinventory'),('core_d1provisionoperation'),('core_d1sessionchallenge'),('core_aiconsentreceipt'),('core_aimediaconsentgrant'),('core_auditlog'),('core_accountrightsoperation'),('core_authabusebucket')),
rels AS (SELECT w.relname,c.oid,c.relowner,c.relkind,c.relrowsecurity,c.relforcerowsecurity,c.relacl FROM wanted w LEFT JOIN pg_catalog.pg_class c ON c.oid=pg_catalog.to_regclass('public.'||w.relname))
SELECT r.relname,r.oid,r.relowner,r.relkind,r.relrowsecurity,r.relforcerowsecurity,
(SELECT COALESCE(jsonb_agg(jsonb_build_array(p.polname,p.polcmd,p.polpermissive,p.polroles::oid[],pg_catalog.pg_get_expr(p.polqual,p.polrelid),pg_catalog.pg_get_expr(p.polwithcheck,p.polrelid)) ORDER BY p.polname),'[]'::jsonb) FROM pg_catalog.pg_policy p WHERE p.polrelid=r.oid) policies,
(SELECT COALESCE(jsonb_agg(jsonb_build_array(t.tgname,t.tgtype,t.tgenabled,t.tgisinternal,t.tgdeferrable,t.tginitdeferred,t.tgconstraint<>0,t.tgnargs,ARRAY(SELECT a.attname::text FROM pg_catalog.pg_attribute a WHERE a.attrelid=t.tgrelid AND a.attnum=ANY(t.tgattr::smallint[]) ORDER BY a.attname::text),pg_catalog.pg_get_expr(t.tgqual,t.tgrelid),p.proname,pn.nspname,p.proowner,p.pronargs,p.prorettype='pg_catalog.trigger'::regtype,p.prosecdef,l.lanname,p.proconfig,p.prosrc) ORDER BY t.tgname),'[]'::jsonb) FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid JOIN pg_catalog.pg_namespace pn ON pn.oid=p.pronamespace JOIN pg_catalog.pg_language l ON l.oid=p.prolang WHERE t.tgrelid=r.oid AND NOT t.tgisinternal) triggers
FROM rels r ORDER BY r.relname) x) AS runtime_scope_db_sha,
(SELECT count(*) FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal AND c.relname NOT IN ('core_d1_erasure_r2_receipt','core_d1_erasure_r2_audit')) AS public_triggers,
(SELECT jsonb_agg(jsonb_build_array(c.label,p.auth_token_version,b.provision_started) ORDER BY c.label) FROM (SELECT id,CASE encode(sha256(convert_to(lower(btrim(email)),'UTF8')),'hex') WHEN 'd4b15d1b437f5305345d80c63be7fba538e67764c4a03204dbda44563942d6c7' THEN 'A' WHEN '688225bf783b688faf78e7391c523c5f98e38160441178f247c7e8d52ba721fa' THEN 'B' END AS label FROM public.auth_user WHERE encode(sha256(convert_to(lower(btrim(email)),'UTF8')),'hex') IN ('d4b15d1b437f5305345d80c63be7fba538e67764c4a03204dbda44563942d6c7','688225bf783b688faf78e7391c523c5f98e38160441178f247c7e8d52ba721fa')) c JOIN public.core_basepatientprofile p ON p.patient_id=c.id JOIN public.core_d1accountbirth b ON b.owner_id=c.id AND b.profile_anchor=p.id) AS pair_versions,
(SELECT count(*) FROM public.core_accountrightsoperation) AS rights_operations) s"""
CATALOG_SQL="""SELECT encode(sha256(convert_to(jsonb_agg(to_jsonb(x) ORDER BY x.name)::text,'UTF8')),'hex')
      FROM (SELECT c.relname AS name,c.oid,c.relowner,c.relkind,c.relrowsecurity,c.relforcerowsecurity,
          COALESCE(to_jsonb(c.relacl),'[]'::jsonb) AS acl,
          (SELECT COALESCE(jsonb_agg(jsonb_build_array(a.attname,a.atttypid,a.attnotnull,a.attidentity,a.attacl)
             ORDER BY a.attnum),'[]'::jsonb) FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped) cols,
          (SELECT COALESCE(jsonb_agg(jsonb_build_array(conname,contype,pg_get_constraintdef(oid)) ORDER BY conname),'[]'::jsonb)
             FROM pg_constraint WHERE conrelid=c.oid) constraints,
          (SELECT COALESCE(jsonb_agg(jsonb_build_array(polname,polcmd,polpermissive,polroles,
                 pg_get_expr(polqual,polrelid),pg_get_expr(polwithcheck,polrelid)) ORDER BY polname),'[]'::jsonb)
             FROM pg_policy WHERE polrelid=c.oid) policies,
          (SELECT COALESCE(jsonb_agg(jsonb_build_array(tgname,tgenabled,pg_get_triggerdef(t.oid),p.oid,
             p.prosecdef,p.proowner,p.proacl,pg_get_functiondef(p.oid)) ORDER BY tgname),'[]'::jsonb)
             FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid WHERE tgrelid=c.oid AND NOT t.tgisinternal) triggers
         FROM pg_class c WHERE c.relnamespace='public'::regnamespace AND c.oid=ANY(ARRAY[286736,286781,286720,286735,286780]::oid[])) x"""

def _phase(s):
    global LAST_STAGE
    LAST_STAGE=s

def _need(ok):
    if ok is not True:raise RuntimeError('D1_0036_GUARD_REFUSED')

def _expected():
    _need(len(PLAN)==39 and hashlib.sha256(json.dumps(PLAN,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()==PLAN_SHA)
    cols={r:set() for r in ROLES}
    seq={r:set() for r in ROLES}
    policies=[]
    functions={}
    for sql in PLAN:
        m=re.fullmatch(r'GRANT (SELECT|INSERT|UPDATE) \(([a-z_,]+)\) ON TABLE public\.([a-z0-9_]+) TO ([a-z0-9_]+)',sql)
        if m:
            _need(m[3] in TABLES and m[4] in ROLES and m[4]!='iamina_d1_erase_worker_b_v1')
            cols[m[4]].update((m[3],c,m[1]) for c in m[2].split(','))
        q=re.fullmatch(r'GRANT USAGE ON SEQUENCE public\.([a-z0-9_]+) TO ([a-z0-9_]+)',sql)
        if q:
            _need(q[1] in SEQUENCES and q[2] in ROLES)
            seq[q[2]].add((q[1],'USAGE'))
        p=re.match(r'CREATE POLICY ([a-z0-9_]+) ON public\.([a-z0-9_]+) FOR (SELECT|INSERT|UPDATE) TO ([a-z0-9_]+) ',sql)
        if p:
            _need(p[2] in TABLES and p[4] in ROLES)
            policies.append((p[1],TABLES[p[2]],{'SELECT':'r','INSERT':'a','UPDATE':'w'}[p[3]],ROLES[p[4]],' USING ' in sql,' WITH CHECK ' in sql))
        if sql.startswith('CREATE FUNCTION '):
            f=sql.split('public.',1)[1].split('()',1)[0]
            _need(f in {'d1_r2_receipt_stage_guard','d1_r2_audit_stage_guard'})
            functions[f]=sql.split('$r2$')[1]
    _need(len(policies)==15 and len(functions)==2 and not cols['iamina_d1_erase_worker_b_v1'] and not seq['iamina_d1_erase_worker_b_v1'])
    return cols,seq,sorted(policies),functions

def _old(cur,core,ledger,later):
    cur.execute("""SELECT (SELECT count(*) FROM public.django_migrations),
        (SELECT count(*) FROM public.django_migrations WHERE app='core'),
        (SELECT count(*) FROM public.django_migrations WHERE app='core' AND name>='0035'),
        (SELECT count(*) FROM public.django_migrations WHERE app='core' AND name='0035_d1_erasure_r2_dormant_schema')""")
    _need(cur.fetchone()==(ledger,core,later,1))
    cur.execute(SNAPSHOT_SQL);_need(cur.fetchone()==(OLD_DIGEST,))
    old=import_module('core.migrations.0034_d1_account_rights_product_review')
    _need(old._sha(old.runtime_scope_rows(cur))==OLD_SCOPE)
    cur.execute("""SELECT (SELECT count(*) FROM public.core_d1_erasure_r2_receipt),
       (SELECT count(*) FROM public.core_d1_erasure_r2_audit),
       (SELECT count(*) FROM public.core_d1_erasure_r2_evidence)""")
    _need(cur.fetchone()==(0,0,0))

def _roles(cur,cols,seq):
    for role,oid in sorted(ROLES.items()):
        cur.execute("""SELECT r.oid,r.rolcanlogin,r.rolsuper,r.rolinherit,r.rolcreaterole,r.rolcreatedb,
          r.rolreplication,r.rolbypassrls,r.rolconnlimit,r.rolconfig IS NULL,a.rolpassword IS NULL
          FROM pg_roles r JOIN pg_authid a ON a.oid=r.oid WHERE r.rolname=%s""",[role])
        _need(cur.fetchone()==(oid,False,False,False,False,False,False,False,-1,True,True))
        cur.execute("SELECT roleid,member,grantor,admin_option,inherit_option,set_option FROM pg_auth_members WHERE roleid=%s OR member=%s",[oid,oid])
        _need(cur.fetchall()==[(oid,16390,10,True,False,False)])
        cur.execute("SELECT count(*) FROM pg_stat_activity WHERE usesysid=%s",[oid]);_need(cur.fetchone()==(0,))
        cur.execute("""SELECT n.nspname,c.relname,v.privilege FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            CROSS JOIN (VALUES('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE'),('REFERENCES'),('TRIGGER')) v(privilege)
            WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
            AND CASE WHEN c.relkind IN ('r','p','v','m','f') THEN has_table_privilege(%s::oid,c.oid,v.privilege) ELSE FALSE END""",[oid])
        _need(cur.fetchall()==[])
        cur.execute("""SELECT n.nspname,c.relname,a.attname,v.privilege FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace CROSS JOIN (VALUES('SELECT'),('INSERT'),('UPDATE'),('REFERENCES')) v(privilege)
            WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND a.attnum>0 AND NOT a.attisdropped
            AND CASE WHEN c.relkind IN ('r','p','v','m','f') THEN has_column_privilege(%s::oid,c.oid,a.attnum,v.privilege) ELSE FALSE END""",[oid])
        actual=cur.fetchall();expected={('public',*x) for x in cols[role]}
        _need(len(actual)==len(expected) and set(actual)==expected)
        cur.execute("""SELECT n.nspname,c.relname,a.attname,x.privilege_type,x.is_grantable FROM pg_attribute a
           JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace
           CROSS JOIN LATERAL aclexplode(a.attacl) x WHERE x.grantee=%s""",[oid])
        direct=cur.fetchall();_need(len(direct)==len(expected) and set(direct)=={(*x,False) for x in expected})
        cur.execute("""SELECT n.nspname,c.relname,v.privilege FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            CROSS JOIN (VALUES('USAGE'),('SELECT'),('UPDATE')) v(privilege)
            WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
            AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(%s::oid,c.oid,v.privilege) ELSE FALSE END""",[oid])
        actual=cur.fetchall();expected={('public',*x) for x in seq[role]}
        _need(len(actual)==len(expected) and set(actual)==expected)
        cur.execute("""SELECT n.nspname,c.relname,x.privilege_type,x.is_grantable FROM pg_class c
           JOIN pg_namespace n ON n.oid=c.relnamespace CROSS JOIN LATERAL aclexplode(c.relacl) x
           WHERE x.grantee=%s""",[oid])
        direct=cur.fetchall();_need(len(direct)==len(expected) and set(direct)=={(*x,False) for x in expected})
        cur.execute("""SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
            WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND p.prosecdef
            AND has_function_privilege(%s::oid,p.oid,'EXECUTE')""",[oid]);_need(cur.fetchone()==(0,))

def _objects(cur,policies,functions,installed):
    cur.execute("""SELECT relname,oid,relowner,relrowsecurity,relforcerowsecurity FROM pg_class
      WHERE relnamespace='public'::regnamespace AND relname=ANY(%s) ORDER BY relname""",[list(TABLES)])
    _need(cur.fetchall()==[(n,TABLES[n],16390,True,False) for n in sorted(TABLES)])
    cur.execute("""SELECT relname,oid,relowner,relkind FROM pg_class
      WHERE relnamespace='public'::regnamespace AND relname=ANY(%s) ORDER BY relname""",[list(SEQUENCES)])
    _need(cur.fetchall()==[(n,SEQUENCES[n],16390,'S') for n in sorted(SEQUENCES)])
    cur.execute("""SELECT polname,polrelid,polcmd,polroles,polpermissive,polqual IS NOT NULL,polwithcheck IS NOT NULL
      FROM pg_policy WHERE polrelid=ANY(%s::oid[]) ORDER BY polname""",[list(TABLES.values())])
    actual=cur.fetchall()
    expected=[(n,t,cmd,[role],True,qual,chk) for n,t,cmd,role,qual,chk in policies]
    _need(sorted(actual,key=lambda row:row[0])==(expected if installed else []))
    cur.execute("""SELECT p.proname,p.prosrc,p.prosecdef,p.proowner,p.proconfig,
        (SELECT count(*) FROM aclexplode(p.proacl) x WHERE x.grantee<>p.proowner)
        FROM pg_proc p WHERE p.pronamespace='public'::regnamespace AND p.proname=ANY(%s) ORDER BY p.proname""",[list(functions)])
    actual=cur.fetchall()
    expected=[(n,functions[n],False,16390,['search_path=pg_catalog'],0) for n in sorted(functions)]
    _need(actual==(expected if installed else []))
    cur.execute("""SELECT tgname,tgrelid,tgtype,tgenabled FROM pg_trigger
      WHERE tgrelid=ANY(%s::oid[]) AND NOT tgisinternal ORDER BY tgname""",[list(TABLES.values())])
    _need(cur.fetchall()==([('d1_r2_audit_stage_guard',TABLES['core_d1_erasure_r2_audit'],7,'O'),
        ('d1_r2_receipt_stage_guard',TABLES['core_d1_erasure_r2_receipt'],23,'O')] if installed else []))
    cur.execute("""SELECT count(*) FROM pg_class c,LATERAL aclexplode(c.relacl) x
         WHERE c.oid=ANY(%s::oid[]) AND x.grantee=0""",[list(TABLES.values())+list(SEQUENCES.values())])
    _need(cur.fetchone()==(0,))

def verify_pre(cur):
    _phase('pre_catalog')
    cur.execute("SELECT clock_timestamp()<%s::timestamptz,pg_current_wal_lsn()>=%s::pg_lsn",[BACKUP_EXPIRES,BACKUP_LSN])
    _need(cur.fetchone()==(True,True))
    _old(cur,35,83,1)
    cur.execute(CATALOG_SQL);_need(cur.fetchone()==(PRE_CATALOG,))
    cols,seq,policies,functions=_expected()
    _roles(cur,{r:set() for r in ROLES},{r:set() for r in ROLES})
    _objects(cur,policies,functions,False)

def verify_post(cur,core,ledger,later):
    _phase('post_catalog')
    _old(cur,core,ledger,later)
    cols,seq,policies,functions=_expected()
    _roles(cur,cols,seq)
    _objects(cur,policies,functions,True)
    cur.execute(CATALOG_SQL);digest=cur.fetchone()[0]
    _need(type(digest) is str and re.fullmatch('[0-9a-f]{64}',digest) is not None and digest!=PRE_CATALOG)
    return digest

def install(apps,schema_editor):
    _phase('admission')
    _need(APPLY_APPROVED is True)
    conn=schema_editor.connection
    _need(conn.vendor=='postgresql' and conn.in_atomic_block and not conn.get_autocommit() and conn.features.can_rollback_ddl)
    params=conn.connection.get_dsn_parameters()
    _need(params.get('dbname')=='neondb' and params.get('sslmode')=='verify-full' and params.get('channel_binding')=='require'
          and hashlib.sha256((params['host']+'\n'+params['dbname']).encode()).hexdigest()==TARGET_SHA)
    with conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='5s'");cur.execute("SET LOCAL statement_timeout='45s'")
        cur.execute("SELECT current_user,session_user,NOT pg_is_in_recovery(),current_setting('session_replication_role')")
        _need(cur.fetchone()==('neondb_owner','neondb_owner',True,'origin'))
        cur.execute("""LOCK TABLE public.auth_user,public.core_accountrightsoperation,public.core_aiconsentreceipt,
         public.core_aimediaconsentgrant,public.core_auditlog,public.core_authabusebucket,public.core_basepatientprofile,
         public.core_d1accountbirth,public.core_d1productinitialconsumption,public.core_d1provisionoperation,
         public.core_d1sessionchallenge,public.core_d1vaultinventory,public.core_d1webauthnceremony,
         public.core_d1webauthncredential IN SHARE MODE""")
        cur.execute("""LOCK TABLE public.core_d1_erasure_r2_receipt,public.core_d1_erasure_r2_audit,
         public.core_d1_erasure_r2_evidence IN SHARE ROW EXCLUSIVE MODE""")
        verify_pre(cur)
    for i,sql in enumerate(PLAN):
        _phase('ddl_'+str(i+1));schema_editor.execute(sql)
    with conn.cursor() as cur:verify_post(cur,35,83,1)
    _phase('complete')

def reverse_refused(apps,schema_editor):
    raise RuntimeError('D1_0036_REVERSE_SEPARATE_AUTHORITY_REQUIRED')

class Migration(migrations.Migration):
    atomic=True
    dependencies=[('core','0035_d1_erasure_r2_dormant_schema')]
    operations=[migrations.RunPython(install,reverse_refused)]
