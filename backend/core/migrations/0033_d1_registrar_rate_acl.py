"""Dormant exact direct D1 registrar/rate ACL and RLS source-only."""
from __future__ import annotations

import hashlib
import re
from django.db import migrations

BOUND_REVISION_APPROVED = True
OWNER = 16390
REGISTRAR = "iamina_d1_registrar_v1"
REGISTRAR_OID = 212992
RATE = "iamina_d1_rate_v1"
REGISTRAR_SQL = r"""-- SOURCE-ONLY. Require exact role OID 212992 NOLOGIN and zero ACL preflight.
-- Execute only under separately authorized durable maintenance transaction.
GRANT INSERT (password,last_login,is_superuser,username,first_name,last_name,email,is_staff,is_active,date_joined) ON TABLE public.auth_user TO iamina_d1_registrar_v1;
GRANT SELECT (email,id) ON TABLE public.auth_user TO iamina_d1_registrar_v1;
GRANT INSERT (patient_id,firebase_uid,auth_token_version,preferred_language,ai_consent_given_at,ai_consent_notice_version,ai_consent_notice_hash,ai_consent_notice_locale,premium_valid_until,gender,date_of_birth,weight,height,created_at,updated_at) ON TABLE public.core_basepatientprofile TO iamina_d1_registrar_v1;
GRANT SELECT (id,patient_id) ON TABLE public.core_basepatientprofile TO iamina_d1_registrar_v1;
GRANT INSERT (owner_id,profile_anchor,origin,birth_nonce,birth_xid,born_at,held) ON TABLE public.core_d1accountbirth TO iamina_d1_registrar_v1;
GRANT UPDATE (profile_anchor,held) ON TABLE public.core_d1accountbirth TO iamina_d1_registrar_v1;
GRANT SELECT (owner_id,profile_anchor,birth_nonce,birth_xid,origin,held) ON TABLE public.core_d1accountbirth TO iamina_d1_registrar_v1;
"""
RATE_SQL = r"""-- SOURCE-ONLY A. Separate dormant narrow role and register-scope RLS.
-- Requires distinct owner authorization, exact collision/ownership/ACL preflight,
-- one atomic maintenance and independently checked actual role membership.
CREATE ROLE iamina_d1_rate_v1 NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER TABLE public.core_authabusebucket ENABLE ROW LEVEL SECURITY;
CREATE POLICY d1_register_rate_read_v1 ON public.core_authabusebucket AS PERMISSIVE FOR SELECT TO iamina_d1_rate_v1 USING (scope IN ('register_ip','register_account') AND key_hash ~ '^[0-9a-f]{64}$');
CREATE POLICY d1_register_rate_insert_v1 ON public.core_authabusebucket AS PERMISSIVE FOR INSERT TO iamina_d1_rate_v1 WITH CHECK (scope IN ('register_ip','register_account') AND key_hash ~ '^[0-9a-f]{64}$' AND count BETWEEN 0 AND CASE WHEN scope='register_ip' THEN 10 ELSE 5 END);
CREATE POLICY d1_register_rate_update_v1 ON public.core_authabusebucket AS PERMISSIVE FOR UPDATE TO iamina_d1_rate_v1 USING (scope IN ('register_ip','register_account') AND key_hash ~ '^[0-9a-f]{64}$') WITH CHECK (scope IN ('register_ip','register_account') AND key_hash ~ '^[0-9a-f]{64}$' AND count BETWEEN 0 AND CASE WHEN scope='register_ip' THEN 10 ELSE 5 END);
GRANT SELECT (id,scope,key_hash,window_started_at,count,updated_at) ON TABLE public.core_authabusebucket TO iamina_d1_rate_v1;
GRANT INSERT (scope,key_hash,window_started_at,count,updated_at) ON TABLE public.core_authabusebucket TO iamina_d1_rate_v1;
GRANT UPDATE (window_started_at,count,updated_at) ON TABLE public.core_authabusebucket TO iamina_d1_rate_v1;
"""
ACL = {
    REGISTRAR: {
        "auth_user": {"INSERT": "password last_login is_superuser username first_name last_name email is_staff is_active date_joined", "SELECT": "email id"},
        "core_basepatientprofile": {"INSERT": "patient_id firebase_uid auth_token_version preferred_language ai_consent_given_at ai_consent_notice_version ai_consent_notice_hash ai_consent_notice_locale premium_valid_until gender date_of_birth weight height created_at updated_at", "SELECT": "id patient_id"},
        "core_d1accountbirth": {"INSERT": "owner_id profile_anchor origin birth_nonce birth_xid born_at held", "UPDATE": "profile_anchor held", "SELECT": "owner_id profile_anchor birth_nonce birth_xid origin held"},
    },
    RATE: {
        "core_authabusebucket": {"SELECT": "id scope key_hash window_started_at count updated_at", "INSERT": "scope key_hash window_started_at count updated_at", "UPDATE": "window_started_at count updated_at"},
    },
}
POLICIES = {
    "d1_register_rate_read_v1": ("r", True, False),
    "d1_register_rate_insert_v1": ("a", False, True),
    "d1_register_rate_update_v1": ("w", True, True),
}


