"""Certified one-shot owner-authorized atomic apply; never publish a deployment."""
from __future__ import annotations
import hashlib
import os
from pathlib import Path
import subprocess
import sys

BACKEND = Path(__file__).resolve().parents[1]
CHILD_SHA256 = 'dc66bec279ad6580acc159d00551c354cc2e179387d614a704b7534c82f79920'
SUCCESS = (
    'D1_CERTIFIED_APPLY_COMMITTED count=1 target=0031 atomic=true recovery_backup=true exact_ledger=true schema_verified=true residual_plan=0 publication=false',
    'D1_MAINTENANCE_CONTEXT no_web=true no_product_secret=true tls_verified=true initial_ca=verified_mozilla',
    'D1_DEPENDENCY_VERSIONS django=6.1.4 psycopg2_binary=2.9.13',
)
CLIENT_SAMPLE_RESULTS = frozenset((
    'D1_CLIENT_ACTIVITY_SAMPLES count=3 other_clients_seen=true',
    'D1_CLIENT_ACTIVITY_SAMPLES count=3 other_clients_seen=false',
))
HOLD_RESULTS = frozenset((
    'D1_MAINTENANCE_HOLD REGISTRAR_DORMANT_ROLE_MISMATCH',
    'D1_MAINTENANCE_HOLD REGISTRAR_DORMANT_MEMBERSHIP_MISMATCH',
    'D1_MAINTENANCE_HOLD REGISTRAR_DORMANT_OWNERSHIP_OR_ACL_MISMATCH',
    'D1_MAINTENANCE_HOLD REGISTRAR_DORMANT_PUBLIC_ACL_MISMATCH',
    'D1_MAINTENANCE_HOLD REGISTRAR_DORMANT_RELATION_ACL_MISMATCH',
    'D1_MAINTENANCE_HOLD REGISTRAR_GUARD_BODY_MISMATCH',
    'D1_MAINTENANCE_HOLD REGISTRAR_GUARD_TRIGGER_MISMATCH',
    'D1_MAINTENANCE_HOLD APPLIED_DEPENDENCY_MISSING',
    'D1_MAINTENANCE_HOLD APPROVED_ROLE_MISMATCH',
    'D1_MAINTENANCE_HOLD ATOMIC_WRITE_LOST',
    'D1_MAINTENANCE_HOLD ATOMIC_PRECOMMIT_STATE_UNVERIFIED',
    'D1_MAINTENANCE_HOLD ATOMIC_COMMIT_STATE_UNVERIFIED',
    'D1_MAINTENANCE_HOLD R6_MIGRATION_BYTES_MISMATCH',
    'D1_MAINTENANCE_HOLD BASELINE_LEDGER_COUNT_CHANGED',
    'D1_MAINTENANCE_HOLD CEREMONY_PURPOSE_CONSTRAINT_MISMATCH',
    'D1_MAINTENANCE_HOLD PRODUCT_COLUMN_TYPES_MISMATCH',
    'D1_MAINTENANCE_HOLD PRODUCT_CHECK_VALIDATION_MISMATCH',
    'D1_MAINTENANCE_HOLD PRODUCT_GUARD_BODY_OR_TRIGGER_MISMATCH',
    'D1_MAINTENANCE_HOLD stage=baseline_schema_reconciliation',
    'D1_MAINTENANCE_HOLD ATOMIC_WRITE_NOT_ENFORCED',
    'D1_MAINTENANCE_HOLD AUTH_USER_REFERENCE_PRIVILEGE_MISSING',
    'D1_MAINTENANCE_HOLD BACKUP_ATTESTATION_EXPIRED',
    'D1_MAINTENANCE_HOLD BACKUP_ATTESTATION_MISMATCH',
    'D1_MAINTENANCE_HOLD BACKUP_ATTESTATION_REQUIRED',
    'D1_MAINTENANCE_HOLD PRIMARY_STATE_UNVERIFIED',
    'D1_MAINTENANCE_HOLD BASELINE_OR_LEDGER_CHANGED',
    'D1_MAINTENANCE_HOLD CANONICAL_TARGET_MISMATCH',
    'D1_MAINTENANCE_HOLD CA_BUNDLE_PATH_UNVERIFIED',
    'D1_MAINTENANCE_HOLD CA_BUNDLE_UNVERIFIED',
    'D1_MAINTENANCE_HOLD CHANNEL_BINDING_REQUIRED',
    'D1_MAINTENANCE_HOLD COHERENT_SNAPSHOT_NOT_ENFORCED',
    'D1_MAINTENANCE_HOLD CREDENTIALS_FORBIDDEN_FOR_REGISTRY_CHECK',
    'D1_MAINTENANCE_HOLD DATABASE_TABLESPACE_UNVERIFIED',
    'D1_MAINTENANCE_HOLD DEPENDENCY_VERSION_MISMATCH',
    'D1_MAINTENANCE_HOLD DIRECT_TLS_IDENTITY_NOT_VERIFIED',
    'D1_MAINTENANCE_HOLD DIRECT_TLS_INPUT_REQUIRED',
    'D1_MAINTENANCE_HOLD EXACT_FORWARD_PLAN_REQUIRED',
    'D1_MAINTENANCE_HOLD EXISTING_COLUMN_SHAPE_UNVERIFIED',
    'D1_MAINTENANCE_HOLD EXISTING_RELATION_SHAPE_UNVERIFIED',
    'D1_MAINTENANCE_HOLD EXISTING_TRIGGER_OR_LOCK_PRIVILEGE_MISSING',
    'D1_MAINTENANCE_HOLD EXPLICIT_MODE_REQUIRED',
    'D1_MAINTENANCE_HOLD FINAL_CHECK_CONSTRAINT_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_COLUMN_SET_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_EXPECTED_INDEX_MISSING',
    'D1_MAINTENANCE_HOLD FINAL_FOREIGN_KEY_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_FUNCTION_CATALOG_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_GRAPH_OR_PLAN_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_LEDGER_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_MODEL_TABLES_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_NAMED_CONSTRAINT_MISSING',
    'D1_MAINTENANCE_HOLD FINAL_NAMED_INDEX_MISSING',
    'D1_MAINTENANCE_HOLD FINAL_PRIMARY_KEY_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_TABLE_CATALOG_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_TRIGGER_CATALOG_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_TRIGGER_SPEC_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_UNIQUE_CONSTRAINT_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_UNIQUE_FIELD_MISMATCH',
    'D1_MAINTENANCE_HOLD FINAL_UNKNOWN_CONSTRAINT',
    'D1_MAINTENANCE_HOLD FRESH_MAINTENANCE_PROCESS_REQUIRED',
    'D1_MAINTENANCE_HOLD FUTURE_FUNCTION_COLLISION',
    'D1_MAINTENANCE_HOLD FUTURE_RELATION_COLLISION',
    'D1_MAINTENANCE_HOLD FUTURE_TRIGGER_COLLISION',
    'D1_MAINTENANCE_HOLD IAMINA_D1_HTTP_MODE',
    'D1_MAINTENANCE_HOLD LEDGER_INSERT_PRIVILEGE_UNVERIFIED',
    'D1_MAINTENANCE_HOLD LEDGER_SEQUENCE_PRIVILEGE_MISSING',
    'D1_MAINTENANCE_HOLD MAINTENANCE_APP_REGISTRY_MISMATCH',
    'D1_MAINTENANCE_HOLD MIGRATION_GRAPH_NODE_MISSING',
    'D1_MAINTENANCE_HOLD MIGRATION_LEDGER_ABSENT',
    'D1_MAINTENANCE_HOLD MIGRATION_LEDGER_DUPLICATE_OR_EMPTY',
    'D1_MAINTENANCE_HOLD CLIENT_SAMPLE_INVALID',
    'D1_MAINTENANCE_HOLD SQLSTATE_LOCK_NOT_AVAILABLE',
    'D1_MAINTENANCE_HOLD SQLSTATE_DEADLOCK',
    'D1_MAINTENANCE_HOLD SQLSTATE_SERIALIZATION_FAILURE',
    'D1_MAINTENANCE_HOLD SQLSTATE_QUERY_CANCELED_OR_STATEMENT_TIMEOUT',
    'D1_MAINTENANCE_HOLD PRIMARY_KEY_UNVERIFIED',
    'D1_MAINTENANCE_HOLD PRODUCT_ENVIRONMENT_FORBIDDEN',
    'D1_MAINTENANCE_HOLD PROFILE_FOREIGN_KEY_UNVERIFIED',
    'D1_MAINTENANCE_HOLD PROFILE_UNIQUE_LINK_UNVERIFIED',
    'D1_MAINTENANCE_HOLD PROVIDER_DEPENDENCY_DIR_UNVERIFIED',
    'D1_MAINTENANCE_HOLD ROLE_CHANGED',
    'D1_MAINTENANCE_HOLD SCHEMA_OR_LANGUAGE_PRIVILEGE_MISSING',
    'D1_MAINTENANCE_HOLD SECURE_MAINTENANCE_INJECTION_REQUIRED',
    'D1_MAINTENANCE_HOLD SESSION_DEFAULT_READ_ONLY_LOST',
    'D1_MAINTENANCE_HOLD SOURCE_MANIFEST_MISMATCH',
    'D1_MAINTENANCE_HOLD SOURCE_MANIFEST_PATH_INVALID',
    'D1_MAINTENANCE_HOLD SOURCE_MANIFEST_TREE_MISMATCH',
    'D1_MAINTENANCE_HOLD STRICT_TLS_OPTIONS_NOT_IN_USE',
    'D1_MAINTENANCE_HOLD TARGET_SCHEMA_CONTEXT_UNVERIFIED',
    'D1_MAINTENANCE_HOLD TRANSACTIONAL_DDL_REQUIRED',
    'D1_MAINTENANCE_HOLD UNEXPECTED_AI_MODEL_OR_MIGRATION_SOURCE',
    'D1_MAINTENANCE_HOLD UNEXPECTED_IMPORT_CONNECTION',
    'D1_MAINTENANCE_HOLD UNEXPECTED_REGISTRY_CONNECTION',
    'D1_MAINTENANCE_HOLD UNREVIEWED_CONNECTION_OVERRIDE',
    'D1_MAINTENANCE_HOLD UNREVIEWED_DIRECT_DSN_OPTIONS',
    'D1_MAINTENANCE_HOLD UNREVIEWED_POSTGRES_DRIVER',
    'D1_MAINTENANCE_HOLD VERIFIED_SYSTEM_TRUST_CLIENT_REQUIRED',
    'D1_MAINTENANCE_HOLD stage=apply_execution',
    'D1_MAINTENANCE_HOLD stage=apply_locks',
    'D1_MAINTENANCE_HOLD stage=apply_precommit_gate',
    'D1_MAINTENANCE_HOLD stage=apply_recheck',
    'D1_MAINTENANCE_HOLD stage=apply_reconciliation',
    'D1_MAINTENANCE_HOLD stage=apply_schema_reconciliation',
    'D1_MAINTENANCE_HOLD stage=apply_snapshot',
    'D1_MAINTENANCE_HOLD stage=backup_attestation',
    'D1_MAINTENANCE_HOLD stage=backup_point',
    'D1_MAINTENANCE_HOLD stage=collision_metadata',
    'D1_MAINTENANCE_HOLD stage=connection_close',
    'D1_MAINTENANCE_HOLD stage=ddl_privilege_metadata',
    'D1_MAINTENANCE_HOLD stage=driver_identity',
    'D1_MAINTENANCE_HOLD stage=ledger_metadata',
    'D1_MAINTENANCE_HOLD stage=maintenance_input',
    'D1_MAINTENANCE_HOLD stage=maintenance_registry',
    'D1_MAINTENANCE_HOLD stage=migration_plan',
    'D1_MAINTENANCE_HOLD stage=relation_metadata',
    'D1_MAINTENANCE_HOLD stage=result_report',
    'D1_MAINTENANCE_HOLD stage=role_metadata',
    'D1_MAINTENANCE_HOLD stage=source_identity',
    'D1_MAINTENANCE_HOLD stage=transaction_entry',
    'D1_MAINTENANCE_HOLD stage=transaction_exit',
))

