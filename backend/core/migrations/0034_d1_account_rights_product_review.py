"""Atomic protected Review product authority 0034, source-only UNBOUND.
Two genuine registrar births must exist before separately approved binding.
No public admission, no account creation, no active role or credential here.
"""
import base64
import zlib
import hashlib
import json
import re
import sys
import uuid
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q

BOUND_REVISION_APPROVED = True
OWNER_PAIR = ((200, "506e20e9-3111-442b-92e3-be142c8050be"), (201, "31424019-8b95-4b9e-8d35-3d9c1f91d930"))  # exact two synthetic protected accounts only
OWNER = 16390
REGISTRAR_OID = 212992
RATE_OID = 237568
REGISTRAR_ROLE = "iamina_d1_registrar_v1"
RATE_ROLE = "iamina_d1_rate_v1"
NATIVE_ROLE = "iamina_d1_native_v1"
RIGHTS_ROLE = "iamina_d1_rights_v1"
ORIGIN = "https://iamina-review.vercel.app"
PRE_CATALOG_SHA256 = "a2044b360a2d978dfb89e85db5d0ff733b2d238835f65f53e249fcdd1b834d8f"
PRE_CATALOG_B64 = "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"
CATALOG_SQL = r"""WITH wanted(relname) AS (VALUES ('auth_user'),('core_basepatientprofile'),('core_d1webauthnceremony'),('core_d1webauthncredential'),('core_d1accountbirth'),('core_d1productinitialconsumption'),('core_d1vaultinventory'),('core_d1provisionoperation'),('core_d1sessionchallenge'),('core_aiconsentreceipt'),('core_aimediaconsentgrant'),('core_auditlog'),('core_accountrightsoperation'),('core_authabusebucket')),
rels AS (SELECT w.relname,c.oid,c.relowner,c.relkind,c.relrowsecurity,c.relforcerowsecurity,c.relacl FROM wanted w LEFT JOIN pg_catalog.pg_class c ON c.oid=pg_catalog.to_regclass('public.'||w.relname))
SELECT r.relname,r.oid,r.relowner,r.relkind,r.relrowsecurity,r.relforcerowsecurity,
(SELECT COALESCE(jsonb_agg(jsonb_build_array(x.grantee,x.grantor,x.privilege_type,x.is_grantable) ORDER BY x.grantee,x.grantor,x.privilege_type),'[]'::jsonb) FROM pg_catalog.aclexplode(r.relacl) x) rel_acl,
(SELECT COALESCE(jsonb_agg(jsonb_build_array(a.attname,pg_catalog.format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attidentity,a.attgenerated,pg_catalog.pg_get_expr(d.adbin,d.adrelid),CASE WHEN a.attname='id' THEN pg_catalog.pg_get_serial_sequence('public.'||r.relname,a.attname) ELSE NULL END,
(SELECT COALESCE(jsonb_agg(jsonb_build_array(x.grantee,x.grantor,x.privilege_type,x.is_grantable) ORDER BY x.grantee,x.grantor,x.privilege_type),'[]'::jsonb) FROM pg_catalog.aclexplode(a.attacl)x)) ORDER BY a.attnum),'[]'::jsonb) FROM pg_catalog.pg_attribute a LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum WHERE a.attrelid=r.oid AND a.attnum>0 AND NOT a.attisdropped) cols,
(SELECT COALESCE(jsonb_agg(jsonb_build_array(c.conname,c.contype,c.convalidated,pg_catalog.pg_get_constraintdef(c.oid,true)) ORDER BY c.conname),'[]'::jsonb) FROM pg_catalog.pg_constraint c WHERE c.conrelid=r.oid) constraints,
(SELECT COALESCE(jsonb_agg(jsonb_build_array(p.polname,p.polcmd,p.polpermissive,p.polroles::oid[],pg_catalog.pg_get_expr(p.polqual,p.polrelid),pg_catalog.pg_get_expr(p.polwithcheck,p.polrelid)) ORDER BY p.polname),'[]'::jsonb) FROM pg_catalog.pg_policy p WHERE p.polrelid=r.oid) policies,
(SELECT COALESCE(jsonb_agg(jsonb_build_array(t.tgname,t.tgtype,t.tgenabled,t.tgisinternal,t.tgdeferrable,t.tginitdeferred,t.tgconstraint<>0,t.tgnargs,ARRAY(SELECT a.attname::text FROM pg_catalog.pg_attribute a WHERE a.attrelid=t.tgrelid AND a.attnum=ANY(t.tgattr::smallint[]) ORDER BY a.attname::text),pg_catalog.pg_get_expr(t.tgqual,t.tgrelid),p.proname,pn.nspname,p.proowner,p.pronargs,p.prorettype='pg_catalog.trigger'::regtype,p.prosecdef,l.lanname,p.proconfig,p.prosrc) ORDER BY t.tgname),'[]'::jsonb) FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid JOIN pg_catalog.pg_namespace pn ON pn.oid=p.pronamespace JOIN pg_catalog.pg_language l ON l.oid=p.prolang WHERE t.tgrelid=r.oid AND NOT t.tgisinternal) triggers,
(SELECT COALESCE(jsonb_agg(jsonb_build_array(s.relname,s.relowner,s.relacl) ORDER BY s.relname),'[]'::jsonb) FROM pg_catalog.pg_class s JOIN pg_catalog.pg_depend d ON d.objid=s.oid AND d.refobjid=r.oid AND d.refclassid='pg_catalog.pg_class'::regclass AND d.classid='pg_catalog.pg_class'::regclass WHERE s.relkind='S' AND d.deptype IN ('a','i')) sequences,
CURRENT_USER AS session_role,SESSION_USER AS login_role,pg_catalog.current_database() AS db,NOT pg_catalog.pg_is_in_recovery() AS primary_node,
(SELECT count(*) FROM public.django_migrations) ledger_count,(SELECT count(*) FROM public.django_migrations WHERE app='core') core_count
FROM rels r ORDER BY r.relname"""

NATIVE_ACL = {
    "auth_user": {"SELECT":"id username email password is_active is_staff is_superuser first_name last_name date_joined", "UPDATE":"id"},
    "core_basepatientprofile": {"SELECT":"id patient_id firebase_uid auth_token_version", "UPDATE":"auth_token_version"},
    "core_d1webauthnceremony": {"SELECT":"id owner_id profile_anchor ceremony_id session_digest origin purpose create_challenge proof_challenge user_handle expires_at", "INSERT":"owner_id profile_anchor ceremony_id session_digest origin purpose create_challenge proof_challenge user_handle expires_at", "UPDATE":"id"},
    "core_d1webauthncredential": {"SELECT":"id owner_id profile_anchor origin credential_id public_key user_handle sign_count held", "INSERT":"owner_id profile_anchor origin credential_id public_key user_handle sign_count held created_at", "UPDATE":"sign_count"},
    "core_d1accountbirth": {"SELECT":"id owner_id profile_anchor origin birth_nonce held provision_started", "UPDATE":"provision_started"},
    "core_d1productinitialconsumption": {"SELECT":"id owner_id profile_anchor origin birth_nonce credential_digest operation_id", "INSERT":"owner_id operation_id ceremony_id session_digest credential_digest birth_nonce profile_anchor origin consumed_at", "UPDATE":"id"},
    "core_d1vaultinventory": {"SELECT":"owner_id"},
    "core_d1provisionoperation": {"SELECT":"owner_id"},
    "core_d1sessionchallenge": {"SELECT":"owner_id"},
}
NATIVE_DELETE_TABLES = frozenset({"core_d1webauthnceremony","core_d1sessionchallenge"})

RIGHTS_ACL = {
    "auth_user":{"SELECT":"id email first_name last_name date_joined is_active","UPDATE":"first_name last_name"},
    "core_basepatientprofile":{"SELECT":"id patient_id auth_token_version ai_consent_given_at ai_consent_notice_version ai_consent_notice_hash ai_consent_notice_locale","UPDATE":"ai_consent_given_at ai_consent_notice_version ai_consent_notice_hash ai_consent_notice_locale"},
    "core_d1accountbirth":{"SELECT":"id owner_id profile_anchor origin held"},
    "core_aiconsentreceipt":{"SELECT":"id patient_id revoked_at","UPDATE":"revoked_at"},
    "core_aimediaconsentgrant":{"SELECT":"id patient_id revoked_at","UPDATE":"revoked_at"},
    "core_auditlog":{"SELECT":"id actor_id action resource_type resource_id metadata ip_address user_agent","INSERT":"created_at actor_id action resource_type resource_id metadata ip_address user_agent"},
    "core_accountrightsoperation":{"SELECT":"operation_id owner_reference scope purpose request_actor_evidence_ref status revision created_at updated_at completed_at component_evidence_refs external_outcome failure_category completion_record_ref reconciliation_evidence_ref audit_receipt_id",
        "INSERT":"operation_id owner_reference scope purpose request_actor_evidence_ref status revision created_at updated_at completed_at component_evidence_refs external_outcome failure_category completion_record_ref reconciliation_evidence_ref audit_receipt_id",
        "UPDATE":"audit_receipt_id component_evidence_refs status revision completed_at updated_at"},
}
# All current auto IDs are GENERATED BY DEFAULT identity; no sequence ACL.
RATE_RULES = {"register_ip":10,"register_account":5,"login_ip":20,"login_account":10,
              "d1_probe_ip":30,"d1_probe_account":8}
PAIR_TABLES = frozenset(NATIVE_ACL)|frozenset(RIGHTS_ACL)
RATE_TABLE = "core_authabusebucket"
NEW_TABLE = "core_accountrightsoperation"