def _require(ok):
    if not ok:
        raise RuntimeError("D1_REGISTRAR_RATE_ACL_REFUSED")


def _expected(role, installed):
    return {
        ("public", relation, column, privilege)
        for relation, entries in ACL[role].items()
        for privilege, fields in entries.items()
        for column in fields.split()
    } if installed else set()


def _role(cursor, role, installed):
    cursor.execute("""SELECT oid,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,
                              rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil,rolconfig IS NULL
                         FROM pg_catalog.pg_roles WHERE rolname=%s""", [role])
    rows = cursor.fetchall()
    if role == RATE and not installed:
        _require(rows == [])
        return None
    _require(len(rows) == 1)
    oid = rows[0][0]
    _require(type(oid) is int and oid > 0 and
             (oid == REGISTRAR_OID if role == REGISTRAR else oid != REGISTRAR_OID)
             and rows[0][1:] == (False,False,False,False,False,False,False,-1,None,True))
    cursor.execute("""SELECT a.roleid,a.member,a.grantor,a.admin_option,a.inherit_option,a.set_option,
                              m.rolname,g.rolname,g.rolsuper
                         FROM pg_catalog.pg_auth_members a
                         JOIN pg_catalog.pg_roles m ON m.oid=a.member
                         JOIN pg_catalog.pg_roles g ON g.oid=a.grantor
                        WHERE a.roleid=%s OR a.member=%s""", [oid,oid])
    _require(cursor.fetchall() == [(oid,OWNER,10,True,False,False,"neondb_owner","cloud_admin",True)])
    cursor.execute("""SELECT (SELECT count(*) FROM pg_catalog.pg_class WHERE relowner=%s),
                              (SELECT count(*) FROM pg_catalog.pg_namespace WHERE nspowner=%s),
                              (SELECT count(*) FROM pg_catalog.pg_proc WHERE proowner=%s),
                              (SELECT count(*) FROM pg_catalog.pg_database WHERE datdba=%s),
                              (SELECT count(*) FROM pg_catalog.pg_default_acl WHERE defaclrole=%s),
                              (SELECT count(*) FROM pg_catalog.pg_db_role_setting WHERE setrole=%s)""", [oid]*6)
    _require(cursor.fetchone() == (0,0,0,0,0,0))
    cursor.execute("""SELECT pg_catalog.has_database_privilege(%s::oid,d.oid,'CONNECT'),
                              pg_catalog.has_database_privilege(%s::oid,d.oid,'TEMPORARY'),
                              pg_catalog.has_database_privilege(%s::oid,d.oid,'CREATE'),
                              EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(d.datacl,pg_catalog.acldefault('d',d.datdba))) x WHERE x.grantee=%s),
                              ARRAY(SELECT x.privilege_type FROM pg_catalog.aclexplode(COALESCE(d.datacl,pg_catalog.acldefault('d',d.datdba))) x WHERE x.grantee=0 ORDER BY x.privilege_type)
                         FROM pg_catalog.pg_database d WHERE d.datname=pg_catalog.current_database()""", [oid]*4)
    _require(cursor.fetchall() == [(True,True,False,False,["CONNECT","TEMPORARY"])])
    cursor.execute("""SELECT n.nspname,pg_catalog.has_schema_privilege(%s::oid,n.oid,'USAGE'),
                              pg_catalog.has_schema_privilege(%s::oid,n.oid,'CREATE'),
                              EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) x WHERE x.grantee=%s),
                              ARRAY(SELECT x.privilege_type FROM pg_catalog.aclexplode(COALESCE(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) x WHERE x.grantee=0 ORDER BY x.privilege_type)
                         FROM pg_catalog.pg_namespace n
                        WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                        ORDER BY n.nspname""", [oid]*3)
    _require(cursor.fetchall() == [("e16_source",False,False,False,[]),("public",True,False,False,["USAGE"])])
    cursor.execute("""SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                        WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                          AND c.relkind IN ('r','p','v','m','f','S')
                          AND (CASE WHEN c.relkind='S' THEN pg_catalog.has_sequence_privilege(%s::oid,c.oid,'USAGE,SELECT,UPDATE')
                                    ELSE pg_catalog.has_table_privilege(%s::oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') END
                               OR EXISTS(SELECT 1 FROM pg_catalog.aclexplode(c.relacl) x WHERE x.grantee IN (0,%s)))""", [oid]*3)
    _require(cursor.fetchone() == (0,))
    cursor.execute("""SELECT n.nspname,c.relname,a.attname,v.privilege
                         FROM pg_catalog.pg_attribute a
                         JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
                         JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                         CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('REFERENCES')) v(privilege)
                        WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                          AND c.relkind IN ('r','p','v','m','f') AND a.attnum>0 AND NOT a.attisdropped
                          AND pg_catalog.has_column_privilege(%s::oid,c.oid,a.attnum,v.privilege)""", [oid])
    effective = cursor.fetchall()
    expected = _expected(role,installed)
    _require(len(effective)==len(expected) and set(effective)==expected)
    cursor.execute("""SELECT n.nspname,c.relname,a.attname,x.privilege_type,x.grantee,x.grantor,x.is_grantable
                         FROM pg_catalog.pg_attribute a
                         JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
                         JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                         CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) x
                        WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                          AND c.relkind IN ('r','p','v','m','f') AND a.attnum>0 AND NOT a.attisdropped
                          AND x.grantee IN (0,%s)""", [oid])
    direct = cursor.fetchall()
    _require(len(direct)==len(expected) and
             set(direct)=={(*entry,oid,OWNER,False) for entry in expected})
    cursor.execute("""SELECT n.nspname,count(*),
                              count(*) FILTER(WHERE pg_catalog.has_function_privilege(%s::oid,p.oid,'EXECUTE')),
                              count(*) FILTER(WHERE p.prosecdef AND pg_catalog.has_function_privilege(%s::oid,p.oid,'EXECUTE')),
                              count(*) FILTER(WHERE EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) x WHERE x.grantee=%s)),
                              count(*) FILTER(WHERE EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) x WHERE x.grantee=0 AND x.privilege_type='EXECUTE'))
                         FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                        WHERE pg_catalog.left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                        GROUP BY n.nspname ORDER BY n.nspname""", [oid]*3)
    _require(cursor.fetchall() == [("e16_source",1,0,0,0,0),("public",17,17,0,0,17)])
    cursor.execute("""SELECT d.deptype,d.classid='pg_catalog.pg_class'::regclass,
                              d.classid='pg_catalog.pg_policy'::regclass,
                              d.dbid=(SELECT oid FROM pg_catalog.pg_database WHERE datname=pg_catalog.current_database()),
                              c.relname::text,a.attname::text,p.polname::text
                         FROM pg_catalog.pg_shdepend d
                         LEFT JOIN pg_catalog.pg_class c ON d.classid='pg_catalog.pg_class'::regclass AND c.oid=d.objid
                         LEFT JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid AND a.attnum=d.objsubid
                         LEFT JOIN pg_catalog.pg_policy p ON d.classid='pg_catalog.pg_policy'::regclass AND p.oid=d.objid
                        WHERE d.refclassid='pg_catalog.pg_authid'::regclass AND d.refobjid=%s""", [oid])
    deps=cursor.fetchall()
    if not installed:
        _require(deps==[])
    else:
        expected_cols={(r,c) for _,r,c,_ in expected}
        for kind,is_class,is_policy,db_match,relation,column,policy in deps:
            _require(db_match and ((kind=="a" and is_class and not is_policy and
                      (relation,column) in expected_cols and policy is None)
                     or (role==RATE and kind=="r" and is_policy and not is_class and
                         relation is None and column is None and policy in POLICIES)))
        _require({(r,c) for k,x,y,z,r,c,p in deps if k=="a"}==expected_cols)
        if role==RATE:
            _require({p for k,x,y,z,r,c,p in deps if k=="r"}==set(POLICIES))
    return oid


