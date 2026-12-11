-- Run only on the verified source with an empty receipt ledger.
-- No patient data mutation; synthetic unmatched metadata rolled back.
BEGIN;
DO $$
DECLARE s text:='11111111111111111111111111111111'; o text:='logout:22222222222222222222222222222222'; f integer:=2147483647;
BEGIN
 IF EXISTS(SELECT 1 FROM e16_source.receipt) THEN RAISE EXCEPTION 'unexpected receipt'; END IF;
 IF EXISTS(SELECT 1 FROM public.auth_user WHERE id=f) THEN RAISE EXCEPTION 'fixture uid collision'; END IF;
 IF e16_source.record(f,s,1,0,'birth',o) IS DISTINCT FROM false THEN RAISE EXCEPTION 'missing receipt accepted'; END IF;
 IF e16_source.record(NULL,s,1,0,'birth',o) IS DISTINCT FROM false OR e16_source.record(f,NULL,1,0,'birth',o) IS DISTINCT FROM false OR e16_source.record(f,s,NULL,0,'birth',o) IS DISTINCT FROM false OR e16_source.record(f,s,1,NULL,'birth',o) IS DISTINCT FROM false OR e16_source.record(f,s,1,0,NULL,o) IS DISTINCT FROM false OR e16_source.record(f,s,1,0,'birth',NULL) IS DISTINCT FROM false THEN RAISE EXCEPTION 'null accepted'; END IF;
 IF e16_source.record(f,s,1,2147483647,'birth',o) IS DISTINCT FROM false OR e16_source.record(f,s,1,0,o,o) IS DISTINCT FROM false OR e16_source.record(f,'bad',1,0,'birth',o) IS DISTINCT FROM false OR e16_source.record(f,s,1,0,'birth','bad') IS DISTINCT FROM false THEN RAISE EXCEPTION 'invalid accepted'; END IF;
 BEGIN
 INSERT INTO e16_source.receipt(uid,profile_id,subject,epoch,version,op,write_xid) VALUES(f,9223372036854775807,s,1,0,'birth','synthetic');
 IF e16_source.record(f,s,1,0,'birth',o) IS DISTINCT FROM false THEN RAISE EXCEPTION 'unmatched source accepted'; END IF;
 IF EXISTS(SELECT 1 FROM e16_source.committed WHERE subject=s) THEN RAISE EXCEPTION 'unmatched projection accepted'; END IF;
 IF NOT EXISTS(SELECT 1 FROM e16_source.receipt WHERE subject=s AND version=0 AND op='birth' AND write_xid='synthetic') THEN RAISE EXCEPTION 'unexpected mutation'; END IF;
 RAISE SQLSTATE 'Z0001' USING MESSAGE='rollback synthetic metadata';
 EXCEPTION WHEN SQLSTATE 'Z0001' THEN NULL;
 END;
 IF EXISTS(SELECT 1 FROM e16_source.receipt) THEN RAISE EXCEPTION 'fixture remains'; END IF;
END $$;
SELECT (SELECT count(*) FROM e16_source.receipt) AS receipts,(SELECT count(*) FROM e16_source.committed) AS projection;
SELECT r.rolname,r.rolcanlogin,r.rolsuper,r.rolcreatedb,r.rolcreaterole,r.rolreplication,r.rolbypassrls,has_function_privilege(r.rolname,'e16_source.record(integer,text,bigint,bigint,text,text)','EXECUTE') AS record_exec,has_table_privilege(r.rolname,'e16_source.receipt','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') AS receipt_access,has_table_privilege(r.rolname,'e16_source.committed','SELECT') AS projection_read,has_schema_privilege(r.rolname,'e16_source','CREATE') AS schema_create FROM pg_roles r WHERE r.rolname IN ('e16_source_recorder','e16_commit_reader') ORDER BY r.rolname;
SELECT p.prosecdef,p.proconfig,(SELECT count(*) FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE') AS public_exec FROM pg_proc p WHERE p.oid='e16_source.record(integer,text,bigint,bigint,text,text)'::regprocedure;
COMMIT;
