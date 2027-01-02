"""D1 R2 isolated receipt schema and dormant role candidate, NOT authorized.

No existing product table, policy, trigger or grant is changed here.
Source gate is false; actual scope binding/review and owner approval required.
No provider or backup action. Reverse requires separately approved policy.
"""
from django.db import migrations

SCHEMA_APPROVED = True
EXACT_TARGET_BOUND = True
FRESH_BACKUP_ATTESTATION_BOUND = True
BACKUP_ID = 'br-misty-sun-b10oyfnu'
BACKUP_PARENT = 'br-fragrant-frost-b1lbdfzs'
BACKUP_LSN = '0/3B57200'
BACKUP_OBSERVED_AT = '2027-01-01T09:08:05.911822+00:00'
BACKUP_EXPIRES_AT = '2027-01-01T10:08:05.911822+00:00'
EXPECTED_SNAPSHOT = '729398ca4423015cdc6d6cda5c700e5889dbc0023c3ed34b43f72e0d82735fac'
SNAPSHOT_SQL = """SELECT encode(sha256(convert_to(to_jsonb(s)::text,'UTF8')),'hex') FROM (WITH roles AS (SELECT oid,rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil,rolconfig IS NULL AS config_clear FROM pg_catalog.pg_roles WHERE rolname IN ('iamina_d1_registrar_v1','iamina_d1_rate_v1','iamina_d1_native_v1','iamina_d1_rights_v1'))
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
(SELECT count(*) FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal) AS public_triggers,
(SELECT jsonb_agg(jsonb_build_array(c.label,p.auth_token_version,b.provision_started) ORDER BY c.label) FROM (SELECT id,CASE encode(sha256(convert_to(lower(btrim(email)),'UTF8')),'hex') WHEN 'd4b15d1b437f5305345d80c63be7fba538e67764c4a03204dbda44563942d6c7' THEN 'A' WHEN '688225bf783b688faf78e7391c523c5f98e38160441178f247c7e8d52ba721fa' THEN 'B' END AS label FROM public.auth_user WHERE encode(sha256(convert_to(lower(btrim(email)),'UTF8')),'hex') IN ('d4b15d1b437f5305345d80c63be7fba538e67764c4a03204dbda44563942d6c7','688225bf783b688faf78e7391c523c5f98e38160441178f247c7e8d52ba721fa')) c JOIN public.core_basepatientprofile p ON p.patient_id=c.id JOIN public.core_d1accountbirth b ON b.owner_id=c.id AND b.profile_anchor=p.id) AS pair_versions,
(SELECT count(*) FROM public.core_accountrightsoperation) AS rights_operations) s"""

EXPECTED_CORE = 34
EXPECTED_LEDGER = 82
EXPECTED_DIRECT_TARGET_SHA = "16c0f47d83b17bbbf2746fd334d7a5b52d3130e904f7e725f8ec290ca81fcd9b"
EXPECTED_RUNTIME_SCOPE = "eb853fcd0a16034626b489f853781afdca2854fefe232d1fed091085a01071d1"
ROLES = ("iamina_d1_erase_request_b_v1", "iamina_d1_erase_worker_b_v1",
         "iamina_d1_erase_finality_b_v1", "iamina_d1_erase_status_v1", "iamina_d1_erase_evidence_v1")

