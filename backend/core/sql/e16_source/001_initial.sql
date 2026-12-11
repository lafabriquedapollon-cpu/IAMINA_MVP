-- IAMINA E1.6 source projection; apply to main source only after backup.
-- No receipts populated, no triggers, no writes granted, no route activation.
-- A row is not an independent attestation; require atomic producer/receipt guard.
BEGIN;
CREATE ROLE e16_commit_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE SCHEMA e16_source AUTHORIZATION neondb_owner;
REVOKE ALL ON SCHEMA e16_source FROM PUBLIC;
CREATE TABLE e16_source.receipt (uid integer PRIMARY KEY CHECK(uid>0), profile_id bigint UNIQUE NOT NULL CHECK(profile_id>0), subject text UNIQUE NOT NULL CHECK(subject ~ '^[0-9a-f]{32}$'), epoch bigint NOT NULL CHECK(epoch>0), version bigint NOT NULL CHECK(version>=0), op text NOT NULL CHECK(op='birth' OR op ~ '^(logout|password|reset):[0-9a-f]{32}$'), write_xid text NOT NULL);
CREATE VIEW e16_source.committed AS SELECT r.subject,r.epoch,r.version,r.op FROM e16_source.receipt r JOIN public.core_basepatientprofile p ON p.id=r.profile_id AND p.patient_id=r.uid AND p.auth_token_version=r.version JOIN public.auth_user u ON u.id=r.uid AND u.is_active WHERE coalesce(p.firebase_uid,'')='';
REVOKE ALL ON ALL TABLES IN SCHEMA e16_source FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE neondb_owner IN SCHEMA e16_source REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
GRANT USAGE ON SCHEMA e16_source TO e16_commit_reader;
GRANT SELECT ON e16_source.committed TO e16_commit_reader;
COMMIT;
