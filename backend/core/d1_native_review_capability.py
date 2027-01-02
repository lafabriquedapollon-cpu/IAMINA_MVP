"""Exact protected native role capability draft, no DDL or grants."""
import hashlib
import json
import re

from core.d1_native_review_db import NativeReviewRefused

OWNER = 16390
ACL = {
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
DELETE_TABLES = frozenset({"core_d1webauthnceremony","core_d1sessionchallenge"})


def _require(ok):
    if not ok:
        raise NativeReviewRefused("D1_NATIVE_CAPABILITY_REFUSED")


def _sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, separators=(",",":"), sort_keys=False).encode("ascii")).hexdigest()


def verify_native_catalog(cur, oid, trigger_sha, role_sha):
    # These two digests are literal source pins only after reviewed actual
    # catalog/role acquisition. Never learn a pin from a request or at runtime.
    _require(type(trigger_sha) is str and re.fullmatch(r"[0-9a-f]{64}",trigger_sha)
             and type(role_sha) is str and re.fullmatch(r"[0-9a-f]{64}",role_sha))
    cur.execute("""SELECT a.roleid,a.member,a.grantor,a.admin_option,a.inherit_option,a.set_option,
                          m.rolname,g.rolname,g.rolsuper
                     FROM pg_catalog.pg_auth_members a JOIN pg_catalog.pg_roles m ON m.oid=a.member
                     JOIN pg_catalog.pg_roles g ON g.oid=a.grantor
                    WHERE a.roleid=%s OR a.member=%s""",[oid,oid])
    membership=cur.fetchall()
    _require(membership==[(oid,OWNER,10,True,False,False,"neondb_owner","cloud_admin",True)])
    cur.execute("""SELECT (SELECT count(*) FROM pg_catalog.pg_class WHERE relowner=%s),
                          (SELECT count(*) FROM pg_catalog.pg_namespace WHERE nspowner=%s),
                          (SELECT count(*) FROM pg_catalog.pg_proc WHERE proowner=%s),
                          (SELECT count(*) FROM pg_catalog.pg_database WHERE datdba=%s),
                          (SELECT count(*) FROM pg_catalog.pg_default_acl WHERE defaclrole=%s),
                          (SELECT count(*) FROM pg_catalog.pg_db_role_setting WHERE setrole=%s)""",[oid]*6)
    ownership=cur.fetchone()
    _require(ownership==(0,0,0,0,0,0))
    cur.execute("""SELECT pg_catalog.has_database_privilege(%s::oid,d.oid,'CONNECT'),
                          pg_catalog.has_database_privilege(%s::oid,d.oid,'TEMPORARY'),
                          pg_catalog.has_database_privilege(%s::oid,d.oid,'CREATE'),
                          EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(d.datacl,pg_catalog.acldefault('d',d.datdba))) x WHERE x.grantee=%s),
                          ARRAY(SELECT x.privilege_type FROM pg_catalog.aclexplode(COALESCE(d.datacl,pg_catalog.acldefault('d',d.datdba))) x WHERE x.grantee=0 ORDER BY x.privilege_type)
                     FROM pg_catalog.pg_database d WHERE d.datname=pg_catalog.current_database()""",[oid]*4)
    db=cur.fetchall()
    _require(db==[(True,True,False,False,["CONNECT","TEMPORARY"])])
    cur.execute("""SELECT n.nspname,pg_catalog.has_schema_privilege(%s::oid,n.oid,'USAGE'),
                          pg_catalog.has_schema_privilege(%s::oid,n.oid,'CREATE'),
                          EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) x WHERE x.grantee=%s),
                          ARRAY(SELECT x.privilege_type FROM pg_catalog.aclexplode(COALESCE(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) x WHERE x.grantee=0 ORDER BY x.privilege_type)
                     FROM pg_catalog.pg_namespace n
                    WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                    ORDER BY n.nspname""",[oid]*3)
    schemas=cur.fetchall()
    _require(schemas==[("e16_source",False,False,False,[]),("public",True,False,False,["USAGE"])])
    cur.execute("""SELECT n.nspname,c.relname,v.privilege
                    FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                    CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE'),('REFERENCES'),('TRIGGER')) v(privilege)
                   WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                     AND c.relkind IN ('r','p','v','m','f')
                     AND pg_catalog.has_table_privilege(%s::oid,c.oid,v.privilege)
                   ORDER BY 1,2,3""",[oid])
    tables=cur.fetchall()
    expected_tables={("public",r,"DELETE") for r in DELETE_TABLES}
    _require(len(tables)==len(expected_tables) and set(tables)==expected_tables)
    cur.execute("""SELECT n.nspname,c.relname,x.privilege_type,x.grantee,x.grantor,x.is_grantable
                    FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                    CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) x
                   WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                     AND c.relkind IN ('r','p','v','m','f','S') AND x.grantee IN (0,%s)
                   ORDER BY 1,2,3,4""",[oid])
    direct_tables=cur.fetchall()
    _require(len(direct_tables)==len(expected_tables)
             and set(direct_tables)=={(*e,oid,OWNER,False) for e in expected_tables})
    cur.execute("""SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                   WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                     AND c.relkind='S' AND pg_catalog.has_sequence_privilege(%s::oid,c.oid,'USAGE,SELECT,UPDATE')""",[oid])
    _require(cur.fetchone()==(0,))
    cur.execute("""SELECT n.nspname,c.relname,a.attname,v.privilege
                    FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
                    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                    CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('REFERENCES')) v(privilege)
                   WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                     AND c.relkind IN ('r','p','v','m','f') AND a.attnum>0 AND NOT a.attisdropped
                     AND pg_catalog.has_column_privilege(%s::oid,c.oid,a.attnum,v.privilege)
                   ORDER BY 1,2,3,4""",[oid])
    cols=cur.fetchall()
    expected={("public",r,c,a) for r,ops in ACL.items() for a,cs in ops.items() for c in cs.split()}
    _require(len(cols)==len(expected) and set(cols)==expected)
    cur.execute("""SELECT n.nspname,c.relname,a.attname,x.privilege_type,x.grantee,x.grantor,x.is_grantable
                    FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
                    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                    CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) x
                   WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                     AND c.relkind IN ('r','p','v','m','f') AND a.attnum>0 AND NOT a.attisdropped
                     AND x.grantee IN (0,%s) ORDER BY 1,2,3,4,5""",[oid])
    direct_cols=cur.fetchall()
    _require(len(direct_cols)==len(expected) and set(direct_cols)=={(*e,oid,OWNER,False) for e in expected})
    cur.execute("""SELECT n.nspname,p.proname,p.oid,p.prosecdef,
                          pg_catalog.has_function_privilege(%s::oid,p.oid,'EXECUTE'),
                          EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) x WHERE x.grantee=%s)
                    FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                   WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                   ORDER BY 1,2,3""",[oid,oid])
    routines=cur.fetchall()
    _require(all(not (r[3] and r[4]) and not r[5] for r in routines))
    cur.execute("""SELECT d.deptype,d.classid::text,d.objid,d.objsubid,d.dbid
                    FROM pg_catalog.pg_shdepend d
                   WHERE d.refclassid='pg_catalog.pg_authid'::regclass AND d.refobjid=%s
                   ORDER BY 1,2,3,4,5""",[oid])
    deps=cur.fetchall()
    _require(_sha([membership,ownership,db,schemas,tables,direct_tables,cols,direct_cols,routines,deps])==role_sha)
    # Exact all public noninternal trigger bodies and metadata are independently
    # bound only after actual role guards/ACL are installed and reviewed.
    cur.execute("""SELECT c.relname::text,t.tgname::text,p.proname::text,pn.nspname::text,
                          t.tgtype,t.tgenabled,t.tgisinternal,t.tgdeferrable,t.tginitdeferred,
                          t.tgconstraint<>0,t.tgnargs,
                          ARRAY(SELECT a.attname::text FROM pg_catalog.pg_attribute a
                                WHERE a.attrelid=t.tgrelid AND a.attnum=ANY(t.tgattr::smallint[])
                                ORDER BY a.attname::text),
                          pg_catalog.pg_get_expr(t.tgqual,t.tgrelid),p.proowner,p.pronargs,
                          p.prorettype='pg_catalog.trigger'::regtype,p.prosecdef,l.lanname::text,p.proconfig,p.prosrc
                    FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
                    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                    JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid JOIN pg_catalog.pg_namespace pn ON pn.oid=p.pronamespace
                    JOIN pg_catalog.pg_language l ON l.oid=p.prolang
                   WHERE n.nspname='public' AND NOT t.tgisinternal ORDER BY c.relname,t.tgname""")
    triggers=cur.fetchall()
    _require(_sha(triggers)==trigger_sha)
