"""Exact 0035 R2 isolated role connection binding; source-only, disabled.
No private signing key in app. Existing approved native/rights/rate configuration
remains unchanged. Distinct role DSNs require separate owner approval.
"""
from contextlib import contextmanager
from hashlib import sha256
import os,re
from pathlib import Path
from .d1_erasure_review_contract import ErasureContractRefused

BINDING_APPROVED=False
PUBLIC_KEY_SHA='4696536a64279266f6bd9eb4de80f68a94fb98f029ddb3a29d3c20bfe23ad60c'
STATUS_KEY_SHA='36f27dcc278aa4b5561a641e519557865bc8d52abbcb4b66b5dbce00f694bf28'
ISOLATED_CATALOG_SHA='7bc0bee796710476bc95f3e520eba691b84c294def8093db5a0175094ab5c23e' # bound only after actual 0037 verified
EVIDENCE_INDEX_SHA='4a4be307c0c6e9c71385066c7c97073463961f6d2192be0429cc4c695559b21c' # bound only after actual 0037 verified
ROLE_BINDINGS={
 'request':('d1_r2_request','iamina_d1_erase_request_b_v1',286798,'D1_R2_REQUEST_DATABASE_URL'),
 'finality':('d1_r2_finality','iamina_d1_erase_finality_b_v1',286802,'D1_R2_FINALITY_DATABASE_URL'),
 'status':('d1_r2_status','iamina_d1_erase_status_v1',286804,'D1_R2_STATUS_DATABASE_URL'),
 'evidence':('d1_r2_evidence','iamina_d1_erase_evidence_v1',286806,'D1_R2_EVIDENCE_DATABASE_URL'),
}
TABLES={'core_d1_erasure_r2_receipt':286736,'core_d1_erasure_r2_audit':286781,'core_d1_erasure_r2_evidence':286720}
SEQUENCES={'core_d1_erasure_r2_receipt_id_seq':286735,'core_d1_erasure_r2_audit_id_seq':286780}
TARGET_SHA='16c0f47d83b17bbbf2746fd334d7a5b52d3130e904f7e725f8ec290ca81fcd9b'

def _need(ok):
    if ok is not True:raise ErasureContractRefused('ERASURE_R2_ROLE_BINDING_REFUSED')

def configure(ca,active_kinds):
    """Only called inside already protected Review native configuration.
    Worker and operator-side private signing key never configured in web app.
    Exact explicit selected phase aliases; missing binding is fail closed.
    """
    _need(BINDING_APPROVED is True and type(active_kinds) is tuple
          and len(set(active_kinds))==len(active_kinds)
          and set(active_kinds)<={'request','status'})
    from .d1_registration_configuration import _alias
    aliases={}
    for k in active_kinds:
        alias,role,oid,var=ROLE_BINDINGS[k]
        aliases[alias]=_alias(var,role,ca)
    return aliases

def verify_build_pin():
    # No DSN/login/SQL access; checks exact digest from protected build receipt.
    _need(os.environ.get('VERCEL_ENV')=='preview'
          and os.environ.get('IAMINA_ENV')=='development'
          and os.environ.get('VERCEL_PROJECT_ID')=='prj_Pn9FnyconF3h2w9gOU74iV98kJoU')
    return _verified_keys()

def runtime_keys():
    _need(BINDING_APPROVED is True and type(PUBLIC_KEY_SHA) is str)
    return _verified_keys()

def _verified_keys():
    _need(type(STATUS_KEY_SHA) is str and re.fullmatch(r'[0-9a-f]{64}',STATUS_KEY_SHA) is not None)
    status_sha=STATUS_KEY_SHA
    # Public key pin + separate secret HMAC digest only. No private key input.
    try:
        p=bytes.fromhex(os.environ.get('D1_R2_EVIDENCE_PUBLIC_KEY',''))
        k=bytes.fromhex(os.environ.get('D1_R2_STATUS_DIGEST_KEY',''))
    except ValueError:raise ErasureContractRefused('ERASURE_R2_ROLE_BINDING_REFUSED') from None
    _need(len(p)==32 and len(k)==32 and sha256(p).hexdigest()==PUBLIC_KEY_SHA
          and sha256(k).hexdigest()==status_sha and p!=k)
    return p,k