DDL = (
"""CREATE TABLE public.core_d1_erasure_r2_evidence (
 reference uuid PRIMARY KEY,
 operation uuid NOT NULL,
 scope_slot text NOT NULL CHECK (scope_slot='SYNTHETIC_B_V1'),
 kind text NOT NULL,
 payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object' AND octet_length(payload::text)<=4096),
 signature bytea NOT NULL CHECK (octet_length(signature)=64),
 payload_digest char(64) NOT NULL CHECK (payload_digest ~ '^[0-9a-f]{64}$'),
 observed_at timestamptz NOT NULL,
 expires_at timestamptz NOT NULL CHECK (expires_at>observed_at AND expires_at<=observed_at+interval '720 hours'),
 UNIQUE(operation,kind),
 CHECK (reference<>operation)
)""",
"ALTER TABLE public.core_d1_erasure_r2_evidence ENABLE ROW LEVEL SECURITY",
"REVOKE ALL ON TABLE public.core_d1_erasure_r2_evidence FROM PUBLIC",
"""CREATE TABLE public.core_d1_erasure_r2_receipt (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 operation uuid NOT NULL UNIQUE,
 scope_slot text NOT NULL UNIQUE CHECK (scope_slot='SYNTHETIC_B_V1'),
 policy text NOT NULL CHECK (policy='D1_R2_SYNTHETIC_B_30D'),
 stage text NOT NULL CHECK (stage IN ('PENDING_CUSTODY','PENDING_LOCAL','PENDING_TERMINAL','TERMINAL_DISPATCHED','REVIEW_REQUIRED','COMPLETED')),
 revision integer NOT NULL CHECK (revision>=0),
 requested_at timestamptz NOT NULL,
 capability_expires_at timestamptz NOT NULL CHECK (capability_expires_at=requested_at+interval '720 hours'),
 capability_digest char(64) NOT NULL CHECK (capability_digest ~ '^[0-9a-f]{64}$'),
 a_witness_digest char(64) NOT NULL CHECK (a_witness_digest ~ '^[0-9a-f]{64}$'),
 request_ref uuid NOT NULL UNIQUE,
 manifest_ref uuid NOT NULL,
 owner_evidence_ref uuid NOT NULL,
 native_provider_evidence_ref uuid NOT NULL,
 backup_restriction_ref uuid NOT NULL,
 custody_ref uuid UNIQUE,
 custody_at timestamptz,
 local_disposition_ref uuid UNIQUE,
 local_disposition_at timestamptz,
 terminal_authorization_ref uuid UNIQUE,
 terminal_dispatch_ref uuid UNIQUE,
 terminal_dispatch_at timestamptz,
 completion_proof_digest char(64) CHECK (completion_proof_digest IS NULL OR completion_proof_digest ~ '^[0-9a-f]{64}$'),
 final_proof jsonb,
 completed_at timestamptz,
 receipt_retention_until timestamptz,
 CHECK ((custody_ref IS NULL)=(custody_at IS NULL)),
 CHECK ((local_disposition_ref IS NULL)=(local_disposition_at IS NULL)),
 CHECK ((terminal_authorization_ref IS NULL)=(terminal_dispatch_ref IS NULL)),
 CHECK ((terminal_dispatch_ref IS NULL)=(terminal_dispatch_at IS NULL)),
 CHECK (custody_at IS NULL OR (custody_at>=requested_at AND custody_at<capability_expires_at)),
 CHECK (local_disposition_at IS NULL OR (local_disposition_at>=custody_at AND local_disposition_at<capability_expires_at)),
 CHECK (terminal_dispatch_at IS NULL OR (terminal_dispatch_at>=local_disposition_at AND terminal_dispatch_at<capability_expires_at)),
 CHECK (completed_at IS NULL OR (completed_at>=terminal_dispatch_at AND completed_at<capability_expires_at)),
 CHECK (operation<>'00000000-0000-0000-0000-000000000000'::uuid AND request_ref<>'00000000-0000-0000-0000-000000000000'::uuid AND manifest_ref<>'00000000-0000-0000-0000-000000000000'::uuid AND owner_evidence_ref<>'00000000-0000-0000-0000-000000000000'::uuid AND native_provider_evidence_ref<>'00000000-0000-0000-0000-000000000000'::uuid AND backup_restriction_ref<>'00000000-0000-0000-0000-000000000000'::uuid),
 CHECK ((stage='COMPLETED')=(completed_at IS NOT NULL)),
 CHECK ((stage='COMPLETED')=(completion_proof_digest IS NOT NULL)),
 CHECK ((stage='COMPLETED')=(final_proof IS NOT NULL)),
 CHECK ((stage='COMPLETED')=(receipt_retention_until IS NOT NULL)),
 CHECK (receipt_retention_until IS NULL OR receipt_retention_until=completed_at+interval '720 hours'),
 CHECK ((stage='PENDING_CUSTODY' AND custody_ref IS NULL AND local_disposition_ref IS NULL AND terminal_dispatch_ref IS NULL)
     OR (stage='PENDING_LOCAL' AND custody_ref IS NOT NULL AND local_disposition_ref IS NULL AND terminal_dispatch_ref IS NULL)
     OR (stage='PENDING_TERMINAL' AND custody_ref IS NOT NULL AND local_disposition_ref IS NOT NULL AND terminal_dispatch_ref IS NULL)
     OR (stage IN ('TERMINAL_DISPATCHED','REVIEW_REQUIRED','COMPLETED') AND custody_ref IS NOT NULL AND local_disposition_ref IS NOT NULL AND terminal_dispatch_ref IS NOT NULL))
)""",
"""CREATE TABLE public.core_d1_erasure_r2_audit (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 receipt_id bigint NOT NULL REFERENCES public.core_d1_erasure_r2_receipt(id) ON DELETE RESTRICT,
 event text NOT NULL CHECK (event IN ('PENDING_COMMITTED','CUSTODY_VERIFIED','LOCAL_DISPOSITION_VERIFIED','DISPATCH_RESERVED','TERMINAL_COMMIT_AUDITED','REVIEW_REQUIRED','FINALITY_VERIFIED')),
 evidence_ref uuid NOT NULL UNIQUE,
 actor_evidence_ref uuid,
 occurred_at timestamptz NOT NULL,
 UNIQUE (receipt_id,event)
)""",
"ALTER TABLE public.core_d1_erasure_r2_receipt ENABLE ROW LEVEL SECURITY",
"ALTER TABLE public.core_d1_erasure_r2_audit ENABLE ROW LEVEL SECURITY",
"REVOKE ALL ON TABLE public.core_d1_erasure_r2_receipt FROM PUBLIC",
"REVOKE ALL ON TABLE public.core_d1_erasure_r2_audit FROM PUBLIC",
"REVOKE ALL ON SEQUENCE public.core_d1_erasure_r2_receipt_id_seq FROM PUBLIC",
"REVOKE ALL ON SEQUENCE public.core_d1_erasure_r2_audit_id_seq FROM PUBLIC",
)