def _require(ok):
    if not ok:
        raise RuntimeError("D1_0034_PROTECTED_AUTHORITY_REFUSED")


def _diag(marker):
    # Only literal fixed stage enums from this migration; no row/SQL/values.
    print(marker,file=sys.stderr,flush=True)


_DIAG_RELATION = {
    "auth_user":"D1_0034_VERIFY_AUTH_USER",
    "core_accountrightsoperation":"D1_0034_VERIFY_RIGHTS_OPERATION",
    "core_aiconsentreceipt":"D1_0034_VERIFY_AI_CONSENT",
    "core_aimediaconsentgrant":"D1_0034_VERIFY_AI_MEDIA",
    "core_auditlog":"D1_0034_VERIFY_AUDIT",
    "core_authabusebucket":"D1_0034_VERIFY_RATE",
    "core_basepatientprofile":"D1_0034_VERIFY_PROFILE",
    "core_d1accountbirth":"D1_0034_VERIFY_BIRTH",
    "core_d1productinitialconsumption":"D1_0034_VERIFY_CONSUMPTION",
    "core_d1provisionoperation":"D1_0034_VERIFY_PROVISION",
    "core_d1sessionchallenge":"D1_0034_VERIFY_CHALLENGE",
    "core_d1vaultinventory":"D1_0034_VERIFY_INVENTORY",
    "core_d1webauthnceremony":"D1_0034_VERIFY_CEREMONY",
    "core_d1webauthncredential":"D1_0034_VERIFY_CREDENTIAL",
}


def _sha(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode("utf-8")).hexdigest()


def _catalog_rows(cur,sql,list_fields):
    # Django's psycopg2 cursor can deliberately return raw JSONB as text.
    # Decode only these declared catalogue list columns; never change OIDs,
    # scalar identities, nested values, expected digests or query authority.
    cur.execute(sql)
    names=[d.name for d in cur.description]
    _require(len(names)==len(set(names)) and all(field in names for field in list_fields))
    rows=[]
    for row in cur.fetchall():
        _require(len(row)==len(names))
        item=dict(zip(names,row))
        for field in list_fields:
            value=item[field]
            if type(value) is str:
                try: value=json.loads(value,parse_constant=lambda _: _require(False))
                except (TypeError,ValueError): _require(False)
            _require(type(value) is list)
            item[field]=value
        rows.append(item)
    return rows


def _snapshot(cur):
    rows=_catalog_rows(cur,CATALOG_SQL,("rel_acl","cols","constraints","policies","triggers","sequences"))
    _require(len(rows)==14 and all(r["session_role"]==r["login_role"]=="neondb_owner"
             and r["db"]=="neondb" and r["primary_node"] is True
             and r["ledger_count"]==81 and r["core_count"]==33 for r in rows))
    return rows


def _pairs():
    _require(BOUND_REVISION_APPROVED is True and type(OWNER_PAIR) is tuple and len(OWNER_PAIR)==2)
    users=[]; refs=[]
    for item in OWNER_PAIR:
        _require(type(item) is tuple and len(item)==2 and type(item[0]) is int and 0<item[0]<2**31
                 and type(item[1]) is str)
        try: ref=uuid.UUID(item[1])
        except ValueError: raise RuntimeError("D1_0034_OWNER_REF_REFUSED") from None
        _require(str(ref)==item[1] and ref.int!=0)
        users.append(item[0]); refs.append(item[1])
    _require(users==sorted(set(users)) and len(set(refs))==2)
    return tuple(users),tuple(refs)


def _existing_roles(cur):
    cur.execute("""SELECT oid,rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,
            rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil,rolconfig IS NULL
            FROM pg_catalog.pg_roles WHERE rolname=ANY(%s) ORDER BY rolname""",
            [[REGISTRAR_ROLE,RATE_ROLE,NATIVE_ROLE,RIGHTS_ROLE]])
    expected=[(RATE_OID,RATE_ROLE),(REGISTRAR_OID,REGISTRAR_ROLE)]
    rows=cur.fetchall()
    _require([r[:2] for r in rows]==expected
             and all(r[2:]==(False,False,False,False,False,False,False,-1,None,True) for r in rows))
    for oid in (REGISTRAR_OID,RATE_OID):
        _role_membership(cur,oid)
    cur.execute("SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE usename=ANY(%s)",[[REGISTRAR_ROLE,RATE_ROLE,NATIVE_ROLE,RIGHTS_ROLE]])
    _require(cur.fetchone()==(0,))


def _role_membership(cur,oid):
    cur.execute("""SELECT a.roleid,a.member,a.grantor,a.admin_option,a.inherit_option,a.set_option,m.rolname,g.rolname,g.rolsuper
        FROM pg_catalog.pg_auth_members a JOIN pg_catalog.pg_roles m ON m.oid=a.member JOIN pg_catalog.pg_roles g ON g.oid=a.grantor
        WHERE a.roleid=%s OR a.member=%s""",[oid,oid])
    _require(cur.fetchall()==[(oid,OWNER,10,True,False,False,"neondb_owner","cloud_admin",True)])


def _genuine_pair(cur,users):
    # Only exact owner-approved protected fictive accounts; no clinical data,
    # password, names, email, nonce value or unrelated owner row returned.
    cur.execute("""SELECT u.id,p.id,b.owner_id,b.profile_anchor,u.is_active AND NOT u.is_staff AND NOT u.is_superuser,
            p.firebase_uid IS NULL,p.auth_token_version=0,b.origin=%s,NOT b.held AND NOT b.provision_started,
            b.birth_nonce ~ '^[0-9a-f]{64}$',b.birth_xid ~ '^[0-9]{1,20}$',
            NOT EXISTS(SELECT 1 FROM public.core_d1vaultinventory i WHERE i.owner_id=u.id),
            NOT EXISTS(SELECT 1 FROM public.core_d1provisionoperation i WHERE i.owner_id=u.id),
            NOT EXISTS(SELECT 1 FROM public.core_d1productinitialconsumption i WHERE i.owner_id=u.id),
            NOT EXISTS(SELECT 1 FROM public.core_d1webauthncredential i WHERE i.owner_id=u.id),
            NOT EXISTS(SELECT 1 FROM public.core_d1webauthnceremony i WHERE i.owner_id=u.id),
            NOT EXISTS(SELECT 1 FROM public.core_d1sessionchallenge i WHERE i.owner_id=u.id),
            (SELECT count(*) FROM public.auth_user other WHERE upper(other.email)=upper(u.email))=1
        FROM public.auth_user u JOIN public.core_basepatientprofile p ON p.patient_id=u.id
        JOIN public.core_d1accountbirth b ON b.owner_id=u.id
        WHERE u.id=ANY(%s) ORDER BY u.id""",[ORIGIN,list(users)])
    rows=cur.fetchall()
    _require(len(rows)==2 and tuple(r[0] for r in rows)==users)
    _require(all(r[2]==r[0] and r[3]==r[1] and r[1]>0 and all(v is True for v in r[4:]) for r in rows))


def _lock_existing(schema_editor):
    # Locks existing real target tables to prevent schema/data changes during
    # pre/post metadata comparison and keep the protected pair stable.
    tables=sorted((PAIR_TABLES-{NEW_TABLE})|{RATE_TABLE})
    schema_editor.execute("LOCK TABLE "+", ".join("public."+t for t in tables)+" IN SHARE ROW EXCLUSIVE MODE")


