-- E1.5-I: staged SQL quarantine for the exact migrated diabetes schema.
-- NOT a Django migration. No production execution, identity binding or admission.
-- This is an intentionally closed barrier, not a working patient-access policy.
-- Core/auth and all grants/owners are unchanged. A release requires separate
-- authorization, a non-substitutable identity, positive access and rollback proof.
-- Only the disposable PG16 database and local socket used by the existing CI.
DO $e15$
DECLARE
    expected constant text[] := ARRAY[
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
    ]::text[];
    actual text[];
    target text;
    prior_acl aclitem[];
    prior_owner oid;
BEGIN
    IF current_database() <> 'iamina_e15_catalog'
        OR inet_server_addr() IS NOT NULL
        OR current_setting('server_version_num')::int NOT BETWEEN 160000 AND 169999
    THEN RAISE EXCEPTION 'E1.5 staged SQL is limited to its disposable local PG16 fixture';
    END IF;

    SELECT array_agg(c.relname::text ORDER BY c.relname::text COLLATE "C")
      INTO actual
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname='public' AND c.relkind IN ('r','p')
        AND c.relname::text LIKE 'diabetes\_%' ESCAPE '\';
    IF actual IS DISTINCT FROM expected THEN
        RAISE EXCEPTION 'E1.5 diabetes relation inventory changed; review required';
    END IF;

    -- Never overwrite an existing protection or silently accept a drifted baseline.
    IF EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname::text=ANY(expected)
          AND (c.relrowsecurity OR c.relforcerowsecurity OR EXISTS (
              SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid))
    ) THEN RAISE EXCEPTION 'E1.5 requires the verified policy-free baseline';
    END IF;

    FOREACH target IN ARRAY expected LOOP
        SELECT c.relacl,c.relowner INTO STRICT prior_acl,prior_owner
          FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
          WHERE n.nspname='public' AND c.relname=target;
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',target);
        EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY',target);
        EXECUTE format('CREATE POLICY e15_quarantine_deny ON public.%I AS RESTRICTIVE FOR ALL TO PUBLIC USING (false) WITH CHECK (false)',target);
        IF NOT EXISTS (
            SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND c.relname=target
              AND c.relacl IS NOT DISTINCT FROM prior_acl AND c.relowner=prior_owner
        ) THEN RAISE EXCEPTION 'E1.5 ACL or ownership changed unexpectedly';
        END IF;
    END LOOP;
END
$e15$;