_TOKEN = re.compile(r"""'(?:[^']|'')*'|"[a-z_]+"|::|>=|<=|=|~|\(|\)|\[|\]|,|[A-Za-z_][A-Za-z0-9_]*|[0-9]+""")


def _tokens(expression):
    if type(expression) is not str:
        return None
    out=[]
    end=0
    for match in _TOKEN.finditer(expression):
        if expression[end:match.start()].strip():
            return None
        value=match.group()
        end=match.end()
        if value.startswith("'"):
            out.append(value)
        elif value.startswith('"'):
            out.append(value[1:-1])
        elif value not in ("(",")"):
            out.append(value.lower())
    if expression[end:].strip():
        return None
    # Only expected string-operand deparser casts. Never normalize casts of
    # count, numeric bounds, CASE results, or any other semantic operand.
    result=[]
    i=0
    previous_cast=False
    register_literals={"'register_ip'","'register_account'"}
    regex_literal="'^[0-9a-f]{64}$'"
    array_suffix=["array","[","'register_ip'",",","'register_account'","]"]
    while i<len(out):
        if out[i]=="::":
            if previous_cast or not result:
                return None
            previous=result[-1]
            i+=1
            if out[i:i+2]==["character","varying"]:
                cast_type="varchar"
                i+=2
            elif out[i:i+1] in (["text"],["varchar"]):
                cast_type=out[i]
                i+=1
            else:
                return None
            is_array=out[i:i+2]==["[","]"]
            if is_array:
                if result[-6:]!=array_suffix:
                    return None
                i+=2
            elif previous in ("scope","key_hash",regex_literal):
                if cast_type!="text":
                    return None
            elif previous not in register_literals:
                return None
            previous_cast=True
        else:
            result.append(out[i])
            i+=1
            previous_cast=False
    return tuple(result)


