"""0037 device-intent reissue, exact isolated schema-only candidate."""
from django.db import migrations
import hashlib,json,re
from pathlib import Path
from importlib import import_module
APPLY_APPROVED=True
LAST_STAGE='entry'
BASELINE=None
OLD_DIGEST='b2ecd14fe530098918b35aa82a2f5401556170f475a0fcc2ccb3966f7a19d8ce'
OLD_SCOPE='eb853fcd0a16034626b489f853781afdca2854fefe232d1fed091085a01071d1'
PRE_CATALOG='2c6d87e3fd3f0a7b92604075056f1e4ac80188f01a32f4d85ce070c2ef6d0854'
PRE_INDEX='2dd34142072ef23ee14b83ccb968f4a72c722423bd5fce4d76c967392394b2ef'
INDEX_SQL="SELECT encode(sha256(convert_to(COALESCE(jsonb_agg(jsonb_build_array(c.relname,c.oid,i.indrelid,am.amname,i.indisunique,i.indisprimary,i.indisvalid,i.indisready,i.indislive,i.indisexclusion,i.indimmediate,pg_get_indexdef(i.indexrelid),pg_get_expr(i.indpred,i.indrelid),pg_get_expr(i.indexprs,i.indrelid)) ORDER BY c.relname),'[]'::jsonb)::text,'UTF8')),'hex') FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid JOIN pg_am am ON am.oid=c.relam WHERE i.indrelid=286720::oid"
TARGET_SHA='16c0f47d83b17bbbf2746fd334d7a5b52d3130e904f7e725f8ec290ca81fcd9b'
PARENT_SHA='ddaeaec53a64288c6df5afae37effa93c805b1510bbfc34b09e7354e4f1fa75d'
PLAN_SHA='5b64b233ebf9942580966e2bf7c8222fdabfd8c8ba26b9e64ff5242dc384d38f'
ROLES=(('iamina_d1_registrar_v1',212992),('iamina_d1_rate_v1',237568),
 ('iamina_d1_native_v1',262265),('iamina_d1_rights_v1',262267),
 ('iamina_d1_erase_request_b_v1',286798),('iamina_d1_erase_worker_b_v1',286800),
 ('iamina_d1_erase_finality_b_v1',286802),('iamina_d1_erase_status_v1',286804),
 ('iamina_d1_erase_evidence_v1',286806))
OLD_UNIQUE='core_d1_erasure_r2_evidence_operation_kind_key'
NEW_NAMES=('d1_r2_device_intent_ttl_hash','d1_r2_device_intent_no_overlap',
           'd1_r2_evidence_other_kind_uniq','d1_r2_device_challenge_uniq')