def expected_acl(role):
    """Exact generated grant plan, no trust in role-wide config or environment."""
    from .d1_erasure_r2_grants import candidate_grants
    from .d1_erasure_r2_evidence_ledger import candidate_grants as evidence_grants
    col=set();seq=set()
    for sql in candidate_grants()+evidence_grants():
        m=re.fullmatch(r'GRANT (SELECT|INSERT|UPDATE) \(([a-z_,]+)\) ON TABLE public\.([a-z0-9_]+) TO ([a-z0-9_]+)',sql)
        if m and m[4]==role:
            col.update((m[3],c,m[1]) for c in m[2].split(','))
        q=re.fullmatch(r'GRANT USAGE ON SEQUENCE public\.([a-z0-9_]+) TO ([a-z0-9_]+)',sql)
        if q and q[2]==role:seq.add((q[1],'USAGE'))
    return col,seq

def _identity(cur,connection,role,oid):
    p=connection.connection.get_dsn_parameters()
    _need(p.get('dbname')=='neondb' and p.get('user')==role and p.get('port')=='5432'
          and p.get('sslmode')=='verify-full' and p.get('channel_binding')=='require'
          and connection.connection.info.ssl_in_use
          and sha256((p['host']+'\n'+'neondb').encode()).hexdigest()==TARGET_SHA)
    from django.conf import settings
    _need(p.get('sslrootcert')==str(settings.D1_REGISTRATION_CA_PATH))
    cur.execute("""SELECT current_user,session_user,(SELECT oid FROM pg_roles WHERE rolname=current_user),
             current_database(),NOT pg_is_in_recovery(),current_setting('session_replication_role')""")
    _need(cur.fetchone()==(role,role,oid,'neondb',True,'origin'))
    cur.execute("""SELECT rolcanlogin,rolsuper,rolinherit,rolcreaterole,rolcreatedb,
       rolreplication,rolbypassrls,rolconnlimit,rolconfig IS NULL FROM pg_roles WHERE oid=%s""",[oid])
    _need(cur.fetchone()==(True,False,False,False,False,False,False,-1,True))
    cur.execute("""SELECT roleid,member,grantor,admin_option,inherit_option,set_option FROM pg_auth_members
          WHERE roleid=%s OR member=%s""",[oid,oid])
    _need(cur.fetchall()==[(oid,16390,10,True,False,False)])
    cur.execute("""SELECT relname,oid,relowner,relrowsecurity,relforcerowsecurity FROM pg_class
           WHERE relnamespace='public'::regnamespace AND relname=ANY(%s) ORDER BY relname""",[list(TABLES)])
    _need(cur.fetchall()==[(n,TABLES[n],16390,True,False) for n in sorted(TABLES)])
    cur.execute("""SELECT relname,oid,relowner,relkind FROM pg_class
           WHERE relnamespace='public'::regnamespace AND relname=ANY(%s) ORDER BY relname""",[list(SEQUENCES)])
    _need(cur.fetchall()==[(n,SEQUENCES[n],16390,'S') for n in sorted(SEQUENCES)])
    _need(type(ISOLATED_CATALOG_SHA) is str)
    cur.execute("""SELECT encode(sha256(convert_to(jsonb_agg(to_jsonb(x) ORDER BY x.name)::text,'UTF8')),'hex')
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
         FROM pg_class c WHERE c.relnamespace='public'::regnamespace AND c.oid=ANY(%s::oid[])) x""",
        [list(TABLES.values())+list(SEQUENCES.values())])
    _need(cur.fetchone()==(ISOLATED_CATALOG_SHA,))
    _need(type(EVIDENCE_INDEX_SHA) is str and re.fullmatch(r'[0-9a-f]{64}',EVIDENCE_INDEX_SHA) is not None)
    cur.execute("""SELECT encode(sha256(convert_to(COALESCE(jsonb_agg(jsonb_build_array(c.relname,c.oid,i.indrelid,am.amname,i.indisunique,i.indisprimary,i.indisvalid,i.indisready,i.indislive,i.indisexclusion,i.indimmediate,pg_get_indexdef(i.indexrelid),pg_get_expr(i.indpred,i.indrelid),pg_get_expr(i.indexprs,i.indrelid)) ORDER BY c.relname),'[]'::jsonb)::text,'UTF8')),'hex')
FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid JOIN pg_am am ON am.oid=c.relam
WHERE i.indrelid=286720::oid""")
    _need(cur.fetchone()==(EVIDENCE_INDEX_SHA,))
    expected_cols,expected_seq=expected_acl(role)
    cur.execute("""SELECT n.nspname,c.relname,v.privilege FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (VALUES('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE'),('REFERENCES'),('TRIGGER')) v(privilege)
        WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
        AND CASE WHEN c.relkind IN ('r','p','v','m','f') THEN has_table_privilege(%s::oid,c.oid,v.privilege) ELSE FALSE END""",[oid])
    _need(cur.fetchall()==[])
    cur.execute("""SELECT n.nspname,c.relname,a.attname,v.privilege FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace CROSS JOIN (VALUES('SELECT'),('INSERT'),('UPDATE'),('REFERENCES')) v(privilege)
        WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND a.attnum>0 AND NOT a.attisdropped
        AND CASE WHEN c.relkind IN ('r','p','v','m','f') THEN has_column_privilege(%s::oid,c.oid,a.attnum,v.privilege) ELSE FALSE END""",[oid])
    actual=cur.fetchall()
    _need(len(actual)==len(expected_cols) and set(actual)=={('public',*x) for x in expected_cols})
    cur.execute("""SELECT n.nspname,c.relname,v.privilege FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (VALUES('USAGE'),('SELECT'),('UPDATE')) v(privilege)
        WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
        AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(%s::oid,c.oid,v.privilege) ELSE FALSE END""",[oid])
    actual=cur.fetchall()
    _need(len(actual)==len(expected_seq) and set(actual)=={('public',*x) for x in expected_seq})
    if role=="iamina_d1_erase_status_v1":
        marker_sha=os.environ.get("IAMINA_D1_REVIEW_STATUS_MARKER_PROSRC_SHA")
        _need(type(marker_sha) is str and re.fullmatch(r"[0-9a-f]{64}",marker_sha) is not None)
        cur.execute("""SELECT n.nspname,p.proname,p.proowner,p.pronargs,p.proretset,p.provolatile,p.proconfig,p.prosrc,
            ARRAY(SELECT x.grantee::text||':'||x.grantor::text||':'||x.privilege_type||':'||x.is_grantable::text
            FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) x
            ORDER BY x.grantee,x.grantor,x.privilege_type),p.prorettype='pg_catalog.jsonb'::regtype,l.lanname::text
            FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
            JOIN pg_catalog.pg_language l ON l.oid=p.prolang
            WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND p.prosecdef
            AND pg_catalog.has_function_privilege(%s::oid,p.oid,'EXECUTE')""",[oid])
        funcs=cur.fetchall();_need(len(funcs)==1);f=funcs[0]
        _need(f[:7]==("public","d1_r2_read_completed_status_marker_v1",16390,0,False,"v",["search_path=pg_catalog","TimeZone=UTC"])
              and sha256(f[7].encode("utf8")).hexdigest()==marker_sha
              and set(f[8])=={"16390:16390:EXECUTE:false",f"{oid}:16390:EXECUTE:false"}
              and f[9:]==(True,"plpgsql"))
    else:
        cur.execute("""SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
            WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND p.prosecdef
            AND has_function_privilege(%s::oid,p.oid,'EXECUTE')""",[oid])
        _need(cur.fetchone()==(0,))

@contextmanager
def opened(kind,write=False):
    _need(BINDING_APPROVED is True and kind in ROLE_BINDINGS and type(write) is bool
          and (kind!='status' or not write))
    from django.db import connections,transaction
    alias,role,oid,_=ROLE_BINDINGS[kind]
    _need(alias in connections and alias!='default')
    conn=connections[alias]
    _need(not conn.in_atomic_block and conn.get_autocommit())
    try:
        with transaction.atomic(using=alias,durable=True):
            with conn.cursor() as cur:
                cur.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED '+('READ WRITE' if write else 'READ ONLY'))
                _identity(cur,conn,role,oid)
                yield cur,role
    finally:
        conn.close()