LAST_STAGE = 'entry'

def _phase(name):
    global LAST_STAGE
    LAST_STAGE=name

def _need(ok):
    if ok is not True:
        raise RuntimeError("D1_R2_SCHEMA_BINDING_REFUSED")

def _backup_and_snapshot(cur):
    # Metadata was verified against the provider; SQL separately verifies a fresh
    # canonical snapshot and its WAL ancestry. No restore or provider call here.
    _need(BACKUP_ID=='br-misty-sun-b10oyfnu' and BACKUP_PARENT=='br-fragrant-frost-b1lbdfzs')
    cur.execute("""SELECT clock_timestamp()>=%s::timestamptz,
        clock_timestamp()<%s::timestamptz,pg_current_wal_lsn()>=%s::pg_lsn""",
        [BACKUP_OBSERVED_AT,BACKUP_EXPIRES_AT,BACKUP_LSN])
    _need(cur.fetchone()==(True,True,True))
    cur.execute(SNAPSHOT_SQL)
    _need(cur.fetchone()==(EXPECTED_SNAPSHOT,))
    cur.execute("""SELECT b.owner_id,
      (SELECT count(*) FROM public.core_d1webauthncredential c WHERE c.owner_id=b.owner_id),
      (SELECT count(*) FROM public.core_d1productinitialconsumption c WHERE c.owner_id=b.owner_id)
      FROM public.core_d1accountbirth b WHERE b.owner_id IN (200,201) ORDER BY b.owner_id""")
    _need(cur.fetchall()==[(200,1,1),(201,1,1)])

