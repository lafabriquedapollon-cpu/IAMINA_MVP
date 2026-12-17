-- Regression checks for the staged policy, never run on a hosted database.
-- The local test role is NOLOGIN, grants/ownership changes are rolled back.
-- No user, patient, bearer, session, admission, or clinical row is created.
BEGIN;
DO $check$
DECLARE
    target_count integer;
BEGIN
    IF current_database() <> 'iamina_e15_catalog' OR inet_server_addr() IS NOT NULL
    THEN RAISE EXCEPTION 'Unexpected test database'; END IF;
    SELECT count(*) INTO target_count
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      JOIN pg_policy p ON p.polrelid=c.oid
      WHERE n.nspname='public' AND c.relkind IN ('r','p')
        AND c.relname::text LIKE 'diabetes\_%' ESCAPE '\'
        AND c.relrowsecurity AND c.relforcerowsecurity
        AND p.polname='e15_quarantine_deny' AND NOT p.polpermissive
        AND p.polcmd='*' AND p.polroles=ARRAY[0::oid]
        AND pg_get_expr(p.polqual,p.polrelid)='false'
        AND pg_get_expr(p.polwithcheck,p.polrelid)='false';
    IF target_count <> 18 THEN RAISE EXCEPTION 'Incomplete deny-all policy coverage'; END IF;
    IF (SELECT count(*) FROM pg_policy) <> 18 THEN
        RAISE EXCEPTION 'Unexpected policy outside the staged scope';
    END IF;
    IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind IN ('r','p')
          AND c.relname::text NOT LIKE 'diabetes\_%' ESCAPE '\'
          AND NOT c.relrowsecurity AND NOT c.relforcerowsecurity) <> 34
    THEN RAISE EXCEPTION 'Core/auth/Django boundary changed'; END IF;
    RAISE NOTICE 'CATALOG_18_RESTRICTIVE_POLICIES_PASS; OUT_OF_SCOPE_34_UNCHANGED_RLS';
END
$check$;

CREATE ROLE e15_quarantine_fixture NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
GRANT USAGE ON SCHEMA public TO e15_quarantine_fixture;
DO $grant_fixture$
DECLARE target text;
BEGIN
    FOREACH target IN ARRAY ARRAY[
        'diabetes_aftervisitanchor',
        'diabetes_aftervisitfactrecord',
        'diabetes_aichatmessage',
        'diabetes_aisummary',
        'diabetes_auditlog',
        'diabetes_cgmconnection',
        'diabetes_cgmreadingrecord',
        'diabetes_cgmsensorsession',
        'diabetes_clinicalobservationstate',
        'diabetes_companionreviewanchor',
        'diabetes_companionreviewobservationsnapshot',
        'diabetes_demofeedback',
        'diabetes_iaminadeepmemorysnapshot',
        'diabetes_iaminamemorysnapshot',
        'diabetes_labreport',
        'diabetes_logentry',
        'diabetes_patientprofile',
        'diabetes_proactiveinsightstate'
    ]::text[] LOOP
        EXECUTE format('GRANT SELECT ON public.%I TO e15_quarantine_fixture',target);
    END LOOP;
END
$grant_fixture$;
-- The journal's owner is changed only inside this rollback-only fixture, to
-- exercise FORCE RLS even for a non-superuser owner.
ALTER TABLE public.diabetes_logentry OWNER TO e15_quarantine_fixture;
SET LOCAL ROLE e15_quarantine_fixture;
SET LOCAL row_security=on;
DO $active$
DECLARE target text;
BEGIN
    FOREACH target IN ARRAY ARRAY[
        'diabetes_aftervisitanchor',
        'diabetes_aftervisitfactrecord',
        'diabetes_aichatmessage',
        'diabetes_aisummary',
        'diabetes_auditlog',
        'diabetes_cgmconnection',
        'diabetes_cgmreadingrecord',
        'diabetes_cgmsensorsession',
        'diabetes_clinicalobservationstate',
        'diabetes_companionreviewanchor',
        'diabetes_companionreviewobservationsnapshot',
        'diabetes_demofeedback',
        'diabetes_iaminadeepmemorysnapshot',
        'diabetes_iaminamemorysnapshot',
        'diabetes_labreport',
        'diabetes_logentry',
        'diabetes_patientprofile',
        'diabetes_proactiveinsightstate'
    ]::text[] LOOP
        IF NOT row_security_active(format('public.%I',target)::regclass) THEN
            RAISE EXCEPTION 'RLS not active for %',target;
        END IF;
    END LOOP;
    RAISE NOTICE 'RLS_ACTIVE_18_PASS_INCLUDING_NON_BYPASS_OWNER';
END
$active$;
SET LOCAL row_security=off;
DO $refusal$
DECLARE target text;
BEGIN
    FOREACH target IN ARRAY ARRAY[
        'diabetes_aftervisitanchor',
        'diabetes_aftervisitfactrecord',
        'diabetes_aichatmessage',
        'diabetes_aisummary',
        'diabetes_auditlog',
        'diabetes_cgmconnection',
        'diabetes_cgmreadingrecord',
        'diabetes_cgmsensorsession',
        'diabetes_clinicalobservationstate',
        'diabetes_companionreviewanchor',
        'diabetes_companionreviewobservationsnapshot',
        'diabetes_demofeedback',
        'diabetes_iaminadeepmemorysnapshot',
        'diabetes_iaminamemorysnapshot',
        'diabetes_labreport',
        'diabetes_logentry',
        'diabetes_patientprofile',
        'diabetes_proactiveinsightstate'
    ]::text[] LOOP
        BEGIN
            EXECUTE format('SELECT count(*) FROM public.%I',target);
            RAISE EXCEPTION 'RLS refusal absent for %',target;
        EXCEPTION WHEN insufficient_privilege THEN
            IF position('row-level security policy' IN SQLERRM)=0 THEN
                RAISE;
            END IF;
        END;
    END LOOP;
    RAISE NOTICE 'RLS_FAIL_CLOSED_18_PASS';
END
$refusal$;
ROLLBACK;
-- The role must not survive the fixture transaction.
DO $clean$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='e15_quarantine_fixture') THEN
        RAISE EXCEPTION 'Fixture role survived rollback';
    END IF;
    RAISE NOTICE 'E15_QUARANTINE_SQL_PASS; POSITIVE_RUNTIME_BINDING=NOT_RUN; CLINICAL_ADMISSION=FALSE';
END
$clean$;