def _policy_expression(expression, write):
    base = _tokens("scope = ANY ARRAY ['register_ip','register_account'] AND key_hash ~ '^[0-9a-f]{64}$'")
    write_tail = _tokens("AND count >= 0 AND count <= CASE WHEN scope = 'register_ip' THEN 10 ELSE 5 END")
    between_tail = _tokens("AND count BETWEEN 0 AND CASE WHEN scope = 'register_ip' THEN 10 ELSE 5 END")
    value = _tokens(expression)
    return value == base if not write else value in (base+write_tail,base+between_tail)


def _rate_table(cursor, installed, oid):
    cursor.execute("""SELECT c.relowner,c.relkind,c.relrowsecurity,c.relforcerowsecurity,
                             (SELECT count(*) FROM pg_catalog.aclexplode(c.relacl) x WHERE x.grantee<>c.relowner),
                             (SELECT count(*) FROM pg_catalog.pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal)
                        FROM pg_catalog.pg_class c WHERE c.oid='public.core_authabusebucket'::regclass""")
    _require(cursor.fetchall()==[(OWNER,"r",installed,False,0,0)])
    cursor.execute("""SELECT count(*) FROM pg_catalog.pg_attribute a
                         CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) x
                        WHERE a.attrelid='public.core_authabusebucket'::regclass
                          AND x.grantee NOT IN (%s,%s)""", [OWNER,oid if installed else 0])
    _require(cursor.fetchone()==(0,))
    cursor.execute("""SELECT a.attname::text,a.attidentity,pg_catalog.pg_get_expr(d.adbin,d.adrelid)
                         FROM pg_catalog.pg_attribute a
                         LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
                        WHERE a.attrelid='public.core_authabusebucket'::regclass AND a.attnum>0 AND NOT a.attisdropped
                        ORDER BY a.attnum""")
    _require(cursor.fetchall()==[("id","d",None),("scope","",None),("key_hash","",None),
                                 ("window_started_at","",None),("count","",None),("updated_at","",None)])
    cursor.execute("""SELECT conname::text,contype,convalidated,pg_catalog.pg_get_constraintdef(oid,true)
                         FROM pg_catalog.pg_constraint WHERE conrelid='public.core_authabusebucket'::regclass
                         ORDER BY conname""")
    _require(cursor.fetchall()==[("core_auth_abuse_scope_key_uniq","u",True,"UNIQUE (scope, key_hash)"),
                                  ("core_authabusebucket_count_check","c",True,"CHECK (count >= 0)"),
                                  ("core_authabusebucket_pkey","p",True,"PRIMARY KEY (id)")])
    cursor.execute("""SELECT polname::text,polcmd,polpermissive,polroles::oid[],
                              pg_catalog.pg_get_expr(polqual,polrelid),
                              pg_catalog.pg_get_expr(polwithcheck,polrelid)
                         FROM pg_catalog.pg_policy WHERE polrelid='public.core_authabusebucket'::regclass""")
    rows=cursor.fetchall()
    if not installed:
        _require(rows==[])
    else:
        _require(len(rows)==3 and {row[0] for row in rows}==set(POLICIES))
        for name,cmd,permissive,roles,qual,check in rows:
            expected_cmd,uses_qual,uses_check=POLICIES[name]
            _require(cmd==expected_cmd and permissive is True and roles==[oid]
                     and (_policy_expression(qual,False) if uses_qual else qual is None)
                     and (_policy_expression(check,True) if uses_check else check is None))