PLAN=["ALTER TABLE public.core_d1_erasure_r2_evidence\n ADD CONSTRAINT d1_r2_device_intent_ttl_hash\n CHECK (kind <> 'LOCAL_DEVICE_INTENT' OR COALESCE(\n   expires_at <= observed_at + interval '15 minutes'\n   AND jsonb_typeof(payload->'source_digest') = 'string'\n   AND (payload->>'source_digest') ~ '^[0-9a-f]{64}$', FALSE))","CREATE UNIQUE INDEX d1_r2_evidence_other_kind_uniq\n ON public.core_d1_erasure_r2_evidence (operation, kind)\n WHERE kind <> 'LOCAL_DEVICE_INTENT'","CREATE UNIQUE INDEX d1_r2_device_challenge_uniq\n ON public.core_d1_erasure_r2_evidence (operation, (payload->>'source_digest'))\n WHERE kind = 'LOCAL_DEVICE_INTENT'","ALTER TABLE public.core_d1_erasure_r2_evidence\n ADD CONSTRAINT d1_r2_device_intent_no_overlap\n EXCLUDE USING gist (tstzrange(observed_at, expires_at, '[)') WITH &&)\n WHERE (kind = 'LOCAL_DEVICE_INTENT')","ALTER TABLE public.core_d1_erasure_r2_evidence\n DROP CONSTRAINT core_d1_erasure_r2_evidence_operation_kind_key"]
ROWS_SQL="SELECT (SELECT count(*) FROM public.core_d1_erasure_r2_receipt) receipts,\n (SELECT count(*) FROM public.core_d1_erasure_r2_receipt WHERE stage='PENDING_LOCAL' AND revision=1 AND local_disposition_ref IS NULL AND terminal_dispatch_ref IS NULL) pending_local,\n (SELECT count(*) FROM public.core_d1_erasure_r2_audit) audits,\n (SELECT count(*) FROM public.core_d1_erasure_r2_evidence) evidence,\n (SELECT encode(sha256(convert_to(COALESCE(jsonb_agg(to_jsonb(e) ORDER BY id),'[]'::jsonb)::text,'UTF8')),'hex') FROM public.core_d1_erasure_r2_receipt e) receipt_hash,\n (SELECT encode(sha256(convert_to(COALESCE(jsonb_agg(to_jsonb(e) ORDER BY id),'[]'::jsonb)::text,'UTF8')),'hex') FROM public.core_d1_erasure_r2_audit e) audit_hash,\n (SELECT encode(sha256(convert_to(COALESCE(jsonb_agg(to_jsonb(e) ORDER BY reference),'[]'::jsonb)::text,'UTF8')),'hex') FROM public.core_d1_erasure_r2_evidence e) evidence_hash"
ROW_PIN=(1,1,2,6,'47204d9bcf47ddb5501d3d6351fa4ab504f96c0bb8a6f4d24d135ea223312292',
 '25b22cb68afc45350283f393899ef0727226c81a19e235a6b7d94998ee6b5ef8',
 '0e9cc5553010eb64ada2feec5d574b1a71d5cd428799b5fe69bde79b28f68dd2')
def _phase(s):
    global LAST_STAGE
    LAST_STAGE=s
def _need(ok):
    if ok is not True:raise RuntimeError('D1_0037_GUARD_REFUSED')
def _sha(x):return hashlib.sha256(x.encode('utf-8')).hexdigest()
def _parent():
    p=Path(__file__).resolve().parent/'0036_d1_erasure_r2_isolated_acl.py'
    _need(p.is_file() and not p.is_symlink() and p.resolve()==p)
    b=p.read_bytes();_need(len(b)==39654 and hashlib.sha256(b).hexdigest()==PARENT_SHA)
    m=import_module('core.migrations.0036_d1_erasure_r2_isolated_acl')
    _need(Path(m.__file__).resolve()==p)
    return m
def _one(cur,sql,args=()):
    cur.execute(sql,args);r=cur.fetchone();_need(r is not None and cur.fetchone() is None);return r
def _digest(cur,sql):return _one(cur,sql)[0]
def _new_role_acl(cur,parent,cols,seq):
    for role,oid in sorted(parent.ROLES.items()):
        cur.execute("""SELECT r.oid,r.rolcanlogin,r.rolsuper,r.rolinherit,r.rolcreaterole,r.rolcreatedb,
          r.rolreplication,r.rolbypassrls,r.rolconnlimit,r.rolconfig IS NULL,a.rolpassword IS NULL
          FROM pg_roles r JOIN pg_authid a ON a.oid=r.oid WHERE r.rolname=%s""",[role])
        _need(cur.fetchone()==(oid,False,False,False,False,False,False,False,-1,True,False))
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

