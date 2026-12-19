-- Read-only owner-path and cross-owner integrity catalog. No clinical rows.
-- Run only AFTER the existing deny-all barrier has been installed.
BEGIN READ ONLY;
DO $audit$
DECLARE
    e record;
    source_oid oid;
    dest_oid oid;
    source_att smallint;
    dest_att smallint;
    fk_count integer;
    actual_notnull boolean;
    indexed boolean;
    total integer := 0;
    cgm_composite boolean;
    cgm_triggers integer;
BEGIN
    IF current_database() <> 'iamina_e15_catalog'
      OR inet_server_addr() IS NOT NULL
      OR current_setting('server_version_num')::int NOT BETWEEN 160000 AND 169999
      OR current_setting('transaction_read_only') <> 'on'
    THEN RAISE EXCEPTION 'local read-only fixture required'; END IF;

    IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_policy p ON p.polrelid=c.oid
        WHERE n.nspname='public' AND c.relname::text LIKE 'diabetes\_%' ESCAPE '\'
        AND c.relrowsecurity AND c.relforcerowsecurity AND p.polname='e15_quarantine_deny'
        AND NOT p.polpermissive AND p.polcmd='*' AND p.polroles=ARRAY[0::oid]
        AND pg_get_expr(p.polqual,p.polrelid)='false' AND pg_get_expr(p.polwithcheck,p.polrelid)='false') <> 18
    THEN RAISE EXCEPTION 'deny-all invariant missing'; END IF;

    -- 18 clinical source edges and the shared core profile terminal edge.
    FOR e IN SELECT * FROM (VALUES
      ('diabetes_aftervisitanchor','patient_id','auth_user','id',true),
      ('diabetes_aftervisitfactrecord','anchor_id','diabetes_aftervisitanchor','id',true),
      ('diabetes_aichatmessage','patient_id','auth_user','id',true),
      ('diabetes_aisummary','patient_id','auth_user','id',true),
      ('diabetes_auditlog','patient_id','auth_user','id',false),
      ('diabetes_cgmconnection','patient_id','auth_user','id',true),
      ('diabetes_cgmreadingrecord','patient_id','auth_user','id',true),
      ('diabetes_cgmsensorsession','patient_id','auth_user','id',true),
      ('diabetes_clinicalobservationstate','patient_id','auth_user','id',true),
      ('diabetes_companionreviewanchor','patient_id','auth_user','id',true),
      ('diabetes_companionreviewobservationsnapshot','anchor_id','diabetes_companionreviewanchor','id',true),
      ('diabetes_demofeedback','patient_id','auth_user','id',true),
      ('diabetes_iaminadeepmemorysnapshot','patient_id','auth_user','id',true),
      ('diabetes_iaminamemorysnapshot','patient_id','auth_user','id',true),
      ('diabetes_labreport','patient_id','auth_user','id',true),
      ('diabetes_logentry','patient_id','auth_user','id',true),
      ('diabetes_patientprofile','base_profile_id','core_basepatientprofile','id',true),
      ('diabetes_proactiveinsightstate','observation_id','diabetes_clinicalobservationstate','id',true),
      ('core_basepatientprofile','patient_id','auth_user','id',true)
    ) AS m(src,col,dest,dest_col,required)
    LOOP
        source_oid := to_regclass(format('public.%I',e.src));
        dest_oid := to_regclass(format('public.%I',e.dest));
        SELECT a.attnum,a.attnotnull INTO STRICT source_att,actual_notnull
          FROM pg_attribute a WHERE a.attrelid=source_oid AND a.attname=e.col
          AND a.attnum>0 AND NOT a.attisdropped;
        SELECT a.attnum INTO STRICT dest_att
          FROM pg_attribute a WHERE a.attrelid=dest_oid AND a.attname=e.dest_col
          AND a.attnum>0 AND NOT a.attisdropped;
        SELECT count(*) INTO fk_count FROM pg_constraint c
          WHERE c.conrelid=source_oid AND c.confrelid=dest_oid AND c.contype='f'
          AND c.convalidated AND c.conkey=ARRAY[source_att] AND c.confkey=ARRAY[dest_att];
        IF fk_count<>1 OR actual_notnull IS DISTINCT FROM e.required
        THEN RAISE EXCEPTION 'owner path mismatch %.% -> %.%; fk=% required=%',e.src,e.col,e.dest,e.dest_col,fk_count,actual_notnull; END IF;
        SELECT EXISTS(SELECT 1 FROM pg_index i WHERE i.indrelid=source_oid
            AND i.indisvalid AND i.indisready AND i.indpred IS NULL AND i.indkey[0]=source_att)
          INTO indexed;
        total := total+1;
        RAISE NOTICE 'OWNER_EDGE_PASS %.% -> %.% | mandatory=% | leading_index=%',e.src,e.col,e.dest,e.dest_col,actual_notnull,indexed;
    END LOOP;
    IF total<>19 THEN RAISE EXCEPTION 'wrong path coverage'; END IF;
    RAISE NOTICE 'OWNER_PATHS_CATALOG_PASS 18/18; SUPPORTING_CORE_EDGE=1/1; NULL_OWNER_AUDIT=DENY_REQUIRED';

    -- Additional relationship may link two different owner paths. Report actual
    -- database constraint evidence, not a positive access or integrity verdict.
    SELECT EXISTS(
        SELECT 1 FROM pg_constraint c
        JOIN pg_attribute s ON s.attrelid=c.conrelid AND s.attname='session_id'
        JOIN pg_attribute p ON p.attrelid=c.conrelid AND p.attname='patient_id'
        JOIN pg_attribute d ON d.attrelid=c.confrelid AND d.attname='id'
        JOIN pg_attribute q ON q.attrelid=c.confrelid AND q.attname='patient_id'
        WHERE c.conrelid='public.diabetes_cgmreadingrecord'::regclass
        AND c.confrelid='public.diabetes_cgmsensorsession'::regclass
        AND c.contype='f' AND c.convalidated
        AND ((c.conkey=ARRAY[s.attnum,p.attnum] AND c.confkey=ARRAY[d.attnum,q.attnum])
          OR (c.conkey=ARRAY[p.attnum,s.attnum] AND c.confkey=ARRAY[q.attnum,d.attnum]))
    ) INTO cgm_composite;
    SELECT count(*) INTO cgm_triggers FROM pg_trigger
      WHERE tgrelid IN ('public.diabetes_cgmreadingrecord'::regclass,'public.diabetes_cgmsensorsession'::regclass)
      AND NOT tgisinternal AND tgenabled<>'D';
    RAISE NOTICE 'CGM_SAME_OWNER_COMPOSITE_FK=%; ENABLED_NONINTERNAL_TRIGGERS=%',cgm_composite,cgm_triggers;
    RAISE NOTICE 'CGM_CROSS_OWNER_RUNTIME_PROOF=NOT_RUN';
