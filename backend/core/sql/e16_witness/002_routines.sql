-- IAMINA E1.6 / hosted witness, PostgreSQL 16. Metadata only.
-- Apply as witness_owner on the dedicated empty iamina_witness database.
-- No runtime LOGIN, no opening of HOLD, no admission or source proof.
-- Confirmation capability is NOT a source attestation; independent confirmer required.
-- Global control locking serializes witness mutations, not source/HTTP admission.
BEGIN;
CREATE FUNCTION e16_w.observe(s text) RETURNS TABLE(epoch bigint,version bigint,op text,previous text,pending boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF s IS NULL OR s !~ '^[0-9a-f]{32}$' THEN RETURN; END IF;
 PERFORM 1 FROM e16_w.control c WHERE c.singleton AND NOT c.held FOR SHARE;
 IF NOT FOUND THEN RETURN; END IF;
 RETURN QUERY SELECT f.epoch,f.version,f.op,f.previous,f.pending
 FROM e16_w.fence f JOIN e16_w.control c ON c.singleton AND NOT c.held AND c.epoch=f.epoch
 WHERE f.subject=s;
END $$;
CREATE FUNCTION e16_w.reserve(s text,e bigint,v bigint,p text,o text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE f e16_w.fence%ROWTYPE;
BEGIN
 IF s IS NULL OR s !~ '^[0-9a-f]{32}$' OR e IS NULL OR e<=0 OR v IS NULL OR v<0 OR v=9223372036854775807 OR p IS NULL OR o IS NULL OR o !~ '^(logout|password|reset):[0-9a-f]{32}$' OR o=p THEN RETURN false; END IF;
 PERFORM 1 FROM e16_w.control c WHERE c.singleton AND NOT c.held AND c.epoch=e FOR UPDATE;
 IF NOT FOUND THEN RETURN false; END IF;
 SELECT * INTO f FROM e16_w.fence WHERE subject=s FOR UPDATE;
 IF NOT FOUND OR f.pending OR f.epoch<>e OR f.version<>v OR f.op<>p OR EXISTS(SELECT 1 FROM e16_w.ops WHERE subject=s AND op=o) THEN RETURN false; END IF;
 INSERT INTO e16_w.ops(subject,op) VALUES(s,o);
 UPDATE e16_w.fence SET version=v+1,previous=p,op=o,pending=true WHERE subject=s;
 RETURN FOUND;
END $$;
CREATE FUNCTION e16_w.confirm(s text,e bigint,v bigint,o text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF s IS NULL OR s !~ '^[0-9a-f]{32}$' OR e IS NULL OR e<=0 OR v IS NULL OR v<0 OR o IS NULL OR o !~ '^(logout|password|reset):[0-9a-f]{32}$' THEN RETURN false; END IF;
 PERFORM 1 FROM e16_w.control c WHERE c.singleton AND NOT c.held AND c.epoch=e FOR UPDATE;
 IF NOT FOUND THEN RETURN false; END IF;
 UPDATE e16_w.fence SET pending=false WHERE subject=s AND epoch=e AND version=v AND op=o AND pending
 AND EXISTS(SELECT 1 FROM e16_w.ops WHERE subject=s AND op=o);
 RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION e16_w.observe(text),e16_w.reserve(text,bigint,bigint,text,text),e16_w.confirm(text,bigint,bigint,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION e16_w.observe(text) TO e16_observer,e16_reserver,e16_confirmer;
GRANT EXECUTE ON FUNCTION e16_w.reserve(text,bigint,bigint,text,text) TO e16_reserver;
GRANT EXECUTE ON FUNCTION e16_w.confirm(text,bigint,bigint,text) TO e16_confirmer;
COMMIT;