def _common(cur,parent,core,ledger,later):
    _need(_one(cur,"""SELECT (SELECT count(*) FROM public.django_migrations),
    (SELECT count(*) FROM public.django_migrations WHERE app='core'),
    (SELECT count(*) FROM public.django_migrations WHERE app='core' AND name>='0035'),
    (SELECT count(*) FROM public.django_migrations WHERE app='core' AND name IN
    ('0035_d1_erasure_r2_dormant_schema','0036_d1_erasure_r2_isolated_acl')),
    (SELECT count(*) FROM public.django_migrations WHERE app='core' AND name='0037_d1_erasure_r2_local_intent_renewal')""")==
    (ledger,core,later,2,later-2))
    _need(_digest(cur,parent.SNAPSHOT_SQL)==OLD_DIGEST)
    old=import_module('core.migrations.0034_d1_account_rights_product_review')
    _need(old._sha(old.runtime_scope_rows(cur))==OLD_SCOPE)
    cur.execute('SELECT pg_stat_clear_snapshot()')
    for name,oid in ROLES:
        _need(_one(cur,"""SELECT r.oid,r.rolcanlogin,r.rolsuper,r.rolinherit,r.rolcreaterole,r.rolcreatedb,
          r.rolreplication,r.rolbypassrls,r.rolconnlimit,r.rolvaliduntil IS NULL,r.rolconfig IS NULL,a.rolpassword IS NOT NULL
          FROM pg_roles r JOIN pg_authid a ON a.oid=r.oid WHERE r.rolname=%s""",[name])==
          (oid,False,False,False,False,False,False,False,-1,True,True,True))
        _need(_one(cur,'SELECT count(*) FROM pg_stat_activity WHERE usesysid=%s',[oid])==(0,))
    cols,seq,policies,functions=parent._expected()
    _new_role_acl(cur,parent,cols,seq)
    parent._objects(cur,policies,functions,True)
    _need(_one(cur,ROWS_SQL)==ROW_PIN)
def _stable_catalog(cur,parent):
    old='FROM pg_constraint WHERE conrelid=c.oid) constraints'
    names=','.join("'"+n+"'" for n in (OLD_UNIQUE,*NEW_NAMES))
    new='FROM pg_constraint WHERE conrelid=c.oid AND NOT (c.oid=286720 AND conname IN ('+names+'))) constraints'
    _need(parent.CATALOG_SQL.count(old)==1)
    return _digest(cur,parent.CATALOG_SQL.replace(old,new))
def _constraints(cur):
    cur.execute("""SELECT c.oid,c.conrelid,c.conname,c.contype,c.convalidated,c.conindid,c.condeferrable,c.condeferred,
      pg_get_constraintdef(c.oid) FROM pg_constraint c
      WHERE c.conrelid IN (286736,286781,286720) ORDER BY c.conrelid,c.conname""")
    return tuple(cur.fetchall())
def _indexes(cur):
    cur.execute("""SELECT i.indexrelid,i.indrelid,c.relname,c.relowner,a.amname,i.indisunique,i.indisprimary,
      i.indisexclusion,i.indisvalid,i.indisready,i.indislive,i.indimmediate,i.indnkeyatts,i.indnatts,
      pg_get_indexdef(i.indexrelid),pg_get_expr(i.indpred,i.indrelid),pg_get_expr(i.indexprs,i.indrelid)
      FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid JOIN pg_am a ON a.oid=c.relam
      WHERE i.indrelid IN (286736,286781,286720) ORDER BY i.indrelid,c.relname""")
    return tuple(cur.fetchall())
def _stable(rows):
    return tuple(r for r in rows if not (r[1]==286720 and r[2] in (OLD_UNIQUE,*NEW_NAMES)))
def _norm(x):
    _need(type(x) is str)
    parts=re.split(r"('(?:''|[^'])*')",x)
    _need(all("'" not in p for p in parts[::2]))
    return ''.join(p if i%2 else re.sub(r'[\s()]','',p.lower().replace('::text','')) for i,p in enumerate(parts))