END
$audit$;

-- Full clinical FK inventory: any extra relation requires ownership analysis.
SELECT c.conrelid::regclass::text AS source, c.confrelid::regclass::text AS destination,
       pg_get_constraintdef(c.oid) AS definition, c.convalidated AS validated
FROM pg_constraint c
JOIN pg_class src ON c.conrelid=src.oid JOIN pg_namespace ns ON ns.oid=src.relnamespace
WHERE ns.nspname='public' AND src.relname::text LIKE 'diabetes\_%' ESCAPE '\' AND c.contype='f'
ORDER BY 1,2,3;
SELECT i.indrelid::regclass::text AS source, i.indexrelid::regclass::text AS index_name,
       i.indisunique, i.indisvalid, pg_get_indexdef(i.indexrelid) AS definition
FROM pg_index i WHERE i.indrelid IN ('public.diabetes_patientprofile'::regclass,'public.core_basepatientprofile'::regclass)
ORDER BY 1,2;
ROLLBACK;

-- Permission ceiling on a disposable role, without clinical data. All grants
-- and the role are reverted. Existing clinical ACL and policies stay intact.
BEGIN;
CREATE ROLE e15_owner_catalog_reader NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT NOCREATEROLE NOCREATEDB NOREPLICATION;
GRANT USAGE ON SCHEMA public TO e15_owner_catalog_reader;
DO $acl$
DECLARE t record; n integer:=0; role_name constant text:='e15_owner_catalog_reader';
BEGIN
    FOR t IN SELECT c.oid,c.relname FROM pg_class c JOIN pg_namespace ns ON ns.oid=c.relnamespace
      WHERE ns.nspname='public' AND c.relkind IN ('r','p')
        AND c.relname::text LIKE 'diabetes\_%' ESCAPE '\'
    LOOP
        EXECUTE format('GRANT SELECT ON public.%I TO e15_owner_catalog_reader',t.relname);
        IF NOT has_table_privilege(role_name,t.oid,'SELECT')
           OR has_table_privilege(role_name,t.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
           OR pg_has_role(role_name, (SELECT relowner FROM pg_class WHERE oid=t.oid),'MEMBER')
        THEN RAISE EXCEPTION 'unexpected role privilege for %',t.relname; END IF;
        n:=n+1;
    END LOOP;
    IF n<>18 OR has_schema_privilege(role_name,'public','CREATE') THEN
        RAISE EXCEPTION 'unexpected fixture scope'; END IF;
    IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace ns ON ns.oid=c.relnamespace
        WHERE CASE WHEN ns.nspname='public' AND c.relkind IN ('r','p')
          AND c.relname::text NOT LIKE 'diabetes\_%' ESCAPE '\'
          THEN (has_table_privilege(role_name,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
            OR has_any_column_privilege(role_name,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')) ELSE false END)
      OR EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace ns ON ns.oid=c.relnamespace
        WHERE CASE WHEN ns.nspname='public' AND c.relkind='S' THEN has_sequence_privilege(role_name,c.oid,'USAGE,SELECT,UPDATE') ELSE false END)
      THEN RAISE EXCEPTION 'fixture got out-of-scope grants'; END IF;
    RAISE NOTICE 'ROLE_CEILING_CATALOG_PASS 18/18 SELECT_ONLY; CORE_AND_SEQUENCES_DENIED';
END
$acl$;
SET LOCAL ROLE e15_owner_catalog_reader;
DO $reader$
DECLARE t text; n integer:=0;
BEGIN
    FOR t IN SELECT c.relname FROM pg_class c JOIN pg_namespace ns ON ns.oid=c.relnamespace
      WHERE ns.nspname='public' AND c.relkind IN ('r','p')
        AND c.relname::text LIKE 'diabetes\_%' ESCAPE '\'
    LOOP
        IF NOT row_security_active(format('public.%I',t)::regclass) THEN
            RAISE EXCEPTION 'quarantine inactive: %',t;
        END IF;
        n:=n+1;
    END LOOP;
    IF n<>18 THEN RAISE EXCEPTION 'scope changed'; END IF;
    RAISE NOTICE 'ROLE_QUARANTINE_ACTIVE_PASS 18/18; NO_ROW_ACCESS';
END
$reader$;
ROLLBACK;
DO $clean$
BEGIN
    IF EXISTS(SELECT FROM pg_roles WHERE rolname='e15_owner_catalog_reader') THEN
        RAISE EXCEPTION 'role survived rollback';
    END IF;
    IF (SELECT count(*) FROM pg_policy WHERE polname='e15_quarantine_deny')<>18 THEN
        RAISE EXCEPTION 'quarantine changed';
    END IF;
    RAISE NOTICE 'E15_OWNER_CATALOG_COMPLETE; QUARANTINE_UNCHANGED; POSITIVE_ACCESS=NOT_RUN; CLINICAL_ADMISSION=FALSE';
END
$clean$;
