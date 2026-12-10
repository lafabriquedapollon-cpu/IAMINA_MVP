-- IAMINA E1.6 / hosted witness, PostgreSQL 16. Metadata only.
-- Apply as witness_owner on the dedicated empty iamina_witness database.
-- No runtime LOGIN, no opening of HOLD, no admission or source proof.
-- Confirmation capability is NOT a source attestation; independent confirmer required.
-- Global control locking serializes witness mutations, not source/HTTP admission.
BEGIN;
CREATE ROLE e16_observer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE e16_reserver NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE e16_confirmer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE SCHEMA e16_w AUTHORIZATION witness_owner;
REVOKE ALL ON SCHEMA e16_w FROM PUBLIC;
CREATE TABLE e16_w.control (singleton boolean PRIMARY KEY CHECK (singleton), epoch bigint NOT NULL CHECK(epoch>0), held boolean NOT NULL DEFAULT true);
INSERT INTO e16_w.control(singleton,epoch,held) VALUES(true,1,true);
CREATE TABLE e16_w.fence (subject text PRIMARY KEY CHECK(subject ~ '^[0-9a-f]{32}$'), epoch bigint NOT NULL CHECK(epoch>0), version bigint NOT NULL CHECK(version>=0), op text NOT NULL CHECK(op='birth' OR op ~ '^(logout|password|reset):[0-9a-f]{32}$'), previous text NOT NULL CHECK(previous='birth' OR previous ~ '^(logout|password|reset):[0-9a-f]{32}$'), pending boolean NOT NULL);
CREATE TABLE e16_w.ops (subject text NOT NULL REFERENCES e16_w.fence(subject), op text NOT NULL CHECK(op ~ '^(logout|password|reset):[0-9a-f]{32}$'), PRIMARY KEY(subject,op));
REVOKE ALL ON ALL TABLES IN SCHEMA e16_w FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE witness_owner IN SCHEMA e16_w REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
GRANT USAGE ON SCHEMA e16_w TO e16_observer,e16_reserver,e16_confirmer;
GRANT SELECT ON e16_w.control TO e16_observer;
COMMIT;