def run():
    if (Path.cwd().resolve() != BACKEND or os.environ.get('VERCEL_ENV') != 'production'
            or os.environ.get('IAMINA_ENV') != 'development'
            or os.environ.get('IAMINA_D1_HTTP_MODE', 'quarantine') != 'quarantine'):
        print('D1_CERTIFIED_MAINTENANCE_HOLD context')
        return
    if any(k.startswith('PG') or k in {'SSL_CERT_FILE', 'SSL_CERT_DIR', 'OPENSSL_CONF'}
           for k in os.environ):
        print('D1_CERTIFIED_MAINTENANCE_HOLD explicit_connection_or_trust_override')
        return
    if any(k.startswith('D1_MAINTENANCE_') for k in os.environ):
        print('D1_CERTIFIED_MAINTENANCE_HOLD child_input_override')
        return
    child = Path(__file__).with_name('d1_maintenance_ddl_precheck.py')
    if (not child.is_file() or child.is_symlink()
            or child.resolve().parent != Path(__file__).resolve().parent
            or hashlib.sha256(child.read_bytes()).hexdigest() != CHILD_SHA256):
        print('D1_CERTIFIED_MAINTENANCE_HOLD child_identity')
        return
    uri = os.environ.get('DATABASE_URL')
    if not uri:
        print('D1_CERTIFIED_MAINTENANCE_HOLD native_injection_missing')
        return
    # No product SECRET_KEY, deployment identity, runtime settings, or other
    # secrets are passed to the child. No shell or secret-containing argv.
    result = subprocess.run([sys.executable, '-I', '-B', str(child), 'apply-only'],
                            env={'D1_MAINTENANCE_DATABASE_URL': uri, 'LC_ALL': 'C.UTF-8'},
                            cwd=str(BACKEND), stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding='utf-8', errors='strict', timeout=180,
                            check=False)
    del uri
    if result.returncode != 0:
        # Only predetermined finite child statuses can reach build logs.
        known = set(result.stderr.splitlines()) & HOLD_RESULTS
        if len(known) == 1:
            print(next(iter(known)))
        print('D1_CERTIFIED_MAINTENANCE_HOLD child_failed outcome=unverified_no_retry')
        return
    lines = result.stdout.splitlines()
    if result.stderr or len(lines)!=len(SUCCESS)+1 or tuple(lines[:-1])!=SUCCESS or lines[-1] not in CLIENT_SAMPLE_RESULTS:
        print('D1_CERTIFIED_MAINTENANCE_HOLD child_result_unverified outcome=unverified_no_retry')
        return
    for status in lines:
        print(status)
    print('D1_CERTIFIED_APPLY_MATCH count=1 target=0031 atomic=true publication=false no_retry=true')

if __name__ == '__main__':
    try:
        run()
    except subprocess.TimeoutExpired:
        print('D1_CERTIFIED_MAINTENANCE_HOLD timeout outcome=unverified_no_retry')
    except Exception:
        print('D1_CERTIFIED_MAINTENANCE_HOLD adapter_failure outcome=unverified_no_retry')
    finally:
        # Required even on an exact successful committed apply: provider must
        # never publish/assign this deployment as a product artifact.
        print('D1_CERTIFIED_NONPUBLISHABLE exit=86', flush=True)
        raise SystemExit(86)