def _new_constraints(cur):
    rows=[r for r in _constraints(cur) if r[1]==286720 and r[2] in (OLD_UNIQUE,*NEW_NAMES)]
    _need(len(rows)==2 and {r[2] for r in rows}==set(NEW_NAMES[:2]))
    c={r[2]:r for r in rows};ttl=c[NEW_NAMES[0]];exc=c[NEW_NAMES[1]]
    _need(ttl[3:8]==('c',True,0,False,False) and exc[3]=='x' and exc[4] is True and exc[5]>0 and exc[6:8]==(False,False))
    _need(_norm(ttl[8])==_norm("CHECK (kind <> 'LOCAL_DEVICE_INTENT' OR COALESCE(expires_at <= observed_at + '00:15:00'::interval AND jsonb_typeof(payload->'source_digest')='string' AND (payload->>'source_digest') ~ '^[0-9a-f]{64}$',false))"))
    _need(_norm(exc[8])==_norm("EXCLUDE USING gist (tstzrange(observed_at,expires_at,'[)') WITH &&) WHERE (kind='LOCAL_DEVICE_INTENT')"))
    rows=[r for r in _indexes(cur) if r[1]==286720 and r[2] in (OLD_UNIQUE,*NEW_NAMES)]
    _need(len(rows)==3 and {r[2] for r in rows}==set(NEW_NAMES[1:]))
    x={r[2]:r for r in rows}
    for name in NEW_NAMES[2:]:
        _need(x[name][3:14]==(16390,'btree',True,False,False,True,True,True,True,2,2))
    z=x[NEW_NAMES[1]]
    _need(z[0]==exc[5] and z[3:14]==(16390,'gist',False,False,True,True,True,True,True,1,1))
    expected={
      NEW_NAMES[1]:"CREATE INDEX "+NEW_NAMES[1]+" ON public.core_d1_erasure_r2_evidence USING gist (tstzrange(observed_at, expires_at, '[)')) WHERE (kind = 'LOCAL_DEVICE_INTENT')",
      NEW_NAMES[2]:"CREATE UNIQUE INDEX "+NEW_NAMES[2]+" ON public.core_d1_erasure_r2_evidence USING btree (operation, kind) WHERE (kind <> 'LOCAL_DEVICE_INTENT')",
      NEW_NAMES[3]:"CREATE UNIQUE INDEX "+NEW_NAMES[3]+" ON public.core_d1_erasure_r2_evidence USING btree (operation, ((payload ->> 'source_digest'))) WHERE (kind = 'LOCAL_DEVICE_INTENT')"}
    for name,r in x.items():
        _need(_norm(r[14])==_norm(expected[name]))
        _need(_norm(r[15])==_norm("kind <> 'LOCAL_DEVICE_INTENT'" if name==NEW_NAMES[2] else "kind = 'LOCAL_DEVICE_INTENT'"))
        if name==NEW_NAMES[2]:_need(r[16] is None)
        elif name==NEW_NAMES[1]:_need(_norm(r[16])==_norm("tstzrange(observed_at,expires_at,'[)')"))
        else:_need(_norm(r[16])==_norm("payload->>'source_digest'"))
def verify_pre(cur):
    global BASELINE
    _phase('pre_catalog')
    parent=_parent()
    _need(_digest(cur,parent.CATALOG_SQL)==PRE_CATALOG and _digest(cur,INDEX_SQL)==PRE_INDEX)
    _common(cur,parent,36,84,2)
    c,i=_constraints(cur),_indexes(cur)
    old=[r for r in c if r[1]==286720 and r[2]==OLD_UNIQUE]
    _need(len(old)==1 and old[0][3]=='u' and old[0][4] is True and old[0][8]=='UNIQUE (operation, kind)')
    _need(len([r for r in i if r[1]==286720 and r[2]==OLD_UNIQUE and r[0]==old[0][5]])==1)
    _need(not any(r[2] in NEW_NAMES for r in c+i))
    _need(_one(cur,"SELECT count(*) FROM pg_constraint WHERE contype='f' AND conindid=%s",[old[0][5]])==(0,))
    _need(_one(cur,"SELECT count(*) FROM public.core_d1_erasure_r2_evidence WHERE kind='LOCAL_DEVICE_INTENT' AND NOT COALESCE(expires_at<=observed_at+interval '15 minutes' AND jsonb_typeof(payload->'source_digest')='string' AND (payload->>'source_digest') ~ '^[0-9a-f]{64}$',FALSE)")==(0,))
    snapshot=(_stable_catalog(cur,parent),_stable(c),_stable(i))
    _need(BASELINE is None or BASELINE==snapshot)
    BASELINE=snapshot
    return PRE_CATALOG,PRE_INDEX
