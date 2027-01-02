"""Runtime verification of acquired 0033 registrar/rate role ACL.
Existing maintenance comparator adapted only for LOGIN-enabled role.
No DDL, credentials or new scope. Historical migration is never modified.
"""
import hashlib
from importlib import import_module
from pathlib import Path

OWNER=16390
REGISTRAR="iamina_d1_registrar_v1"
RATE="iamina_d1_rate_v1"
REGISTRAR_OID=212992
RATE_OID=237568
POLICIES={"d1_register_rate_read_v1","d1_register_rate_insert_v1","d1_register_rate_update_v1"}

def _require(ok):
    if not ok:
        raise RuntimeError("D1_REGISTRATION_ROLE_REFUSED")

def _expected(role,installed):
    module=import_module("core.migrations.0033_d1_registrar_rate_acl")
    _require(module.BOUND_REVISION_APPROVED is True
             and hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()=="a8760d14e3c5642dc285919a712f06af6d74fdd3e360ee6f11b992c5ae29daa5")
    return module._expected(role,installed)

def verify_runtime_registration_role(cursor, role):
    installed = True
    _require(role in (REGISTRAR, RATE))
    cursor.execute("""SELECT oid,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,
                              rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil,rolconfig IS NULL
                         FROM pg_catalog.pg_roles WHERE rolname=%s""", [role])
    rows = cursor.fetchall()
    _require(len(rows) == 1)
    oid = rows[0][0]
    _require(type(oid) is int and oid > 0 and
             (oid == REGISTRAR_OID if role == REGISTRAR else oid == RATE_OID)
             and rows[0][1:] == (False,False,False,False,True,False,False,-1,None,True))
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
