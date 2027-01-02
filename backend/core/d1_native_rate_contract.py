"""Protected native scope extension contract; no rate policy or role mutation."""
import hashlib
import json
import re

from core.d1_native_review_db import NativeReviewRefused

# Existing approved native caps; registration is permanently closed here.
RULES = {"login_ip":(20,600),"login_account":(10,600),
         "d1_probe_ip":(30,600),"d1_probe_account":(8,600)}
RATE_SCOPE_CATALOG_SHA = "d0b9ff244651b51f6bd3855966fd857d6370a2c6fd0c2ce37e5e9085602931e3"


def _require(ok):
    if not ok:
        raise NativeReviewRefused("D1_RATE_SCOPE_CATALOG_REFUSED")


def verify_rate_scope_catalog(cur,oid,*,status_only=False):
    _require(type(status_only) is bool)
    _require(type(RATE_SCOPE_CATALOG_SHA) is str and re.fullmatch(r"[0-9a-f]{64}",RATE_SCOPE_CATALOG_SHA))
    from core import d1_native_review_db as native_db
    _require(native_db.native_review_enabled() and native_db.NATIVE_BINDING_APPROVED is True)
    module=native_db.authority_module()
    _require(oid==module.RATE_OID)
    roles={module.REGISTRAR_ROLE:(module.REGISTRAR_OID,False),module.RATE_ROLE:(oid,True),
           module.NATIVE_ROLE:(native_db.NATIVE_ROLE_OID,not status_only),module.RIGHTS_ROLE:(native_db.RIGHTS_ROLE_OID,not status_only)}
    cur.execute("""SELECT rolname,oid,rolcanlogin,rolsuper,rolinherit,rolcreaterole,rolcreatedb,
             rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil,rolconfig IS NULL FROM pg_catalog.pg_roles
             WHERE rolname=ANY(%s)""",[list(roles)])
    actual=cur.fetchall()
    _require(len(actual)==4 and {r[0] for r in actual}==set(roles)
             and all(r[1:3]==roles[r[0]] and r[3:]==(False,False,False,False,False,False,-1,None,True) for r in actual))
    for role_oid,_ in roles.values():module._role_membership(cur,role_oid)
    cur.execute("SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE usename=%s",[module.REGISTRAR_ROLE])
    _require(cur.fetchone()==(0,))
    if status_only:
        # Anonymous R2 status must never rely on active identity sessions.
        cur.execute("SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE usename=ANY(%s)",
                    [[module.NATIVE_ROLE,module.RIGHTS_ROLE]])
        _require(cur.fetchone()==(0,))
    scoped_acl={"core_authabusebucket":{"SELECT":"id scope key_hash window_started_at count updated_at",
                 "INSERT":"scope key_hash window_started_at count updated_at","UPDATE":"window_started_at count updated_at"}}
    module._verify_role_effective(cur,oid,scoped_acl)
    _require(module._sha(module.runtime_scope_rows(cur))==native_db.RUNTIME_SCOPE_SHA256)
    cur.execute("""SELECT c.relowner,c.relkind,c.relrowsecurity,c.relforcerowsecurity,
              (SELECT count(*) FROM pg_catalog.aclexplode(c.relacl) x WHERE x.grantee<>c.relowner),
              (SELECT count(*) FROM pg_catalog.pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal)
             FROM pg_catalog.pg_class c WHERE c.oid='public.core_authabusebucket'::regclass""")
    _require(cur.fetchall()==[(16390,"r",True,False,0,0)])
    cur.execute("""SELECT n.nspname,c.relname,a.attname,x.privilege_type,x.grantee,x.grantor,x.is_grantable
               FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
               JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
               CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) x
               WHERE c.oid='public.core_authabusebucket'::regclass AND x.grantee<>16390 ORDER BY 1,2,3,4,5""")
    acl=cur.fetchall()
    expected={( "public","core_authabusebucket",name,op,oid,16390,False)
      for op,names in {"SELECT":"id scope key_hash window_started_at count updated_at",
                       "INSERT":"scope key_hash window_started_at count updated_at",
                       "UPDATE":"window_started_at count updated_at"}.items() for name in names.split()}
    _require(len(acl)==len(expected) and set(acl)==expected)
    cur.execute("""SELECT polname::text,polcmd,polpermissive,polroles::oid[],
                pg_catalog.pg_get_expr(polqual,polrelid),pg_catalog.pg_get_expr(polwithcheck,polrelid)
               FROM pg_catalog.pg_policy WHERE polrelid='public.core_authabusebucket'::regclass ORDER BY polname""")
    policies=cur.fetchall()
    _require([(n,c,p,r,q is not None,w is not None) for n,c,p,r,q,w in policies]==[
        ("d1_register_rate_insert_v1","a",True,[oid],False,True),
        ("d1_register_rate_read_v1","r",True,[oid],True,False),
        ("d1_register_rate_update_v1","w",True,[oid],True,True)])
    _require(hashlib.sha256(json.dumps(policies,ensure_ascii=True,separators=(",",":")).encode("ascii")).hexdigest()==RATE_SCOPE_CATALOG_SHA)
    cur.execute("""SELECT conname::text,contype,convalidated,pg_catalog.pg_get_constraintdef(oid,true)
               FROM pg_catalog.pg_constraint WHERE conrelid='public.core_authabusebucket'::regclass ORDER BY conname""")
    _require(cur.fetchall()==[("core_auth_abuse_scope_key_uniq","u",True,"UNIQUE (scope, key_hash)"),
        ("core_authabusebucket_count_check","c",True,"CHECK (count >= 0)"),
        ("core_authabusebucket_pkey","p",True,"PRIMARY KEY (id)")])