def install_dormant(apps,schema_editor):
    _phase('source_flags')
    _need(SCHEMA_APPROVED is True and EXACT_TARGET_BOUND is True
          and FRESH_BACKUP_ATTESTATION_BOUND is True)
    conn=schema_editor.connection
    _need(conn.vendor=="postgresql" and conn.in_atomic_block and
          not conn.get_autocommit() and conn.features.can_rollback_ddl)
    from hashlib import sha256
    _phase('connection_identity')
    params=conn.connection.get_dsn_parameters()
    _need(type(params.get('host')) is str and params.get('dbname')=='neondb'
          and params.get('sslmode')=='verify-full' and params.get('channel_binding')=='require'
          and sha256((params['host']+'\n'+params['dbname']).encode('ascii')).hexdigest()==EXPECTED_DIRECT_TARGET_SHA)
    from importlib import import_module
    old=import_module("core.migrations.0034_d1_account_rights_product_review")
    with conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='5s'")
        cur.execute("SET LOCAL statement_timeout='45s'")
        cur.execute("""LOCK TABLE public.auth_user,public.core_accountrightsoperation,
            public.core_aiconsentreceipt,public.core_aimediaconsentgrant,public.core_auditlog,
            public.core_authabusebucket,public.core_basepatientprofile,public.core_d1accountbirth,
            public.core_d1productinitialconsumption,public.core_d1provisionoperation,
            public.core_d1sessionchallenge,public.core_d1vaultinventory,public.core_d1webauthnceremony,
            public.core_d1webauthncredential IN SHARE MODE""")
        _phase('pre_snapshot')
        _backup_and_snapshot(cur)
        _phase('pre_identity_ledger')
        cur.execute("""SELECT current_database(),CURRENT_USER,SESSION_USER,
            NOT pg_is_in_recovery(),current_setting('session_replication_role'),
            (SELECT count(*) FROM public.django_migrations),
            (SELECT count(*) FROM public.django_migrations WHERE app='core')""")
        _need(cur.fetchone()==("neondb","neondb_owner","neondb_owner",True,"origin",
                               EXPECTED_LEDGER,EXPECTED_CORE))
        _phase('pre_runtime_scope')
        _need(old._sha(old.runtime_scope_rows(cur))==EXPECTED_RUNTIME_SCOPE)
        _phase('pre_roles')
        cur.execute("""SELECT rolname,rolcanlogin,rolconnlimit FROM pg_roles WHERE
            rolname IN ('iamina_d1_registrar_v1','iamina_d1_rate_v1',
                        'iamina_d1_native_v1','iamina_d1_rights_v1') ORDER BY rolname""")
        _need(cur.fetchall()==[
            ("iamina_d1_native_v1",False,-1),("iamina_d1_rate_v1",False,-1),
            ("iamina_d1_registrar_v1",False,-1),("iamina_d1_rights_v1",False,-1)])
        cur.execute("SELECT count(*) FROM pg_stat_activity WHERE usename IN ('iamina_d1_registrar_v1','iamina_d1_rate_v1','iamina_d1_native_v1','iamina_d1_rights_v1')")
        _need(cur.fetchone()==(0,))
        cur.execute("SELECT count(*) FROM pg_roles WHERE rolname=ANY(%s)",[list(ROLES)])
        _need(cur.fetchone()==(0,))
        _phase('pre_collision')
        cur.execute("""SELECT to_regclass('public.core_d1_erasure_r2_receipt'),
                       to_regclass('public.core_d1_erasure_r2_audit'),to_regclass('public.core_d1_erasure_r2_evidence')""")
        _need(cur.fetchone()==(None,None,None))
        _phase('pre_births')
        # Recheck actual A/B prior committed, no clinical content.
        cur.execute("""SELECT b.owner_id, count(*),bool_and(b.provision_started AND NOT b.held)
              FROM public.core_d1accountbirth b WHERE b.owner_id IN (200,201)
              GROUP BY b.owner_id ORDER BY b.owner_id""")
        _need(cur.fetchall()==[(200,1,True),(201,1,True)])
    for index,sql in enumerate(DDL):
        _phase('ddl_'+str(index+1))
        schema_editor.execute(sql)
    # Roles dormant with NO grants. Existing 0034 effective ACL and policy exact.
    for index,role in enumerate(ROLES):
        _phase('role_create_'+str(index+1))
        schema_editor.execute("CREATE ROLE "+role+" NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT -1")
    with conn.cursor() as cur:
        _phase('post_runtime_scope')
        _need(old._sha(old.runtime_scope_rows(cur))==EXPECTED_RUNTIME_SCOPE)
        _phase('post_role_flags')
        cur.execute("""SELECT oid,rolname,rolcanlogin,rolsuper,rolinherit,rolcreaterole,
            rolcreatedb,rolreplication,rolbypassrls,rolconnlimit,rolconfig IS NULL
            FROM pg_roles WHERE rolname=ANY(%s) ORDER BY rolname""",[list(ROLES)])
        rows=cur.fetchall()
        _phase('post_role_passwords')
        cur.execute("SELECT count(*) FROM pg_authid WHERE rolname=ANY(%s) AND rolpassword IS NOT NULL",[list(ROLES)])
        _need(cur.fetchone()==(0,))
        _need(len(rows)==5 and all(type(x[0]) is int and x[0]>0
            and x[1] in ROLES and x[2:]==(False,False,False,False,False,False,False,-1,True)
            for x in rows))
        for index,row in enumerate(rows):
            _phase('post_role_membership_'+str(index+1))
            old._role_membership(cur,row[0])
            _phase('post_role_effective_'+str(index+1))
            old._verify_role_effective(cur,row[0],{})
        _phase('post_table_acl')
        cur.execute("""SELECT c.relname,c.relowner,c.relrowsecurity,c.relforcerowsecurity,
            (SELECT count(*) FROM aclexplode(c.relacl) a WHERE a.grantee<>c.relowner)
            FROM pg_class c WHERE c.oid IN
              ('public.core_d1_erasure_r2_receipt'::regclass,
               'public.core_d1_erasure_r2_audit'::regclass,'public.core_d1_erasure_r2_evidence'::regclass) ORDER BY c.relname""")
        _need(cur.fetchall()==[("core_d1_erasure_r2_audit",16390,True,False,0),
                               ("core_d1_erasure_r2_evidence",16390,True,False,0),
                               ("core_d1_erasure_r2_receipt",16390,True,False,0)])

        _phase('post_sequence_acl')
        cur.execute("""SELECT c.relname,c.relowner,c.relkind,
            (SELECT count(*) FROM aclexplode(COALESCE(c.relacl,acldefault('s',c.relowner))) a WHERE a.grantee<>c.relowner)
            FROM pg_class c WHERE c.oid IN
             ('public.core_d1_erasure_r2_receipt_id_seq'::regclass,
              'public.core_d1_erasure_r2_audit_id_seq'::regclass) ORDER BY c.relname""")
        _need(cur.fetchall()==[("core_d1_erasure_r2_audit_id_seq",16390,'S',0),
                               ("core_d1_erasure_r2_receipt_id_seq",16390,'S',0)])
        _phase('post_snapshot')
        _backup_and_snapshot(cur)
        _phase('schema_complete')

def reverse_refused(apps,schema_editor):
    raise RuntimeError("D1_R2_SCHEMA_REVERSE_REQUIRES_SEPARATE_POLICY")

class Migration(migrations.Migration):
    atomic=True
    dependencies=[("core","0034_d1_account_rights_product_review")]
    operations=[migrations.RunPython(install_dormant,reverse_refused)]