def require_product_admission(apps,schema_editor):
    _diag("D1_0034_ADMISSION_BEGIN")
    users,_=_pairs()
    conn=schema_editor.connection
    _require(conn.vendor=="postgresql" and conn.in_atomic_block and not conn.get_autocommit()
             and conn.features.can_rollback_ddl and conn.pg_version//10000==16)
    _require(conn.settings_dict.get('NAME')=='neondb')
    params=conn.connection.get_dsn_parameters()
    _require(params.get('dbname')=='neondb' and params.get('user')=='neondb_owner'
             and params.get('host','').count('.c-')==1 and '-pooler' not in params.get('host','')
             and hashlib.sha256((params['host']+'\n'+'neondb').encode()).hexdigest()=='16c0f47d83b17bbbf2746fd334d7a5b52d3130e904f7e725f8ec290ca81fcd9b')
    _diag("D1_0034_ADMISSION_CONNECTION_OK")
    _lock_existing(schema_editor)
    _diag("D1_0034_ADMISSION_LOCKED")
    with conn.cursor() as cur:
        cur.execute("""SELECT CURRENT_USER,SESSION_USER,pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid,
            pg_catalog.current_database(),NOT pg_catalog.pg_is_in_recovery(),pg_catalog.current_setting('session_replication_role'),
            pg_catalog.current_setting('createrole_self_grant')""")
        _require(cur.fetchone()==("neondb_owner","neondb_owner",OWNER,"neondb",True,"origin",""))
        _diag("D1_0034_ADMISSION_OWNER_OK")
        _require(_sha(_snapshot(cur))==PRE_CATALOG_SHA256)
        _diag("D1_0034_ADMISSION_CATALOG_OK")
        cur.execute("SELECT rolcreaterole,rolbypassrls FROM pg_catalog.pg_roles WHERE oid=%s",[OWNER])
        _require(cur.fetchone()==(True,True))
        _existing_roles(cur)
        _diag("D1_0034_ADMISSION_ROLES_OK")
        _genuine_pair(cur,users)
    _diag("D1_0034_ADMISSION_OK")


def _new_role(schema_editor,role):
    _require(role in (NATIVE_ROLE,RIGHTS_ROLE))
    schema_editor.execute("CREATE ROLE "+role+" NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS")
    with schema_editor.connection.cursor() as cur:
        cur.execute("""SELECT oid,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,
            rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil,rolconfig IS NULL FROM pg_catalog.pg_roles WHERE rolname=%s""",[role])
        rows=cur.fetchall()
        _require(len(rows)==1 and type(rows[0][0]) is int and rows[0][0]>0
                 and rows[0][0] not in (OWNER,REGISTRAR_OID,RATE_OID)
                 and rows[0][1:]==(False,False,False,False,False,False,False,-1,None,True))
        _role_membership(cur,rows[0][0])
        return rows[0][0]


def _grant(schema_editor,role,acl,deletes=()):
    for relation,ops in acl.items():
        for privilege,columns in ops.items():
            _require(privilege in ("SELECT","INSERT","UPDATE"))
            schema_editor.execute("GRANT "+privilege+" ("+",".join(columns.split())+") ON TABLE public."+relation+" TO "+role)
    for relation in sorted(deletes):
        schema_editor.execute("GRANT DELETE ON TABLE public."+relation+" TO "+role)


def _pair_predicate(col,users):
    _require(col in ("id","patient_id","owner_id","actor_id"))
    return col+" = ANY (ARRAY["+str(users[0])+","+str(users[1]) +"])"


def _ref_predicate(refs):
    return "owner_reference = ANY (ARRAY['"+refs[0]+"'::uuid,'"+refs[1]+"'::uuid])"


def _policy_plan(users,refs):
    plans=[]
    def add(table,name,role,cmd,using=None,check=None,alter=False):
        plans.append((table,name,role,cmd,using,check,alter))
    # Shared RLS must preserve the already acquired registrar trigger path and
    # case-insensitive global duplicate detection; registrar inactive in phase 2.
    for table,ops in (("auth_user",("SELECT","INSERT")),("core_basepatientprofile",("SELECT","INSERT")),
                      ("core_d1accountbirth",("SELECT","INSERT","UPDATE"))):
        for op in ops:
            add(table,"d1_reg_preserve_"+table+"_"+op.lower(),REGISTRAR_ROLE,op,
                None if op=="INSERT" else "true",None if op=="SELECT" else "true")
    for table,ops in NATIVE_ACL.items():
        col="id" if table=="auth_user" else ("patient_id" if table=="core_basepatientprofile" else "owner_id")
        predicate=_pair_predicate(col,users)
        if table in ("core_d1webauthnceremony","core_d1webauthncredential","core_d1accountbirth","core_d1productinitialconsumption"):
            predicate+=" AND origin = '"+ORIGIN+"'"
        for op in ops:
            check=predicate
            if op=="UPDATE" and table in ("auth_user","core_d1webauthnceremony","core_d1productinitialconsumption"):
                check="false"  # row lock only; role trigger also rejects actual mutation
            add(table,"d1_nat_"+table+"_"+op.lower(),NATIVE_ROLE,op,
                None if op=="INSERT" else predicate,None if op=="SELECT" else check)
        if table in NATIVE_DELETE_TABLES:
            add(table,"d1_nat_"+table+"_delete",NATIVE_ROLE,"DELETE",predicate,None)
    for table,ops in RIGHTS_ACL.items():
        if table==NEW_TABLE:
            predicate=_ref_predicate(refs)+" AND scope = 'PROTECTED_DEV'"
        elif table=="auth_user":
            predicate=_pair_predicate("id",users)
        elif table=="core_d1accountbirth":
            predicate=_pair_predicate("owner_id",users)+" AND origin = '"+ORIGIN+"'"
        elif table=="core_auditlog":
            predicate=_pair_predicate("actor_id",users)+" AND resource_type = 'D1ProtectedAccountRights' AND action = ANY (ARRAY['view','update','export'])"
        else:
            predicate=_pair_predicate("patient_id",users)
        for op in ops:
            check=predicate
            if table=="core_basepatientprofile" and op=="UPDATE":
                check+=" AND ai_consent_given_at IS NULL AND ai_consent_notice_version IS NULL AND ai_consent_notice_hash IS NULL AND ai_consent_notice_locale IS NULL"
            if table in ("core_aiconsentreceipt","core_aimediaconsentgrant") and op=="UPDATE":
                check+=" AND revoked_at IS NOT NULL"
            if table=="core_auditlog" and op=="INSERT":
                check+=" AND ip_address IS NULL AND user_agent = ''"
            if table==NEW_TABLE and op=="INSERT":
                check+=" AND purpose = 'WITHDRAW_CONSENT' AND status = 'PENDING'"
            add(table,"d1_rights_"+table+"_"+op.lower(),RIGHTS_ROLE,op,
                None if op=="INSERT" else predicate,None if op=="SELECT" else check)
    base="scope = ANY (ARRAY["+",".join("'"+s+"'" for s in RATE_RULES)+"]) AND key_hash ~ '^[0-9a-f]{64}$'"
    cap="CASE "+" ".join("WHEN scope = '"+s+"' THEN "+str(n) for s,n in RATE_RULES.items())+" ELSE 0 END"
    write=base+" AND count >= 0 AND count <= "+cap
    add(RATE_TABLE,"d1_register_rate_read_v1",RATE_ROLE,"SELECT",base,None,True)
    add(RATE_TABLE,"d1_register_rate_insert_v1",RATE_ROLE,"INSERT",None,write,True)
    add(RATE_TABLE,"d1_register_rate_update_v1",RATE_ROLE,"UPDATE",base,write,True)
    _require(len({(r,n) for r,n,*_ in plans})==len(plans) and all(len(p[1])<=63 for p in plans))
    return plans


def _apply_policy(schema_editor,plan):
    table,name,role,cmd,using,check,alter=plan
    sql=("ALTER POLICY "+name+" ON public."+table+" TO "+role if alter
         else "CREATE POLICY "+name+" ON public."+table+" AS PERMISSIVE FOR "+cmd+" TO "+role)
    if using is not None: sql+=" USING ("+using+")"
    if check is not None: sql+=" WITH CHECK ("+check+")"
    schema_editor.execute(sql)


def _role_match(role,oid):
    return ("(CURRENT_USER = '"+role+"' OR SESSION_USER = '"+role+"' OR "
            "pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid = "+str(oid)+"::oid OR "
            "pg_catalog.to_regrole(pg_catalog.quote_ident(SESSION_USER))::oid = "+str(oid)+"::oid)")


def _role_assert(role,oid):
    return ("CURRENT_USER <> '"+role+"' OR SESSION_USER <> '"+role+"' OR "
            "pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid IS DISTINCT FROM "+str(oid)+"::oid OR "
            "pg_catalog.to_regrole(pg_catalog.quote_ident(SESSION_USER))::oid IS DISTINCT FROM "+str(oid)+"::oid OR "
            "pg_catalog.current_setting('session_replication_role') IS DISTINCT FROM 'origin'")


def _guard_plan(users,refs,native_oid,rights_oid):
    out=[]
    pair="("+str(users[0])+","+str(users[1])+")"
    # Every function is role-specific, SECURITY INVOKER and pg_catalog only.
    # No trigger calls a privileged function or relies on caller-set GUC.
    def add(table,event,name,role,oid,test,*,ret="NEW",extra=""):
        assert_role=_role_assert(role,oid)
        body=("\nBEGIN\n"
              "    IF NOT "+_role_match(role,oid)+" THEN RETURN "+ret+"; END IF;\n"
              "    IF "+assert_role+" OR TG_RELID <> 'public."+table+"'::regclass OR TG_OP <> '"+event+"' THEN\n"
              "        RAISE EXCEPTION 'D1 protected authority refused' USING ERRCODE='23514';\n    END IF;\n"
              +extra+
              "    IF "+test+" THEN\n        RAISE EXCEPTION 'D1 protected authority refused' USING ERRCODE='23514';\n    END IF;\n"
              "    RETURN "+ret+";\nEND;\n")
        out.append((table,event,name,body))
    add("auth_user","UPDATE","d1_native_user_lock_guard",NATIVE_ROLE,native_oid,"TRUE")
    add("core_d1webauthnceremony","UPDATE","d1_native_ceremony_lock_guard",NATIVE_ROLE,native_oid,"TRUE")
    add("core_basepatientprofile","UPDATE","d1_native_profile_revoke_guard",NATIVE_ROLE,native_oid,
        "OLD.patient_id NOT IN "+pair+" OR NEW.auth_token_version IS DISTINCT FROM OLD.auth_token_version + 1 OR "
        "(pg_catalog.to_jsonb(NEW)-'auth_token_version') IS DISTINCT FROM (pg_catalog.to_jsonb(OLD)-'auth_token_version')")
    add("core_d1accountbirth","UPDATE","d1_native_birth_consume_guard",NATIVE_ROLE,native_oid,
        "pg_catalog.pg_trigger_depth() <> 2 OR OLD.owner_id NOT IN "+pair+" OR OLD.origin IS DISTINCT FROM '"+ORIGIN+"' OR "
        "OLD.held IS DISTINCT FROM FALSE OR OLD.provision_started IS DISTINCT FROM FALSE OR NEW.provision_started IS DISTINCT FROM TRUE OR "
        "OLD.profile_anchor IS NULL OR OLD.profile_anchor<=0 OR "
        "(pg_catalog.to_jsonb(NEW)-'provision_started') IS DISTINCT FROM (pg_catalog.to_jsonb(OLD)-'provision_started')")
    add("core_d1sessionchallenge","DELETE","d1_native_challenge_cleanup_guard",NATIVE_ROLE,native_oid,
        "pg_catalog.pg_trigger_depth() <> 2 OR OLD.owner_id NOT IN "+pair,ret="OLD")
    # Restrict credential creation to a genuine fresh Review birth; the actual
    # WebAuthn signature remains verified by the protected application, NOT SQL.
    add("core_d1webauthncredential","INSERT","d1_native_credential_birth_guard",NATIVE_ROLE,native_oid,
        "NEW.owner_id NOT IN "+pair+" OR NEW.origin IS DISTINCT FROM '"+ORIGIN+"' OR NEW.held IS DISTINCT FROM FALSE OR "
        "NOT EXISTS(SELECT 1 FROM public.core_d1accountbirth b WHERE b.owner_id=NEW.owner_id AND b.profile_anchor=NEW.profile_anchor "
        "AND b.origin=NEW.origin AND NOT b.held AND NOT b.provision_started) OR "
        "NOT EXISTS(SELECT 1 FROM public.core_basepatientprofile p WHERE p.id=NEW.profile_anchor AND p.patient_id=NEW.owner_id) OR "
        "EXISTS(SELECT 1 FROM public.core_d1vaultinventory i WHERE i.owner_id=NEW.owner_id) OR "
        "EXISTS(SELECT 1 FROM public.core_d1provisionoperation i WHERE i.owner_id=NEW.owner_id) OR "
        "EXISTS(SELECT 1 FROM public.core_d1productinitialconsumption i WHERE i.owner_id=NEW.owner_id)")
    add("core_d1webauthnceremony","INSERT","d1_native_ceremony_scope_guard",NATIVE_ROLE,native_oid,
        "NEW.owner_id NOT IN "+pair+" OR NEW.origin IS DISTINCT FROM '"+ORIGIN+"' OR NEW.purpose NOT IN ('enroll','initial','open') OR "
        "NOT EXISTS(SELECT 1 FROM public.core_d1accountbirth b WHERE b.owner_id=NEW.owner_id AND b.profile_anchor=NEW.profile_anchor "
        "AND b.origin=NEW.origin AND NOT b.held AND ((NEW.purpose='open' AND b.provision_started) OR "
        "(NEW.purpose IN ('enroll','initial') AND NOT b.provision_started)))")
    add("auth_user","UPDATE","d1_rights_user_names_guard",RIGHTS_ROLE,rights_oid,
        "OLD.id NOT IN "+pair+" OR (pg_catalog.to_jsonb(NEW)-ARRAY['first_name','last_name']) IS DISTINCT FROM "
        "(pg_catalog.to_jsonb(OLD)-ARRAY['first_name','last_name'])")
    fields="ARRAY['ai_consent_given_at','ai_consent_notice_version','ai_consent_notice_hash','ai_consent_notice_locale']"
    add("core_basepatientprofile","UPDATE","d1_rights_profile_clear_guard",RIGHTS_ROLE,rights_oid,
        "OLD.patient_id NOT IN "+pair+" OR NEW.ai_consent_given_at IS NOT NULL OR NEW.ai_consent_notice_version IS NOT NULL OR "
        "NEW.ai_consent_notice_hash IS NOT NULL OR NEW.ai_consent_notice_locale IS NOT NULL OR "
        "(pg_catalog.to_jsonb(NEW)-"+fields+") IS DISTINCT FROM (pg_catalog.to_jsonb(OLD)-"+fields+")")
    for table,name in (("core_aiconsentreceipt","d1_rights_receipt_revoke_guard"),("core_aimediaconsentgrant","d1_rights_media_revoke_guard")):
        add(table,"UPDATE",name,RIGHTS_ROLE,rights_oid,
            "OLD.patient_id NOT IN "+pair+" OR OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL OR "
            "NEW.revoked_at > pg_catalog.clock_timestamp() OR (pg_catalog.to_jsonb(NEW)-'revoked_at') IS DISTINCT FROM (pg_catalog.to_jsonb(OLD)-'revoked_at')")
    rp="('"+refs[0]+"'::uuid,'"+refs[1]+"'::uuid)"
    add(NEW_TABLE,"INSERT","d1_rights_op_birth_guard",RIGHTS_ROLE,rights_oid,
        "NEW.owner_reference NOT IN "+rp+" OR NEW.scope IS DISTINCT FROM 'PROTECTED_DEV' OR NEW.purpose IS DISTINCT FROM 'WITHDRAW_CONSENT' OR "
        "NEW.status IS DISTINCT FROM 'PENDING' OR NEW.revision IS DISTINCT FROM 0 OR NEW.completed_at IS NOT NULL OR "
        "NEW.audit_receipt_id IS NOT NULL OR NEW.component_evidence_refs IS DISTINCT FROM '{}'::jsonb OR NEW.external_outcome IS DISTINCT FROM '' OR "
        "NEW.failure_category IS DISTINCT FROM '' OR NEW.completion_record_ref IS NOT NULL OR NEW.reconciliation_evidence_ref IS NOT NULL")
    # The current rights product only performs consent withdrawal, never an
    # erasure. Enforce consistency of exactly the two committed transitions.
    ref_owner="(CASE NEW.owner_reference WHEN '"+refs[0]+"'::uuid THEN "+str(users[0])+" WHEN '"+refs[1]+"'::uuid THEN "+str(users[1])+" ELSE -1 END)"
    unchanged="ARRAY['audit_receipt_id','component_evidence_refs','status','revision','completed_at','updated_at']"
    fixed_evidence="(pg_catalog.to_jsonb(NEW)-ARRAY['status','revision','completed_at','updated_at']) IS NOT DISTINCT FROM (pg_catalog.to_jsonb(OLD)-ARRAY['status','revision','completed_at','updated_at'])"
    transition="((OLD.status='PENDING' AND OLD.revision=0 AND NEW.status='REVIEW_REQUIRED' AND NEW.revision=1 AND NEW.completed_at IS NULL) OR (OLD.status='REVIEW_REQUIRED' AND OLD.revision=1 AND NEW.status='COMPLETED' AND NEW.revision=2 AND NEW.completed_at IS NOT NULL AND NEW.completed_at<=pg_catalog.clock_timestamp() AND "+fixed_evidence+"))"
    refs_guard="pg_catalog.jsonb_typeof(NEW.component_evidence_refs) IS DISTINCT FROM 'object' OR (SELECT count(*) FROM pg_catalog.jsonb_object_keys(NEW.component_evidence_refs))<>6 OR NOT NEW.component_evidence_refs ?& ARRAY['owner','profile_cleared','receipts_revoked','media_grants_revoked','local_commit','audit_confirmed']"
    audit_guard=("NOT EXISTS(SELECT 1 FROM public.core_auditlog a WHERE a.id=NEW.audit_receipt_id AND a.actor_id="+ref_owner+
        " AND a.action='update' AND a.resource_type='D1ProtectedAccountRights' AND a.resource_id=NEW.operation_id::text "
        "AND a.metadata->>'scope'='PROTECTED_DEV' AND a.metadata->>'purpose'='WITHDRAW_CONSENT' AND a.metadata->>'actor_proof'=NEW.request_actor_evidence_ref::text "
        "AND a.metadata->>'operation'=NEW.operation_id::text AND a.metadata->'component_refs'=NEW.component_evidence_refs AND a.ip_address IS NULL AND a.user_agent='')")
    state_guard=("NOT EXISTS(SELECT 1 FROM public.core_basepatientprofile p WHERE p.patient_id="+ref_owner+
        " AND p.ai_consent_given_at IS NULL AND p.ai_consent_notice_version IS NULL AND p.ai_consent_notice_hash IS NULL AND p.ai_consent_notice_locale IS NULL) OR "
        "EXISTS(SELECT 1 FROM public.core_aiconsentreceipt a WHERE a.patient_id="+ref_owner+" AND a.revoked_at IS NULL) OR "
        "EXISTS(SELECT 1 FROM public.core_aimediaconsentgrant a WHERE a.patient_id="+ref_owner+" AND a.revoked_at IS NULL)")
    add(NEW_TABLE,"UPDATE","d1_rights_op_transition_guard",RIGHTS_ROLE,rights_oid,
        "OLD.owner_reference NOT IN "+rp+" OR OLD.scope IS DISTINCT FROM 'PROTECTED_DEV' OR OLD.purpose IS DISTINCT FROM 'WITHDRAW_CONSENT' OR "
        "(pg_catalog.to_jsonb(NEW)-"+unchanged+") IS DISTINCT FROM (pg_catalog.to_jsonb(OLD)-"+unchanged+") OR "
        "NOT "+transition+" OR NEW.audit_receipt_id IS NULL OR NEW.audit_receipt_id<=0 OR "+refs_guard+" OR "+audit_guard+" OR "+state_guard)
    _require(len({(t,n) for t,e,n,b in out})==len(out) and all(len(n)<=63 for t,e,n,b in out))
    return out


def _apply_guard(schema_editor,plan):
    table,event,name,body=plan
    _require(event in ("INSERT","UPDATE","DELETE") and "$$" not in body)
    schema_editor.execute("CREATE FUNCTION public."+name+"() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$"+body+"$$")
    schema_editor.execute("CREATE TRIGGER "+name+" BEFORE "+event+" ON public."+table+" FOR EACH ROW EXECUTE FUNCTION public."+name+"()")


def _preimage():
    raw=zlib.decompress(base64.b64decode(PRE_CATALOG_B64,validate=True))
    _require(len(raw)==47493 and hashlib.sha256(raw).hexdigest()==PRE_CATALOG_SHA256)
    value=json.loads(raw.decode("utf-8"))
    _require(type(value) is list and len(value)==14 and _sha(value)==PRE_CATALOG_SHA256)
    return {r["relname"]:r for r in value}


_TOKEN=re.compile(r"""'(?:[^']|'')*'|"[a-z_]+"|::|>=|<=|=|~|\(|\)|\[|\]|,|[A-Za-z_][A-Za-z0-9_]*|[0-9]+""")
_TEXT_COLS={"origin","scope","key_hash","action","resource_type","user_agent","purpose","status"}


def _uuid_literal(s):
    if type(s) is not str or not s.startswith("'") or not s.endswith("'"):
        return False
    try: return str(uuid.UUID(s[1:-1]))==s[1:-1]
    except ValueError: return False


def _policy_tokens(expression):
    if type(expression) is not str: return None
    out=[];end=0
    for match in _TOKEN.finditer(expression):
        if expression[end:match.start()].strip(): return None
        value=match.group();end=match.end()
        if value.startswith("'"): out.append(value)
        elif value.startswith('"'): out.append(value[1:-1])
        elif value not in ("(",")"): out.append(value.lower())
    if expression[end:].strip(): return None
    # Policies are generated AND-only with exact CASE comparison branches.
    # Parenthesis normalization is safe only in this restricted grammar.
    if "or" in out or any(v=="not" and (i==0 or i+1>=len(out) or out[i-1]!="is" or out[i+1]!="null") for i,v in enumerate(out)):
        return None
    result=[];i=0;last_cast=False
    while i<len(out):
        if out[i]!="::":
            result.append(out[i]);i+=1;last_cast=False;continue
        if last_cast or not result:return None
        previous=result[-1];i+=1
        if out[i:i+2]==["character","varying"]: cast="varchar";i+=2
        elif out[i:i+1] in (["text"],["varchar"],["uuid"],["integer"]):cast=out[i];i+=1
        else:return None
        if out[i:i+2]==["[","]"]:
            if previous!="]":return None
            try: ix=len(result)-1-result[::-1].index("[")
            except ValueError:return None
            values=result[ix+1:-1]
            if ix<1 or result[ix-1]!="array" or not values or len(values)%2!=1 or values[1::2]!=[","]*(len(values)//2):return None
            if cast=="uuid":
                if not all(_uuid_literal(v) for v in values[::2]):return None
            elif cast=="integer":
                if not all(v.isdecimal() and 0<int(v)<2**31 for v in values[::2]):return None
            elif cast in ("text","varchar"):
                if not all(v.startswith("'") and v.endswith("'") and not _uuid_literal(v) for v in values[::2]):return None
            else:return None
            i+=2
        elif previous in _TEXT_COLS:
            if cast!="text":return None
        elif _uuid_literal(previous):
            if cast!="uuid":return None
        elif previous.startswith("'") and previous.endswith("'"):
            if cast not in ("text","varchar"):return None
        else:return None
        last_cast=True
    return tuple(result)


def _policy_equal(actual,expected):
    if expected is None:return actual is None
    a=_policy_tokens(actual);e=_policy_tokens(expected)
    return a is not None and e is not None and a==e

# Exact semantic grammar for the already reviewed model CHECKs. This is not a
# generic SQL equivalence engine: only fixed fields, literals, comparisons,
# membership/has_keys, AND/OR/NOT and harmless text/array casts are admitted.
_CHECK_TOKEN=re.compile(r"""'(?:[^']|'')*'|"[a-z_]+"|::|\?&|<>|!=|>=|<=|=|>|<|\(|\)|\[|\]|,|[A-Za-z_][A-Za-z0-9_]*|[0-9]+""")
_CHECK_FIELDS={"scope","purpose","status","revision","completed_at","audit_receipt_id","completion_record_ref",
               "failure_category","external_outcome","component_evidence_refs"}
_CHECK_TEXT_FIELDS={"scope","purpose","status","failure_category","external_outcome"}


def _check_lex(expression):
    if type(expression) is not str:return None
    out=[];end=0
    for match in _CHECK_TOKEN.finditer(expression):
        if expression[end:match.start()].strip():return None
        value=match.group();end=match.end()
        if value.startswith("'"):out.append(value)
        elif value.startswith('"'):out.append(value[1:-1])
        else:out.append(value.lower())
    return out if not expression[end:].strip() else None


def _canonical_bool(op,children):
    flat=[]
    for c in children:
        if c[0]==op:flat.extend(c[1])
        else:flat.append(c)
    return (op,tuple(sorted(flat,key=repr)))


def _negate(node):
    op=node[0]
    if op=="and":return _canonical_bool("or",[_negate(v) for v in node[1]])
    if op=="or":return _canonical_bool("and",[_negate(v) for v in node[1]])
    complements={"=":"<>","<>":"=",">":"<=",">=":"<","<":">=","<=":">","is_null":"is_not_null",
                 "is_not_null":"is_null","in":"not_in","not_in":"in","has_keys":"not_has_keys","not_has_keys":"has_keys"}
    if op not in complements:raise ValueError("CHECK_NEGATION")
    return (complements[op],*node[1:])


class _CheckParser:
    def __init__(self,tokens):self.t=tokens;self.i=0
    def peek(self):return self.t[self.i] if self.i<len(self.t) else None
    def take(self,expected=None):
        v=self.peek()
        if v is None or (expected is not None and v!=expected):raise ValueError("CHECK_PARSE")
        self.i+=1;return v
    def values(self,finish):
        values=[self.atom()]
        while self.peek()==",":self.take(",");values.append(self.atom())
        self.take(finish)
        if not all(v[0]=="literal" for v in values) or len(set(values))!=len(values):
            raise ValueError("CHECK_ARRAY")
        return ("array",tuple(sorted(values,key=repr)))
    def atom(self):
        v=self.take()
        if v=="(":
            n=self.expr();self.take(")")
        elif v=="array":
            self.take("[");n=self.values("]")
        elif v in _CHECK_FIELDS:
            n=("field",v)
        elif v.startswith("'") and v.endswith("'"):
            n=("literal","text",v)
        elif v.isdecimal():
            n=("literal","int",int(v))
        else:raise ValueError("CHECK_ATOM")
        if self.peek()=="::":
            self.take("::");typ=self.take()
            if typ=="character":self.take("varying");typ="varchar"
            if self.peek()=="[":
                self.take("[");self.take("]")
                if typ not in ("text","varchar") or n[0]!="array" or not all(x[1]=="text" for x in n[1]):
                    raise ValueError("CHECK_CAST_ARRAY")
            elif typ in ("text","varchar"):
                if not ((n[0]=="field" and n[1] in _CHECK_TEXT_FIELDS) or (n[0]=="literal" and n[1]=="text")):
                    raise ValueError("CHECK_CAST_TEXT")
            else:raise ValueError("CHECK_CAST")
            if self.peek()=="::":raise ValueError("CHECK_CAST_CHAIN")
        return n
    def expr(self,minimum=0):
        if self.peek()=="not":
            self.take("not");left=_negate(self.expr(3))
        else:left=self.atom()
        precedence={"or":1,"and":2,"=":4,"<>":4,"!=":4,">":4,">=":4,"<":4,"<=":4,"in":4,"is":4,"?&":4}
        while precedence.get(self.peek(),-1)>=minimum:
            op=self.take();level=precedence[op]
            if op in ("and","or"):
                left=_canonical_bool(op,[left,self.expr(level+1)])
            elif op=="is":
                inverse=self.peek()=="not"
                if inverse:self.take("not")
                self.take("null")
                if left[0]!="field":raise ValueError("CHECK_IS_NULL")
                left=("is_not_null" if inverse else "is_null",left)
            elif op=="in":
                self.take("(");right=self.values(")")
                if left[0]!="field":raise ValueError("CHECK_IN")
                left=("in",left,right)
            elif op=="=" and self.peek()=="any":
                self.take("any");self.take("(");right=self.atom();self.take(")")
                if left[0]!="field" or right[0]!="array":raise ValueError("CHECK_ANY")
                left=("in",left,right)
            elif op=="?&":
                right=self.expr(level+1)
                if left!=("field","component_evidence_refs") or right[0]!="array":raise ValueError("CHECK_KEYS")
                left=("has_keys",left,right)
            else:
                right=self.expr(level+1)
                if left[0]!="field" or right[0]!="literal":raise ValueError("CHECK_COMPARE")
                left=("<>" if op=="!=" else op,left,right)
        return left


def _check_ast(expression):
    tokens=_check_lex(expression)
    if not tokens:return None
    try:
        p=_CheckParser(tokens)
        if p.peek()=="check":p.take("check")
        n=p.expr()
        if p.peek() is not None or n[0] in ("field","literal","array"):return None
        return n
    except (ValueError,IndexError,TypeError):return None


# Exact intended SQL expressions derived from the unchanged model's Q
# conditions. PostgreSQL deparse may reorder AND members, rewrite IN to ANY
# or normalize NOT equality; canonical AST preserves SQL boolean precedence.
_CHECKS={
    "r3_rights_protected_dev_only":"scope = 'PROTECTED_DEV'",
    "r3_rights_known_purpose":"purpose IN ('WITHDRAW_CONSENT','ERASE_ACCOUNT')",
    "r3_rights_known_status":"status IN ('PENDING','INCOMPLETE','REVIEW_REQUIRED','COMPLETED')",
    "r3_rights_final_time":"(status='COMPLETED' AND completed_at IS NOT NULL AND audit_receipt_id IS NOT NULL AND audit_receipt_id>0) OR (NOT status='COMPLETED' AND completed_at IS NULL AND completion_record_ref IS NULL)",
    "r3_rights_erase_record":"(status='COMPLETED' AND purpose='ERASE_ACCOUNT' AND completion_record_ref IS NOT NULL AND completion_record_ref>0) OR (NOT (status='COMPLETED' AND purpose='ERASE_ACCOUNT') AND completion_record_ref IS NULL)",
    "r3_rights_final_no_failure":"NOT status='COMPLETED' OR failure_category=''",
    "r3_rights_withdraw_receipts":"NOT (status='COMPLETED' AND purpose='WITHDRAW_CONSENT') OR (external_outcome='' AND component_evidence_refs ?& ARRAY['owner','profile_cleared','receipts_revoked','media_grants_revoked','local_commit','audit_confirmed'])",
    "r3_rights_erase_receipts":"NOT (status='COMPLETED' AND purpose='ERASE_ACCOUNT') OR (external_outcome IN ('VERIFIED_ERASED','VERIFIED_NOT_APPLICABLE') AND component_evidence_refs ?& ARRAY['owner','durable_request','cleanup_confirmed','external_outcome','local_commit','completion_record','audit_confirmed','session_invalidated','vault_disposition'])",
}
_AUTO_CHECKS=("revision>=0","completion_record_ref>=0","audit_receipt_id>=0")


def _check_equal(actual,expected):
    a=_check_ast(actual);e=_check_ast(expected)
    return a is not None and e is not None and a==e


def _expected_cols_for(table,role_acl,oid):
    return {(column,str(oid),str(OWNER),op,False)
            for op,columns in role_acl.get(table,{}).items() for column in columns.split()}


def _verify_policies(row,plans,oids):
    expected={n:(role,cmd,qual,check) for table,n,role,cmd,qual,check,alter in plans if table==row["relname"]}
    actual=row["policies"]
    _require(len(actual)==len(expected) and {p[0] for p in actual}==set(expected))
    for name,cmd,permissive,roles,qual,check in actual:
        role,ecmd,eq,ew=expected[name]
        _require(cmd=={"SELECT":"r","INSERT":"a","UPDATE":"w","DELETE":"d"}[ecmd] and permissive is True
                 and roles==[str(oids[role])] and _policy_equal(qual,eq) and _policy_equal(check,ew))


def _verify_triggers(row,old,guards):
    before={v[0]:v for v in old["triggers"]} if old else {}
    after={v[0]:v for v in row["triggers"]}
    wanted={name:(event,body) for table,event,name,body in guards if table==row["relname"]}
    _require(set(after)==set(before)|set(wanted) and not set(before)&set(wanted))
    _require(all(after[n]==tr for n,tr in before.items()))
    for name,(event,body) in wanted.items():
        _require(after[name]==[name,{"INSERT":7,"UPDATE":19,"DELETE":11}[event],"O",False,False,False,False,0,[],None,
                    name,"public",str(OWNER),0,True,False,"plpgsql",["search_path=pg_catalog"],body])


def _verify_new_table(cur,row):
    _require(type(row["oid"]) is int and row["oid"]>0 and row["relkind"]=="r" and row["relowner"]==OWNER
             and row["relrowsecurity"] is True and row["relforcerowsecurity"] is False and row["sequences"]==[])
    # Exact model source below is the existing independently reviewed 0034
    # CreateModel, not a fixture. Every field/constraint exists before grants.
    coltypes=[
        ("operation_id","uuid",True),("owner_reference","uuid",True),("scope","character varying(14)",True),
        ("purpose","character varying(16)",True),("request_actor_evidence_ref","uuid",True),
        ("status","character varying(16)",True),("revision","integer",True),
        ("created_at","timestamp with time zone",True),("updated_at","timestamp with time zone",True),
        ("completed_at","timestamp with time zone",False),("component_evidence_refs","jsonb",True),
        ("external_outcome","character varying(24)",True),("failure_category","character varying(20)",True),
        ("completion_record_ref","bigint",False),("reconciliation_evidence_ref","uuid",False),("audit_receipt_id","bigint",False)]
    _require([tuple(c[:3]) for c in row["cols"]]==coltypes and all(c[3:7]==["","",None,None] for c in row["cols"]))
    names={c[0] for c in row["constraints"]};_require(len(names)==len(row["constraints"]) and all(c[2] is True for c in row["constraints"]))
    checks=set(_CHECKS)
    _require(checks <= names and all(c[1]=="c" and _check_equal(c[3],_CHECKS[c[0]])
             for c in row["constraints"] if c[0] in checks))
    keys={c[3] for c in row["constraints"] if c[1] in ("p","u")}
    _require(keys=={"PRIMARY KEY (operation_id)","UNIQUE (request_actor_evidence_ref)","UNIQUE (completion_record_ref)","UNIQUE (audit_receipt_id)"})
    automatic=[c for c in row["constraints"] if c[0] not in checks and c[1]=="c"]
    _require(len(automatic)==len(_AUTO_CHECKS)
             and all(sum(_check_equal(c[3],expected) for c in automatic)==1 for expected in _AUTO_CHECKS)
             and len(row["constraints"])==len(checks)+len(keys)+len(_AUTO_CHECKS))
    cur.execute("""SELECT i.indisunique,i.indisvalid,i.indisready,
        ARRAY(SELECT a.attname::text FROM pg_catalog.pg_attribute a WHERE a.attrelid=i.indrelid AND a.attnum=ANY(i.indkey::smallint[]) ORDER BY a.attnum),
        pg_catalog.pg_get_expr(i.indpred,i.indrelid)
        FROM pg_catalog.pg_index i JOIN pg_catalog.pg_class c ON c.oid=i.indexrelid
        WHERE i.indrelid='public.core_accountrightsoperation'::regclass AND c.relname='r3_rights_one_active_owner'""")
    rows=cur.fetchall()
    _require(len(rows)==1 and rows[0][:4]==(True,True,True,["owner_reference"])
             and _policy_equal(rows[0][4],"status=ANY(ARRAY['PENDING','INCOMPLETE','REVIEW_REQUIRED'])"))


def _verify_role_effective(cur,oid,acl,deletes=()):
    _role_membership(cur,oid)
    cur.execute("""SELECT (SELECT count(*) FROM pg_catalog.pg_class WHERE relowner=%s),
        (SELECT count(*) FROM pg_catalog.pg_namespace WHERE nspowner=%s),(SELECT count(*) FROM pg_catalog.pg_proc WHERE proowner=%s),
        (SELECT count(*) FROM pg_catalog.pg_database WHERE datdba=%s),(SELECT count(*) FROM pg_catalog.pg_default_acl WHERE defaclrole=%s),
        (SELECT count(*) FROM pg_catalog.pg_db_role_setting WHERE setrole=%s)""",[oid]*6)
    _require(cur.fetchone()==(0,0,0,0,0,0))
    cur.execute("""SELECT pg_catalog.has_database_privilege(%s::oid,d.oid,'CONNECT'),
        pg_catalog.has_database_privilege(%s::oid,d.oid,'TEMPORARY'),pg_catalog.has_database_privilege(%s::oid,d.oid,'CREATE'),
        EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(d.datacl,pg_catalog.acldefault('d',d.datdba))) x WHERE x.grantee=%s),
        ARRAY(SELECT x.privilege_type FROM pg_catalog.aclexplode(COALESCE(d.datacl,pg_catalog.acldefault('d',d.datdba))) x WHERE x.grantee=0 ORDER BY x.privilege_type)
        FROM pg_catalog.pg_database d WHERE d.datname=pg_catalog.current_database()""",[oid]*4)
    # Existing PUBLIC CONNECT/TEMP is an explicitly bounded baseline, not new
    # application authority. Persistent database/schema CREATE remains absent.
    _require(cur.fetchall()==[(True,True,False,False,["CONNECT","TEMPORARY"])])
    cur.execute("""SELECT n.nspname,pg_catalog.has_schema_privilege(%s::oid,n.oid,'USAGE'),
        pg_catalog.has_schema_privilege(%s::oid,n.oid,'CREATE'),
        EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) x WHERE x.grantee=%s),
        ARRAY(SELECT x.privilege_type FROM pg_catalog.aclexplode(COALESCE(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) x WHERE x.grantee=0 ORDER BY x.privilege_type)
        FROM pg_catalog.pg_namespace n WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' ORDER BY n.nspname""",[oid]*3)
    _require(cur.fetchall()==[("e16_source",False,False,False,[]),("public",True,False,False,["USAGE"])])
    cur.execute("""SELECT n.nspname,c.relname,v.privilege FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE'),('REFERENCES'),('TRIGGER')) v(privilege)
        WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f')
        AND pg_catalog.has_table_privilege(%s::oid,c.oid,v.privilege)""",[oid])
    rows=cur.fetchall();expected_tables={("public",r,"DELETE") for r in deletes}
    _require(len(rows)==len(expected_tables) and set(rows)==expected_tables)
    cur.execute("""SELECT n.nspname,c.relname,a.attname,v.privilege FROM pg_catalog.pg_attribute a
        JOIN pg_catalog.pg_class c ON c.oid=a.attrelid JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('REFERENCES')) v(privilege)
        WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f')
        AND a.attnum>0 AND NOT a.attisdropped AND pg_catalog.has_column_privilege(%s::oid,c.oid,a.attnum,v.privilege)""",[oid])
    rows=cur.fetchall();expected={("public",r,c,op) for r,d in acl.items() for op,cols in d.items() for c in cols.split()}
    _require(len(rows)==len(expected) and set(rows)==expected)
    cur.execute("""SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND c.relkind='S'
        AND (CASE WHEN c.relkind='S' THEN pg_catalog.has_sequence_privilege(%s::oid,c.oid,'USAGE,SELECT,UPDATE') ELSE FALSE END)""",[oid])
    _require(cur.fetchone()==(0,))
    cur.execute("""SELECT count(*) FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
        WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND p.prosecdef
        AND pg_catalog.has_function_privilege(%s::oid,p.oid,'EXECUTE')""",[oid])
    _require(cur.fetchone()==(0,))


def _verify_trigger_only_functions(cur,guards):
    names=sorted({name for table,event,name,body in guards})
    cur.execute("""SELECT p.proname::text,p.proowner,p.prorettype='pg_catalog.trigger'::regtype,
        p.prosecdef,p.pronargs,l.lanname::text,p.proconfig,
        ARRAY(SELECT x.grantee::text||':'||x.grantor::text||':'||x.privilege_type||':'||x.is_grantable::text
              FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) x
              ORDER BY x.grantee,x.grantor,x.privilege_type)
        FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
        JOIN pg_catalog.pg_language l ON l.oid=p.prolang
        WHERE n.nspname='public' AND p.proname::text=ANY(%s) ORDER BY p.proname""",[names])
    rows=cur.fetchall()
    _require(len(rows)==len(names) and [r[0] for r in rows]==names)
    for name,owner,returns_trigger,security_definer,nargs,lang,cfg,acl in rows:
        _require((owner,returns_trigger,security_definer,nargs,lang,cfg)==(OWNER,True,False,0,"plpgsql",["search_path=pg_catalog"]))
        # Trigger-only functions are not ordinary callable routines, and run
        # as invoker. Default PUBLIC EXECUTE is observed/limited explicitly;
        # no new privilege grant or unauthorized revoke is performed.
        _require(acl in (["0:16390:EXECUTE:false","16390:16390:EXECUTE:false"],["16390:16390:EXECUTE:false"]))


def _verify_post(cur,plans,guards,native_oid,rights_oid):
    _diag("D1_0034_VERIFY_BEGIN")
    before=_preimage()
    rows=_snapshot(cur)
    _diag("D1_0034_VERIFY_SNAPSHOT_OK")
    oids={REGISTRAR_ROLE:REGISTRAR_OID,RATE_ROLE:RATE_OID,NATIVE_ROLE:native_oid,RIGHTS_ROLE:rights_oid}
    for row in rows:
        table=row["relname"]
        _diag(_DIAG_RELATION.get(table,"D1_0034_VERIFY_UNKNOWN_RELATION"))
        old=before[table]
        _require(row["relowner"]==OWNER and row["relkind"]=="r"
                 and row["relrowsecurity"] is True and row["relforcerowsecurity"] is False)
        if table==NEW_TABLE:
            _verify_new_table(cur,row)
            _diag("D1_0034_VERIFY_NEW_TABLE_OK")
            old=None
        else:
            _require(row["oid"]==old["oid"] and row["constraints"]==old["constraints"]
                     and row["sequences"]==old["sequences"]
                     and [c[:7] for c in row["cols"]]==[c[:7] for c in old["cols"]])
        pre_cols={(c[0],*a) for c in old["cols"] for a in c[7]} if old else set()
        expected=pre_cols|_expected_cols_for(table,NATIVE_ACL,native_oid)|_expected_cols_for(table,RIGHTS_ACL,rights_oid)
        after_cols=[(c[0],*a) for c in row["cols"] for a in c[7]]
        _require(len(after_cols)==len(expected) and set(after_cols)==expected)
        before_other={tuple(x) for x in old["rel_acl"] if x[0]!=str(OWNER)} if old else set()
        if table in NATIVE_DELETE_TABLES:before_other.add((str(native_oid),str(OWNER),"DELETE",False))
        after_other=[tuple(x) for x in row["rel_acl"] if x[0]!=str(OWNER)]
        _require(len(after_other)==len(before_other) and set(after_other)==before_other)
        _diag("D1_0034_VERIFY_ACL_OK")
        _verify_policies(row,plans,oids)
        _diag("D1_0034_VERIFY_POLICIES_OK")
        _verify_triggers(row,old,guards)
        _diag("D1_0034_VERIFY_TRIGGERS_OK")
    for role,oid in ((NATIVE_ROLE,native_oid),(RIGHTS_ROLE,rights_oid),(REGISTRAR_ROLE,REGISTRAR_OID),(RATE_ROLE,RATE_OID)):
        cur.execute("""SELECT oid,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,
            rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil,rolconfig IS NULL FROM pg_catalog.pg_roles WHERE rolname=%s""",[role])
        _require(cur.fetchall()==[(oid,False,False,False,False,False,False,False,-1,None,True)])
        _role_membership(cur,oid)
    _diag("D1_0034_VERIFY_ROLES_OK")
    _verify_role_effective(cur,native_oid,NATIVE_ACL,NATIVE_DELETE_TABLES)
    _diag("D1_0034_VERIFY_NATIVE_ACL_OK")
    _verify_role_effective(cur,rights_oid,RIGHTS_ACL)
    _diag("D1_0034_VERIFY_RIGHTS_ACL_OK")
    _verify_trigger_only_functions(cur,guards)
    _diag("D1_0034_VERIFY_FUNCTIONS_OK")
    _genuine_pair(cur,_pairs()[0])
    _diag("D1_0034_VERIFY_PAIR_OK")
    # Django executor records 0034 only AFTER this RunPython returns; outer
    # maintenance must prove ledger82/core34 and independently bind actual
    # role/trigger/RLS digests. Source pins still dormant until explicit GO.

# Same already locked catalog relation/policy/trigger inventory, but no
# django_migrations, role owner/connection identity or application row read.
# Runtime must not be granted access to the maintenance ledger.
RUNTIME_SCOPE_SQL = r"""WITH wanted(relname) AS (VALUES ('auth_user'),('core_basepatientprofile'),('core_d1webauthnceremony'),('core_d1webauthncredential'),('core_d1accountbirth'),('core_d1productinitialconsumption'),('core_d1vaultinventory'),('core_d1provisionoperation'),('core_d1sessionchallenge'),('core_aiconsentreceipt'),('core_aimediaconsentgrant'),('core_auditlog'),('core_accountrightsoperation'),('core_authabusebucket')),
rels AS (SELECT w.relname,c.oid,c.relowner,c.relkind,c.relrowsecurity,c.relforcerowsecurity,c.relacl FROM wanted w LEFT JOIN pg_catalog.pg_class c ON c.oid=pg_catalog.to_regclass('public.'||w.relname))
SELECT r.relname,r.oid,r.relowner,r.relkind,r.relrowsecurity,r.relforcerowsecurity,
(SELECT COALESCE(jsonb_agg(jsonb_build_array(p.polname,p.polcmd,p.polpermissive,p.polroles::oid[],pg_catalog.pg_get_expr(p.polqual,p.polrelid),pg_catalog.pg_get_expr(p.polwithcheck,p.polrelid)) ORDER BY p.polname),'[]'::jsonb) FROM pg_catalog.pg_policy p WHERE p.polrelid=r.oid) policies,
(SELECT COALESCE(jsonb_agg(jsonb_build_array(t.tgname,t.tgtype,t.tgenabled,t.tgisinternal,t.tgdeferrable,t.tginitdeferred,t.tgconstraint<>0,t.tgnargs,ARRAY(SELECT a.attname::text FROM pg_catalog.pg_attribute a WHERE a.attrelid=t.tgrelid AND a.attnum=ANY(t.tgattr::smallint[]) ORDER BY a.attname::text),pg_catalog.pg_get_expr(t.tgqual,t.tgrelid),p.proname,pn.nspname,p.proowner,p.pronargs,p.prorettype='pg_catalog.trigger'::regtype,p.prosecdef,l.lanname,p.proconfig,p.prosrc) ORDER BY t.tgname),'[]'::jsonb) FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid JOIN pg_catalog.pg_namespace pn ON pn.oid=p.pronamespace JOIN pg_catalog.pg_language l ON l.oid=p.prolang WHERE t.tgrelid=r.oid AND NOT t.tgisinternal) triggers
FROM rels r ORDER BY r.relname"""


def runtime_scope_rows(cur):
    rows=_catalog_rows(cur,RUNTIME_SCOPE_SQL,("policies","triggers"))
    _require(len(rows)==14 and {r["relname"] for r in rows}==(PAIR_TABLES|{RATE_TABLE}))
    return rows


def verify_runtime_role_catalog(cur,role,oid,native_oid,rights_oid,expected_scope_sha):
    # Called only after root independently proved actual 0034 committed
    # ledger82/core34, exact fictive pair, distinct protected signer and
    # runtime credentials. No database ledger or unrelated account rows.
    users,refs=_pairs()
    _require(role in (NATIVE_ROLE,RIGHTS_ROLE) and type(native_oid) is int and type(rights_oid) is int
             and native_oid>0 and rights_oid>0 and native_oid!=rights_oid
             and oid==(native_oid if role==NATIVE_ROLE else rights_oid)
             and type(expected_scope_sha) is str and re.fullmatch(r"[0-9a-f]{64}",expected_scope_sha))
    cur.execute("""SELECT CURRENT_USER,SESSION_USER,
        pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid,
        pg_catalog.to_regrole(pg_catalog.quote_ident(SESSION_USER))::oid,
        pg_catalog.current_database(),NOT pg_catalog.pg_is_in_recovery(),
        pg_catalog.current_setting('session_replication_role')""")
    _require(cur.fetchone()==(role,role,oid,oid,"neondb",True,"origin"))
    # Final protected scope requires both real native/rights capabilities,
    # rate alive, registrar closed. This is not selected by a client flag.
    roles={REGISTRAR_ROLE:(REGISTRAR_OID,False),RATE_ROLE:(RATE_OID,True),
           NATIVE_ROLE:(native_oid,True),RIGHTS_ROLE:(rights_oid,True)}
    cur.execute("""SELECT rolname,oid,rolcanlogin,rolsuper,rolinherit,rolcreaterole,rolcreatedb,
        rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil,rolconfig IS NULL FROM pg_catalog.pg_roles
        WHERE rolname=ANY(%s)""",[list(roles)])
    actual=cur.fetchall()
    _require(len(actual)==4 and {r[0] for r in actual}==set(roles)
             and all(r[1:3]==roles[r[0]] and r[3:]==(False,False,False,False,False,False,-1,None,True) for r in actual))
    _role_membership(cur,REGISTRAR_OID)
    _role_membership(cur,RATE_OID)
    cur.execute("SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE usename=%s",[REGISTRAR_ROLE])
    _require(cur.fetchone()==(0,))
    _verify_role_effective(cur,oid,NATIVE_ACL,NATIVE_DELETE_TABLES) if role==NATIVE_ROLE else _verify_role_effective(cur,oid,RIGHTS_ACL)
    oids={REGISTRAR_ROLE:REGISTRAR_OID,RATE_ROLE:RATE_OID,NATIVE_ROLE:native_oid,RIGHTS_ROLE:rights_oid}
    plans=_policy_plan(users,refs);guards=_guard_plan(users,refs,native_oid,rights_oid);before=_preimage()
    rows=runtime_scope_rows(cur)
    for row in rows:
        table=row["relname"];old=before[table] if table!=NEW_TABLE else None
        _require(row["relkind"]=="r" and row["relowner"]==OWNER and row["relrowsecurity"] is True
                 and row["relforcerowsecurity"] is False and type(row["oid"]) is int and row["oid"]>0)
        if old:_require(row["oid"]==old["oid"])
        _verify_policies(row,plans,oids)
        _verify_triggers(row,old,guards)
    _verify_trigger_only_functions(cur,guards)
    _require(_sha(rows)==expected_scope_sha)
    return OWNER_PAIR


def install_product_authority(apps,schema_editor):
    _diag("D1_0034_INSTALL_BEGIN")
    users,refs=_pairs()
    conn=schema_editor.connection
    _require(conn.vendor=="postgresql" and conn.in_atomic_block and not conn.get_autocommit()
             and conn.features.can_rollback_ddl)
    with conn.cursor() as cur:
        # Outer preflight already locked all existing tables; no role creation
        # or privilege change occurs unless pair and exact pre-state passed.
        _existing_roles(cur)
        _genuine_pair(cur,users)
    _diag("D1_0034_INSTALL_BASELINE_OK")
    native_oid=_new_role(schema_editor,NATIVE_ROLE)
    _diag("D1_0034_NATIVE_ROLE_OK")
    rights_oid=_new_role(schema_editor,RIGHTS_ROLE)
    _diag("D1_0034_RIGHTS_ROLE_OK")
    _require(native_oid!=rights_oid)
    plans=_policy_plan(users,refs)
    guards=_guard_plan(users,refs,native_oid,rights_oid)
    _diag("D1_0034_PLANS_OK")
    # No grant before exact role-bound mutation guards and RLS are installed.
    for guard in guards:_apply_guard(schema_editor,guard)
    _diag("D1_0034_GUARDS_OK")
    for table in sorted(PAIR_TABLES):
        schema_editor.execute("ALTER TABLE public."+table+" ENABLE ROW LEVEL SECURITY")
    _diag("D1_0034_RLS_OK")
    for plan in plans:_apply_policy(schema_editor,plan)
    _diag("D1_0034_POLICIES_OK")
    _grant(schema_editor,NATIVE_ROLE,NATIVE_ACL,NATIVE_DELETE_TABLES)
    _diag("D1_0034_NATIVE_GRANTS_OK")
    _grant(schema_editor,RIGHTS_ROLE,RIGHTS_ACL)
    _diag("D1_0034_RIGHTS_GRANTS_OK")
    with conn.cursor() as cur:_verify_post(cur,plans,guards,native_oid,rights_oid)
    _diag("D1_0034_INSTALL_OK")


def reverse_refused(apps,schema_editor):
    # The whole forward migration rolls back on failed validation. Explicit
    # post-commit reverse is not an authority to delete genuine account state.
    raise RuntimeError("D1_0034_REVERSE_REQUIRES_SEPARATE_RECOVERY_PLAN")


class _DiagnosticCreateModel(migrations.CreateModel):
    def database_forwards(self,app_label,schema_editor,from_state,to_state):
        _diag("D1_0034_CREATE_MODEL_BEGIN")
        super().database_forwards(app_label,schema_editor,from_state,to_state)
        _diag("D1_0034_CREATE_MODEL_OK")


class _DiagnosticAddConstraint(migrations.AddConstraint):
    def database_forwards(self,app_label,schema_editor,from_state,to_state):
        _diag("D1_0034_ADD_UNIQUE_BEGIN")
        super().database_forwards(app_label,schema_editor,from_state,to_state)
        _diag("D1_0034_ADD_UNIQUE_OK")


class Migration(migrations.Migration):
    atomic=True
    dependencies=[("core","0033_d1_registrar_rate_acl")]
    operations=[
        migrations.RunPython(require_product_admission,reverse_refused),
        _DiagnosticCreateModel(
            name="AccountRightsOperation",
            fields=[
                ("operation_id",models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False,serialize=False)),
                ("owner_reference",models.UUIDField(editable=False)),
                ("scope",models.CharField(max_length=14,default="PROTECTED_DEV",editable=False)),
                ("purpose",models.CharField(max_length=16,choices=[("WITHDRAW_CONSENT","Withdraw"),("ERASE_ACCOUNT","Erase")],editable=False)),
                ("request_actor_evidence_ref",models.UUIDField(editable=False,unique=True)),
                ("status",models.CharField(max_length=16,choices=[("PENDING","Pending"),("INCOMPLETE","Incomplete"),("REVIEW_REQUIRED","Review"),("COMPLETED","Completed")],default="PENDING")),
                ("revision",models.PositiveIntegerField(default=0)),
                ("created_at",models.DateTimeField(auto_now_add=True)),
                ("updated_at",models.DateTimeField(auto_now=True)),
                ("completed_at",models.DateTimeField(null=True)),
                ("component_evidence_refs",models.JSONField(default=dict)),
                ("external_outcome",models.CharField(max_length=24,default="")),
                ("failure_category",models.CharField(max_length=20,choices=[("MISSING_EVIDENCE","Missing"),("AMBIGUOUS_EVIDENCE","Ambiguous"),("EVIDENCE_REJECTED","Rejected")],default="")),
                ("completion_record_ref",models.PositiveBigIntegerField(null=True,unique=True)),
                ("reconciliation_evidence_ref",models.UUIDField(null=True)),
                ("audit_receipt_id",models.PositiveBigIntegerField(null=True,unique=True)),
            ],
            options={"constraints":[
                models.CheckConstraint(condition=Q(scope="PROTECTED_DEV"),name="r3_rights_protected_dev_only"),
                models.CheckConstraint(condition=Q(purpose__in=["WITHDRAW_CONSENT","ERASE_ACCOUNT"]),name="r3_rights_known_purpose"),
                models.CheckConstraint(condition=Q(status__in=["PENDING","INCOMPLETE","REVIEW_REQUIRED","COMPLETED"]),name="r3_rights_known_status"),
                models.CheckConstraint(condition=(Q(status="COMPLETED",completed_at__isnull=False,audit_receipt_id__isnull=False,audit_receipt_id__gt=0)|(~Q(status="COMPLETED")&Q(completed_at__isnull=True,completion_record_ref__isnull=True))),name="r3_rights_final_time"),
                models.CheckConstraint(condition=(Q(status="COMPLETED",purpose="ERASE_ACCOUNT",completion_record_ref__isnull=False,completion_record_ref__gt=0)|(~Q(status="COMPLETED",purpose="ERASE_ACCOUNT")&Q(completion_record_ref__isnull=True))),name="r3_rights_erase_record"),
                models.CheckConstraint(condition=(~Q(status="COMPLETED")|Q(failure_category="")),name="r3_rights_final_no_failure"),
                models.CheckConstraint(condition=(~Q(status="COMPLETED",purpose="WITHDRAW_CONSENT")|Q(external_outcome="",component_evidence_refs__has_keys=["owner","profile_cleared","receipts_revoked","media_grants_revoked","local_commit","audit_confirmed"])),name="r3_rights_withdraw_receipts"),
                models.CheckConstraint(condition=(~Q(status="COMPLETED",purpose="ERASE_ACCOUNT")|Q(external_outcome__in=["VERIFIED_ERASED","VERIFIED_NOT_APPLICABLE"],component_evidence_refs__has_keys=["owner","durable_request","cleanup_confirmed","external_outcome","local_commit","completion_record","audit_confirmed","session_invalidated","vault_disposition"])),name="r3_rights_erase_receipts"),
            ]}
        ),
        # Conditional unique index must be installed now, not deferred to
        # schema_editor exit after the existing exact catalogue verification.
        _DiagnosticAddConstraint(model_name="accountrightsoperation",
            constraint=models.UniqueConstraint(fields=["owner_reference"],condition=Q(status__in=["PENDING","INCOMPLETE","REVIEW_REQUIRED"]),name="r3_rights_one_active_owner")),
        # Combined role/ACL/RLS/guards in same transaction, reverse forbidden.
        migrations.RunPython(install_product_authority,reverse_refused),
    ]