def verify_post(cur,core,ledger,later):
    _phase('post_catalog')
    parent=_parent();_need(type(BASELINE) is tuple)
    _common(cur,parent,core,ledger,later)
    _need((_stable_catalog(cur,parent),_stable(_constraints(cur)),_stable(_indexes(cur)))==BASELINE)
    _new_constraints(cur)
    digest=_digest(cur,parent.CATALOG_SQL)
    _need(type(digest) is str and re.fullmatch('[0-9a-f]{64}',digest) is not None and digest!=PRE_CATALOG)
    index_digest=_digest(cur,INDEX_SQL)
    _need(type(index_digest) is str and re.fullmatch('[0-9a-f]{64}',index_digest) is not None and index_digest!=PRE_INDEX)
    return digest,index_digest
def install(apps,schema_editor):
    _phase('admission')
    _need(APPLY_APPROVED is True and len(PLAN)==5 and _sha(json.dumps(PLAN,separators=(',',':'),ensure_ascii=True))==PLAN_SHA)
    parent=_parent();conn=schema_editor.connection
    _need(conn.vendor=='postgresql' and conn.in_atomic_block and not conn.get_autocommit() and conn.features.can_rollback_ddl)
    p=conn.connection.get_dsn_parameters()
    _need(p.get('dbname')=='neondb' and p.get('sslmode')=='verify-full' and p.get('channel_binding')=='require' and _sha(p['host']+'\n'+p['dbname'])==TARGET_SHA)
    with conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='5s'");cur.execute("SET LOCAL statement_timeout='45s'")
        cur.execute("SET LOCAL TIME ZONE 'UTC'")
        _need(_one(cur,"SELECT current_user,session_user,NOT pg_is_in_recovery(),current_setting('session_replication_role')")==('neondb_owner','neondb_owner',True,'origin'))
        cur.execute("""LOCK TABLE public.auth_user,public.core_accountrightsoperation,public.core_aiconsentreceipt,
         public.core_aimediaconsentgrant,public.core_auditlog,public.core_authabusebucket,public.core_basepatientprofile,
         public.core_d1accountbirth,public.core_d1productinitialconsumption,public.core_d1provisionoperation,
         public.core_d1sessionchallenge,public.core_d1vaultinventory,public.core_d1webauthnceremony,
         public.core_d1webauthncredential IN SHARE MODE""")
        cur.execute("LOCK TABLE public.core_d1_erasure_r2_receipt,public.core_d1_erasure_r2_audit IN SHARE ROW EXCLUSIVE MODE")
        cur.execute("LOCK TABLE public.core_d1_erasure_r2_evidence IN ACCESS EXCLUSIVE MODE")
        verify_pre(cur)
    for i,sql in enumerate(PLAN):
        _phase('ddl_'+str(i+1));schema_editor.execute(sql)
    with conn.cursor() as cur:verify_post(cur,36,84,2)
    _phase('complete')
def reverse_refused(apps,schema_editor):
    raise RuntimeError('D1_0037_REVERSE_SEPARATE_AUTHORITY_REQUIRED')
class Migration(migrations.Migration):
    atomic=True
    dependencies=[('core','0036_d1_erasure_r2_isolated_acl')]
    operations=[migrations.RunPython(install,reverse_refused)]
