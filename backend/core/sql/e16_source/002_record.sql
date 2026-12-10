-- IAMINA E1.6 source receipt CAS; additive preparation only.
-- No login, receipt creation, triggers or runtime activation.
-- Requires an atomic producer and deferred invariant checks before live binding.
BEGIN;
CREATE ROLE e16_source_recorder NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA e16_source TO e16_source_recorder;
CREATE FUNCTION e16_source.record(i integer,s text,e bigint,v bigint,p text,o text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF i IS NULL OR i<=0 OR s IS NULL OR s !~ '^[0-9a-f]{32}$' OR e IS NULL OR e<=0 OR v IS NULL OR v<0 OR v>=2147483647 OR p IS NULL OR (p<>'birth' AND p !~ '^(logout|password|reset):[0-9a-f]{32}$') OR o IS NULL OR o !~ '^(logout|password|reset):[0-9a-f]{32}$' OR o=p THEN RETURN false; END IF;
 UPDATE e16_source.receipt r SET version=v+1,op=o,write_xid=pg_current_xact_id()::text
 WHERE r.uid=i AND r.subject=s AND r.epoch=e AND r.version=v AND r.op=p
 AND EXISTS(SELECT 1 FROM public.core_basepatientprofile f JOIN public.auth_user u ON u.id=f.patient_id
 WHERE f.id=r.profile_id AND f.patient_id=r.uid AND f.auth_token_version=v+1 AND u.is_active AND coalesce(f.firebase_uid,'')='');
 RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION e16_source.record(integer,text,bigint,bigint,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION e16_source.record(integer,text,bigint,bigint,text,text) TO e16_source_recorder;
COMMIT;
