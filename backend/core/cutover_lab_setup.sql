-- Synthetic cutover only. Owner and runtime roles must already exist.
-- Never apply to an existing inventory. No reset or DROP.
BEGIN;
DO $$ BEGIN
 IF current_database() <> 'iamina_cutover_lab' OR current_user <> 'cutover_lab_owner' OR current_setting('server_version_num')::int NOT BETWEEN 160000 AND 169999 THEN RAISE EXCEPTION 'wrong target'; END IF;
 IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f','S')) THEN RAISE EXCEPTION 'not empty'; END IF;
 IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='cutover_lab_runtime' AND (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR pg_has_role(oid,'neon_superuser','MEMBER'))) THEN RAISE EXCEPTION 'privileged runtime'; END IF;
END $$;
REVOKE CONNECT,TEMPORARY ON DATABASE iamina_cutover_lab FROM PUBLIC;
GRANT CONNECT ON DATABASE iamina_cutover_lab TO cutover_lab_runtime;
REVOKE CREATE ON SCHEMA public FROM PUBLIC,cutover_lab_runtime;
GRANT USAGE ON SCHEMA public TO cutover_lab_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE cutover_lab_owner IN SCHEMA public REVOKE ALL ON TABLES FROM cutover_lab_runtime;
CREATE TABLE public.d1_physical_lab_session_candidate (
 owner bigint PRIMARY KEY CHECK(owner=900001),
 context text NOT NULL, pending text, session text,
 sign_count bigint NOT NULL DEFAULT 0 CHECK(sign_count BETWEEN 0 AND 4294967295)
);
CREATE TABLE public.d1_prf_authority_candidate (
 owner bigint PRIMARY KEY CHECK(owner=900001),
 state text NOT NULL CHECK(state IN ('fresh','unknown','reserved','redeemed')),
 binding text NOT NULL, ticket text, signature bytea,
 CHECK ((state IN ('reserved','redeemed') AND ticket IS NOT NULL AND signature IS NOT NULL AND octet_length(signature)=64)
 OR (state NOT IN ('reserved','redeemed') AND ticket IS NULL AND signature IS NULL)),
 CHECK ((state='unknown' AND binding='') OR (state<>'unknown' AND binding<>''))
);
CREATE FUNCTION public.cutover_inventory_transition_guard() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF NEW.owner IS DISTINCT FROM OLD.owner THEN RAISE EXCEPTION 'immutable owner' USING ERRCODE='23514'; END IF;
 IF OLD.state='unknown' AND NEW.state='fresh' AND NEW.binding<>'' AND NEW.ticket IS NULL AND NEW.signature IS NULL THEN RETURN NEW; END IF;
 IF OLD.state='fresh' AND NEW.state='reserved' AND NEW.binding=OLD.binding AND NEW.ticket IS NOT NULL AND NEW.signature IS NOT NULL THEN RETURN NEW; END IF;
 IF OLD.state='reserved' AND NEW.state='redeemed' AND NEW.binding=OLD.binding AND NEW.ticket=OLD.ticket AND NEW.signature=OLD.signature THEN RETURN NEW; END IF;
 RAISE EXCEPTION 'invalid inventory transition' USING ERRCODE='23514';
END $$;
CREATE TRIGGER cutover_inventory_monotone BEFORE UPDATE ON public.d1_prf_authority_candidate FOR EACH ROW EXECUTE FUNCTION public.cutover_inventory_transition_guard();
REVOKE ALL ON FUNCTION public.cutover_inventory_transition_guard() FROM PUBLIC;
INSERT INTO public.d1_physical_lab_session_candidate(owner,context) VALUES (900001,'');
INSERT INTO public.d1_prf_authority_candidate(owner,state,binding) VALUES(900001,'unknown','');
REVOKE ALL ON public.d1_physical_lab_session_candidate,public.d1_prf_authority_candidate FROM PUBLIC,cutover_lab_runtime;
GRANT SELECT ON public.d1_physical_lab_session_candidate,public.d1_prf_authority_candidate TO cutover_lab_runtime;
GRANT UPDATE(context,pending,session,sign_count) ON public.d1_physical_lab_session_candidate TO cutover_lab_runtime;
GRANT UPDATE(state,binding,ticket,signature) ON public.d1_prf_authority_candidate TO cutover_lab_runtime;
COMMIT;
