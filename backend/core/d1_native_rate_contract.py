"""Protected native scope extension contract; no rate policy or role mutation."""
import hashlib
import json
import re

from core.d1_native_review_db import NativeReviewRefused

# Existing legacy rule caps, no password_reset or general proof/hold route.
RULES = {"register_ip":(10,3600),"register_account":(5,3600),
         "login_ip":(20,600),"login_account":(10,600),
         "d1_probe_ip":(30,600),"d1_probe_account":(8,600)}
RATE_SCOPE_CATALOG_SHA = None


def _require(ok):
    if not ok:
        raise NativeReviewRefused("D1_RATE_SCOPE_CATALOG_REFUSED")


def verify_rate_scope_catalog(cur,oid):
    _require(type(RATE_SCOPE_CATALOG_SHA) is str and re.fullmatch(r"[0-9a-f]{64}",RATE_SCOPE_CATALOG_SHA))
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