def verify_acl_phase(connection, installed):
    _require(connection.vendor=="postgresql" and connection.in_atomic_block and not connection.get_autocommit())
    with connection.cursor() as cursor:
        cursor.execute("""SELECT CURRENT_USER,SESSION_USER,pg_catalog.current_database(),
                                  NOT pg_catalog.pg_is_in_recovery(),
                                  pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid,
                                  pg_catalog.current_setting('session_replication_role')""")
        _require(cursor.fetchone()==("neondb_owner","neondb_owner","neondb",True,OWNER,"origin"))
        cursor.execute("""SELECT rolcreaterole,rolbypassrls,pg_catalog.current_setting('createrole_self_grant')
                             FROM pg_catalog.pg_roles WHERE oid=%s AND rolname='neondb_owner'""",[OWNER])
        _require(cursor.fetchall()==[(True,True,"")])
        _role(cursor,REGISTRAR,installed)
        oid=_role(cursor,RATE,installed)
        _rate_table(cursor,installed,oid)
        # Identity-generated IDs only; no sequence privilege is introduced.
        cursor.execute("""SELECT c.relname::text,a.attidentity,pg_catalog.pg_get_serial_sequence('public.'||c.relname,a.attname),
                                  pg_catalog.pg_get_expr(d.adbin,d.adrelid)
                         FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                         JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
                         LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
                        WHERE n.nspname='public' AND c.relname IN ('auth_user','core_basepatientprofile','core_d1accountbirth','core_authabusebucket')
                          AND a.attname='id' ORDER BY c.relname""")
        _require(cursor.fetchall()==[("auth_user","d","public.auth_user_id_seq",None),
                                     ("core_authabusebucket","d","public.core_authabusebucket_id_seq",None),
                                     ("core_basepatientprofile","d","public.core_basepatientprofile_id_seq",None),
                                     ("core_d1accountbirth","d","public.core_d1accountbirth_id_seq",None)])


def install(apps, schema_editor):
    if BOUND_REVISION_APPROVED is not True:
        raise RuntimeError("D1_REGISTRAR_RATE_ACL_UNAPPROVED")
    connection=schema_editor.connection
    _require(connection.features.can_rollback_ddl)
    _require(hashlib.sha256(REGISTRAR_SQL.encode()).hexdigest()=="0221bf2862829dce2d97f1ca940db9f1e5a216c1e0469044711286ac0fa8f82d"
             and hashlib.sha256(RATE_SQL.encode()).hexdigest()=="1e9c78bac6b07aed4a35a9bb5dd0db175e399e4d283d364147a5162e43bd015e")
    verify_acl_phase(connection,False)
    rate=[part.strip() for part in RATE_SQL.split(";") if part.strip()]
    registrar=[part.strip() for part in REGISTRAR_SQL.split(";") if part.strip()]
    _require(len(rate)==8 and len(registrar)==7)
    # Never publish this maintenance build; the wrapper owns exact atomicity.
    for statement in rate+registrar:
        schema_editor.execute(statement+";")
    verify_acl_phase(connection,True)


class Migration(migrations.Migration):
    atomic=True
    dependencies=[("core","0032_d1_registrar_receipt_update_guard")]
    operations=[migrations.RunPython(install)]
