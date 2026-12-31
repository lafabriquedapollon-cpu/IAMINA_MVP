"""Dedicated owner-authorized atomic direct R6 migration 0031 only.
Previously committed 0020–0030 remain untouched. No publication or reverse.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import os
import re
from importlib import import_module
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1]
TARGET = '0031_d1_registration_guard'
BASELINE = '0030_d1_product_initial_consumption'
# Independent non-secret fingerprint from the owner-confirmed Neon compute
# host and database, matched to the existing Vercel Config values.
CANONICAL_TARGET_SHA256 = '16c0f47d83b17bbbf2746fd334d7a5b52d3130e904f7e725f8ec290ca81fcd9b'
ACQUIRED = (
    ('0020_d2_notification_center', '4031330a83379ae3b70cba0cdbdcd4cb1abd7406'),
    ('0021_d3_feature_intent', '73520cc6b46a46ba18daa828a57aa4e5b62de23e'),
    ('0022_d1_vault_inventory', '1301e370467f1516ffba5116a4e81b66e869b285'),
    ('0023_d1_session_challenge', '0dbf1083c17aaa48c971b6d61dc75a29aeb4b676'),
    ('0024_d1_session_identity_invalidation', '2efd4ac181b3755e7f556c80a35aeaacc9d84912'),
    ('0025_d1_session_operation_scope', 'fb1dd28c42eefc467debfcaa702de85f41915bb6'),
    ('0026_d1_native_session_binding', 'bdc71f00cf947fbdc1401b74bb449c12ffd158fd'),
    ('0027_d1_webauthn_identity', '675bbb1f29ba31fb14ad337825dd9f6317c5700e'),
    ('0028_d1_account_birth', '7bcfff239e6e88ed325959d9dd67fbafd5ef8d98'),
    ('0029_d1_provision_operation', 'c3223d13afbe1d927ed08375949946ce0058aca9'),
    ('0030_d1_product_initial_consumption', 'c1da357f9438fcb59ac4eca68994287e6f273745'),
)
EXPECTED = (('0031_d1_registration_guard', '2d1c5b071cb58524179d8eb01739304440460b2d'),)
PRODUCT_TABLE = 'core_d1productinitialconsumption'
ALTERNATE_SETUP_TABLE = 'core_d1productsetupjournal'
PRODUCT_GUARD = 'core_d1_product_initial_guard'
REGISTRAR_GUARDS = {
    'core_d1_registrar_user_guard_v1': ('auth_user',7,False,False,'af2979e7a884ca9fddedbd7ca3dab74a74f2183e7c179c40b9a7baa3c7e49c51'),
    'core_d1_registrar_profile_guard_v1': ('core_basepatientprofile',7,False,False,'f5116b7fd51c11f200d40691729a9e43e6121fccfc7038b147d715fe7997ae50'),
    'core_d1_registrar_complete_guard_v1': ('auth_user',5,True,True,'d5c351cdfabaafd954641dcff3432663c8a5b00af700497c9657003d4d6b62a6'),
}
PURPOSE_BEFORE = "CHECK ((((create_challenge IS NOT NULL) AND ((purpose)::text = 'enroll'::text) AND (length(create_challenge) = 32)) OR ((create_challenge IS NULL) AND ((purpose)::text = ANY ((ARRAY['assert'::character varying, 'reserve'::character varying, 'redeem'::character varying])::text[])))))"
PURPOSE_AFTER = "CHECK ((((create_challenge IS NOT NULL) AND ((purpose)::text = 'enroll'::text) AND (length(create_challenge) = 32)) OR ((create_challenge IS NULL) AND ((purpose)::text = ANY ((ARRAY['assert'::character varying, 'reserve'::character varying, 'redeem'::character varying, 'initial'::character varying, 'open'::character varying])::text[])))))"


# Owner-approved historical recovery metadata. External no-use must be maintained; not a freeze.
BACKUP_ATTESTATION = {
    'project': 'square-sun-82359137',
    'parent': 'br-fragrant-frost-b1lbdfzs',
    'backup': 'br-empty-base-b1zo34m0',
    'backup_lsn': '0/35E00F8',
    'observed_parent_lsn': '0/35E0130',
    'backup_created_at': '2026-12-31T07:49:32Z',
    'checked_at': '2026-12-31T07:49:49.744Z',
    'expires_at': '2026-12-31T08:19:49Z',
    'role_sha256': '6f198191100386e1f0c093fc1c902c0520c6382059d75fb4743ec1ec75cc7842',
    'target_sha256': '16c0f47d83b17bbbf2746fd334d7a5b52d3130e904f7e725f8ec290ca81fcd9b',
    'no_compute': True,
    'backup_ready': True,
    'parent_ready': True,
    'operator_no_use': True,
    'recovery_only': True,
    'automatic_restore': False,
    'wal_unattributed': True,
    'baseline': '0030_d1_product_initial_consumption',
    'scope': 'R6_0031_ONLY',
}

STAGE = 'source_identity'


class PreflightHold(Exception):
    pass


def require(condition, code):
    if not condition:
        raise PreflightHold(code)


SOURCE_MANIFEST = (
    ('core/models.py', '5df981b6a6d95e3992bb31941b7f5e74e901787f'),
    ('core/apps.py', '07cac52910220cb6dc99b9c501235daf914f3481'),
    ('ai/apps.py', '7880c9adfb7d66314bb1efcc5a4f8f468c08f312'),
    ('diabetes/apps.py', '6b61ae2133198e28ead9b09aa9a36b2610bcacad'),
    ('ai/__init__.py', 'e69de29bb2d1d6434b8b29ae775ad8c2e48c5391'),
    ('core/__init__.py', 'e69de29bb2d1d6434b8b29ae775ad8c2e48c5391'),
    ('core/finops_events.py', 'e95272bf49af5852c312a1991a310af010c12cf9'),
    ('core/migrations/__init__.py', 'e69de29bb2d1d6434b8b29ae775ad8c2e48c5391'),
    ('core/migrations/0001_initial.py', '5db72a18da6675dc59b3184f3d052d703ad88593'),
    ('core/migrations/0002_observabilityevent.py', 'f1a265374e313fcbdfd8fd4680123f7717efb268'),
    ('core/migrations/0003_erasurerecord.py', '5ec3df675ed3edc5dc0dc13c7fc3e4773f1016ec'),
    ('core/migrations/0004_basepatientprofile.py', 'c501f1f4ada1d3472809b1945474ea8d880ec8a4'),
    ('core/migrations/0005_patientmodule.py', '2c2913479a3f878bb348d96c7366e1ff0cde20ee'),
    ('core/migrations/0006_copy_basepatientprofile_data.py', '3f4f2d4d08a329802c222a0bf436d011687a7f69'),
    ('core/migrations/0007_backfill_diabetes_module.py', 'bbdf5b74611d03e826f58e1a0af9b434dcab3614'),
    ('core/migrations/0008_p0_auth_profile_nullable_facts.py', '55cc5eec780a98152f3fc1ca1965b6b21aecb79c'),
    ('core/migrations/0009_ai_media_consent_grant.py', '978acfbe0b30268958ca5c1e42db34d88701923f'),
    ('core/migrations/0010_patient_locale_preference.py', '993720bf48f8ec0dd20d6890e3fe892048728c43'),
    ('core/migrations/0011_basepatientprofile_auth_token_version.py', 'e8987803c41f66c7fffc8d467cd36504f374ba62'),
    ('core/migrations/0012_alter_basepatientprofile_firebase_uid.py', '8c47d74441552c7a5fdec7642cb54b16628679c5'),
    ('core/migrations/0013_ai_budget_ledger.py', 'e335fc476e18bc26ce09479cdd6e6c75402c9301'),
    ('core/migrations/0014_ai_provider_failure_guard.py', '864247d927acff34952e25090548e38d1f6bf8be'),
    ('core/migrations/0015_ai_user_throttle.py', '6a6a9926b10d9a92b0c3a1dbb4e64c4cdfa34e14'),
    ('core/migrations/0016_alter_patientlocalepreference_dialect.py', 'c337fd53d5395a877c5b0f31af840c7248980f04'),
    ('core/migrations/0017_finopstelemetryevent.py', 'dca7081c206e7b91801e649ef1c0812b6ed8d2b2'),
    ('core/migrations/0018_versioned_ai_consent_evidence.py', '8350b3018b15be68ca64e784789a1880c5792d55'),
    ('core/migrations/0019_auth_abuse_bucket.py', '91d025f90a2112070c19e905ab40808e6623da13'),
    ('core/migrations/0020_d2_notification_center.py', '4031330a83379ae3b70cba0cdbdcd4cb1abd7406'),
    ('core/migrations/0021_d3_feature_intent.py', '73520cc6b46a46ba18daa828a57aa4e5b62de23e'),
    ('core/migrations/0022_d1_vault_inventory.py', '1301e370467f1516ffba5116a4e81b66e869b285'),
    ('core/migrations/0023_d1_session_challenge.py', '0dbf1083c17aaa48c971b6d61dc75a29aeb4b676'),
    ('core/migrations/0024_d1_session_identity_invalidation.py', '2efd4ac181b3755e7f556c80a35aeaacc9d84912'),
    ('core/migrations/0025_d1_session_operation_scope.py', 'fb1dd28c42eefc467debfcaa702de85f41915bb6'),
    ('core/migrations/0026_d1_native_session_binding.py', 'bdc71f00cf947fbdc1401b74bb449c12ffd158fd'),
    ('core/migrations/0027_d1_webauthn_identity.py', '675bbb1f29ba31fb14ad337825dd9f6317c5700e'),
    ('core/migrations/0028_d1_account_birth.py', '7bcfff239e6e88ed325959d9dd67fbafd5ef8d98'),
    ('core/migrations/0029_d1_provision_operation.py', 'c3223d13afbe1d927ed08375949946ce0058aca9'),
    ('core/migrations/0030_d1_product_initial_consumption.py', 'c1da357f9438fcb59ac4eca68994287e6f273745'),
    ('core/migrations/0031_d1_registration_guard.py', '2d1c5b071cb58524179d8eb01739304440460b2d'),
    ('core/models/__init__.py', 'eef52c80f19533fb543e319e6633a67105b50e89'),
    ('core/models/ai_consent_receipt.py', 'ad4cf0a5fd6f35b954b7097c7f0e13f40b27e4b6'),
    ('core/models/ai_media_consent.py', 'c959ddfb38adb8c178669a306c314facb5cf54d0'),
    ('core/models/auth_abuse.py', '843cb109ec2b5acfda25e7d219a40c938fc78a19'),
    ('core/models/d1_account_birth.py', '4bf277eb5d0d1b16b25de9f16ca7c4c60473392f'),
    ('core/models/d1_provision.py', '656c91b4f9b9c3916f020374d890d1eafac3ddbd'),
    ('core/models/d1_session_challenge.py', '0171e9f93ece093a39ab6a210a4c5991ea757f04'),
    ('core/models/d1_vault_inventory.py', '52758b62fc636f7ee8f7407f795722ed85bc64b2'),
    ('core/models/d1_webauthn.py', 'ac9daa05192ef2aa57a3c8891eef48cf3cd5c9f4'),
    ('core/models/d2_notification.py', 'ab4e66aebea90aa8a029efe0f3be534f342994a0'),
    ('core/models/d3_feature_intent.py', '445ee1ae518e563a39e3619ed8c79a338c249d0c'),
    ('core/models/erasure_record.py', 'f4b2893cd8326244accfa0d36cfdaedb7a75b97c'),
    ('core/models/finops_budget.py', 'd59a2c21196f88596ac4281debe371c7c2968ff7'),
    ('core/models/finops_provider_guard.py', '272de3c946e2abcd1015d3a393ad37c9a80c0176'),
    ('core/models/finops_user_throttle.py', '7681537f28ac87ff10892480530e3085ef514df3'),
    ('core/models/locale.py', '445cc298ef3d948f6fcd00fe3f7fbcf018f27247'),
    ('core/models/patient_module.py', 'faddf09d73bb0bc0bb2a8da4b5ba7f775883cdeb'),
    ('core/models/patient.py', 'c972803e19d17a87f0999c5b14ebe5f597656cd0'),
    ('core/observability/__init__.py', 'e32f34352ce6354e4bca11ca74a52fc0d3b9ac9e'),
    ('core/observability/events.py', 'bcff69d9a707f09b83b4780ee5a0ea56059675e3'),
    ('core/observability/logging.py', '2c7aff73cc9114cbb8206b569223a106938fa453'),
    ('core/observability/retention_sql.py', 'dfe1d70f16d840c1b87e4eae906304cab4d11736'),
    ('diabetes/__init__.py', 'e69de29bb2d1d6434b8b29ae775ad8c2e48c5391'),
    ('diabetes/migrations/__init__.py', 'e69de29bb2d1d6434b8b29ae775ad8c2e48c5391'),
    ('diabetes/migrations/0001_initial.py', '070fe56fdbeee29b889edf0785f740fc288ff2c5'),
    ('diabetes/migrations/0002_patientprofile.py', 'd0625ddeaf67227e81e81bacb35c7476dc6ebd0c'),
    ('diabetes/migrations/0003_logentry_logged_at_logentry_meal_type_and_more.py', '98b5ba5c0b2fc01229d4f414a3b3dc672775db9f'),
    ('diabetes/migrations/0004_patientprofile_gender_alter_logentry_meal_type_and_more.py', 'c7f7e21ccf3453676c1b812890b3066ea3688540'),
    ('diabetes/migrations/0005_demofeedback.py', 'ceac9c7722141274161ce57a0eb923ba60d93d87'),
    ('diabetes/migrations/0006_logentry_fatigue_level_logentry_is_sick.py', '4ad64f2077f15e30e972039d6739d06b7c1de049'),
    ('diabetes/migrations/0007_amina_fields.py', '416e8daf7080f872e085aa7a68bf3f64597a1622'),
    ('diabetes/migrations/0008_logentry_meal_items_alter_logentry_meal_description.py', '692ca1263125d030ac4f0ba36618f92c644b7690'),
    ('diabetes/migrations/0009_alter_logentry_meal_type.py', '7c3b50ced4c04751635697081e8ac17c70659bef'),
    ('diabetes/migrations/0010_aichatmessage.py', 'ec3462307facf473516842d3f79eb11363b4a1cd'),
    ('diabetes/migrations/0011_iamina_memory_snapshot.py', '59e20e9762d149bc4007085cc0f0fcf1c83f6475'),
    ('diabetes/migrations/0012_rgpd_audit_consent.py', '6f368dfd2a5d7ae9eb92f4cf34cfc28f5ba6cb50'),
    ('diabetes/migrations/0013_default_language_ar_ma.py', '8be7d098a6b3e08737ec323ad239f6095079fb84'),
    ('diabetes/migrations/0014_remove_daily_wellness_blood_sugar_constraint.py', '1134853754101e1bfe1750261e61471a98be3223'),
    ('diabetes/migrations/0015_lab_report.py', '955055300217735404159278a7b5715bcc48304d'),
    ('diabetes/migrations/0016_add_deep_memory.py', 'c3bc5420bf6c8c05e7fe22389ff83c4c0ec6cdee'),
    ('diabetes/migrations/0017_patientprofile_to_extension.py', '1d58d45f8cbc5555cfcbf15cee6ff5d66e426ce1'),
    ('diabetes/migrations/0018_p0_auth_profile_nullable_facts.py', '40e6211d9ee4f1ab21a390b063c7ded7ec74585b'),
    ('diabetes/migrations/0019_reconcile_model_migration_state.py', '874fb9451a04be6b4726435622ec28bd0328e222'),
    ('diabetes/migrations/0020_logentry_glycemic_context.py', '01fde51ee56b51712bd75f3904b0c54a18bf6f0f'),
    ('diabetes/migrations/0021_logentry_meal_portions.py', '0be6fe1d309db69e33287324a35fbdee522cf46c'),
    ('diabetes/migrations/0022_context_unknown_defaults.py', '54b65a11226bb8e29368994272137b3da2ede492'),
    ('diabetes/migrations/0023_diabetesprofile_ramadan_period.py', '4e660f81018fa73553280b3a09b5cab9ce88a65b'),
    ('diabetes/migrations/0024_clinicalobservationstate.py', 'df512172a98b584c3b6ee103b5f07df3c952c38a'),
    ('diabetes/migrations/0025_proactiveinsightstate.py', '685f04970ac0f5f10c2ec21c637913332ec39e86'),
    ('diabetes/migrations/0026_companionreviewanchor_and_snapshot.py', '938c9cc898298b12995ea80efa8b6da810b2b031'),
    ('diabetes/migrations/0027_after_visit_continuity.py', '23a6b8e3b9930c8aff8a999db1d8a5066f319c1f'),
    ('diabetes/migrations/0028_cgmconnection_cgmreadingrecord.py', 'f70f673e8937086fa8dd298b7218e324f4d447a8'),
    ('diabetes/migrations/0029_labreport_extraction_provenance.py', '56e5329a598c2a37eb0c7f77669f6a370ccb416f'),
    ('diabetes/migrations/0030_labreport_source_sha256.py', 'd8354398399afccd7e21a15dbb957d7d95a37fff'),
    ('diabetes/migrations/0031_cgmsensorsession_cgmreadingrecord_session.py', 'bf59753e16a58335e4a66bd86bc904800a3c6cb3'),
    ('diabetes/migrations/0032_diabetesprofile_target_authority.py', 'b9553100dca7903aac542f194b03b804c6b4ee41'),
    ('diabetes/migrations/0033_logentry_meal_episode_id.py', '1b89d2095bb1d622ee5386c5c3add7174bfaa7b9'),
    ('diabetes/migrations/0034_diabetesprofile_declared_treatments_v1.py', 'e040a70c3d1f05b1b112e014a440ce63c4c7661f'),
    ('diabetes/migrations/0035_diabetesprofile_optional_type_codes.py', '08494789f0b7069e41fe40a46344c7c2e3af523b'),
    ('diabetes/models/__init__.py', 'f22a81cf2ad0fe1e86fd4dd91765ad518914918e'),
    ('diabetes/models/after_visit.py', '613f30df81ff73fea5bf5e8a05c1fb0c1117d677'),
    ('diabetes/models/audit.py', '34a05a07103a651a1a8689e90ffd1372d9ba3007'),
    ('diabetes/models/cgm.py', '9e489ba25f852ddba3d5af97cb8b33d227afcc5f'),
    ('diabetes/models/chat.py', '3675c393df2cbd5e581b714821affeec47a9aaa7'),
    ('diabetes/models/clinical_observation.py', '9f416db8cf199e93e8a2a4a556e81fdc671ea20e'),
    ('diabetes/models/companion_review.py', '8e299544be3ab2bd6271393fa6b79e574ee2a30a'),
    ('diabetes/models/entry.py', '06fa101a38a551e28a378c15acc4c69048ca25d4'),
    ('diabetes/models/feedback.py', '6b118d279bbab7d71016d08eb32dcca0eb909765'),
    ('diabetes/models/lab_report.py', '12caea1e2128a54289f6d2dda663b802702e48c8'),
    ('diabetes/models/memory.py', 'eeb0b7ff9142fa421f4fc92c6dee8fcf637947bb'),
    ('diabetes/models/patient.py', '6f3a09bb687c6aa106217ead44136cd14eae7b91'),
    ('diabetes/models/proactive_insight.py', '59242e1a35facf5fa09d6cae36b412783ebb275e'),
    ('diabetes/models/summary.py', '8806887b27d7da17fcca7d90d5a85848c121ed31'),
)
# Dedicated maintenance registry; never imports amina.settings or any web host.
APP_NAMES = ('django.contrib.auth', 'django.contrib.contenttypes',
             'django.contrib.sessions', 'django.contrib.messages',
             'django.contrib.staticfiles', 'corsheaders', 'core', 'ai', 'diabetes')


DEPENDENCIES = {'Django':'6.1.4','psycopg2-binary':'2.9.13',
                'django-cors-headers':'4.9.0','asgiref':'3.14.0',
                'sqlparse':'0.6.1','tzdata':'2026.6'}


def verify_manifest():
    for distribution, version in DEPENDENCIES.items():
        require(importlib.metadata.version(distribution) == version, 'DEPENDENCY_VERSION_MISMATCH')
    expected = {relative for relative, digest in SOURCE_MANIFEST}
    require(not any(entry.name.split('.', 1)[0] in {'models', 'migrations'}
                    for entry in (BACKEND / 'ai').iterdir()), 'UNEXPECTED_AI_MODEL_OR_MIGRATION_SOURCE')
    for app in ('core', 'diabetes'):
        for directory in ('models', 'migrations'):
            root = BACKEND / app / directory
            actual = {str(p.relative_to(BACKEND)) for p in root.rglob('*.py') if p.is_file()}
            required = {p for p in expected if p.startswith(app + '/' + directory + '/')}
            require(actual == required, 'SOURCE_MANIFEST_TREE_MISMATCH')
    for relative, digest in SOURCE_MANIFEST:
        path = BACKEND / relative
        require(path.is_file() and not path.is_symlink(), 'SOURCE_MANIFEST_PATH_INVALID')
        raw = path.read_bytes()
        actual = hashlib.sha1(b'blob ' + str(len(raw)).encode('ascii') + b'\0' + raw).hexdigest()
        require(actual == digest, 'SOURCE_MANIFEST_MISMATCH')
    migration=(BACKEND/'core/migrations/0030_d1_product_initial_consumption.py').read_bytes()
    require(len(migration)==6652 and hashlib.sha256(migration).hexdigest()==
            '725c5b7b5978f3b30a7e513c0889a66cf4b674a002436bf81e8fb6ea2ae7a34e',
            'R6_MIGRATION_BYTES_MISMATCH')
    migration=(BACKEND/'core/migrations/0031_d1_registration_guard.py').read_bytes()
    require(len(migration)==9712 and hashlib.sha256(migration).hexdigest()==
            '25be8df335f75ec82d66e4210ad66904466e07b7440f63654984df49c3daed85', 'R6_MIGRATION_BYTES_MISMATCH')


def registry(db):
    import django
    from django.conf import settings
    from django.apps import AppConfig, apps
    require(not settings.configured and not apps.ready, 'FRESH_MAINTENANCE_PROCESS_REQUIRED')
    # AppConfig instances are accepted by Django Apps.populate. Do not select
    # the product AppConfig subclasses that register clinical/web callbacks.
    configs = [AppConfig(name, import_module(name)) for name in APP_NAMES]
    for config in configs:
        if config.label in {'auth', 'contenttypes'}:
            config.default_auto_field = 'django.db.models.AutoField'
    settings.configure(
        SECRET_KEY='', DEBUG=False, INSTALLED_APPS=configs, MIDDLEWARE=[],
        AUTH_USER_MODEL='auth.User', DEFAULT_AUTO_FIELD='django.db.models.BigAutoField',
        USE_TZ=True, TIME_ZONE='Europe/Paris', LOGGING_CONFIG=None,
        DATABASES={'default': db},
    )
    django.setup()
    require({c.name for c in apps.get_app_configs()} == set(APP_NAMES)
            and all(type(c) is AppConfig for c in apps.get_app_configs()),
            'MAINTENANCE_APP_REGISTRY_MISMATCH')
    return settings


def backup_gate():
    gate = BACKUP_ATTESTATION
    require(isinstance(gate, dict) and set(gate) == {
            'project','parent','backup','backup_lsn','observed_parent_lsn',
            'backup_created_at','checked_at','expires_at','role_sha256',
            'target_sha256','no_compute','backup_ready','parent_ready',
            'operator_no_use','recovery_only','automatic_restore','wal_unattributed',
            'baseline','scope'}, 'BACKUP_ATTESTATION_REQUIRED')
    # Fresh historical recovery point after acquired 0030, not a full write freeze.
    # No automatic restore, or equivalence of subsequent WAL, is asserted.
    require(gate['project']=='square-sun-82359137' and
            gate['parent']=='br-fragrant-frost-b1lbdfzs' and
            re.fullmatch(r'br-[a-z0-9-]{8,80}',gate['backup']) and
            gate['backup'] not in {gate['parent'],'br-wild-snow-b1dydztq','br-rapid-dew-b1n21rg5','br-steep-mouse-b1j0nnkl'} and
            re.fullmatch(r'[0-9A-F]{1,8}/[0-9A-F]{1,8}',gate['backup_lsn']) and
            re.fullmatch(r'[0-9A-F]{1,8}/[0-9A-F]{1,8}',gate['observed_parent_lsn']) and
            gate['role_sha256']=='6f198191100386e1f0c093fc1c902c0520c6382059d75fb4743ec1ec75cc7842' and
            gate['target_sha256']==CANONICAL_TARGET_SHA256 and
            gate['baseline']==BASELINE and gate['scope']=='R6_0031_ONLY' and
            gate['no_compute'] is True and gate['backup_ready'] is True and
            gate['parent_ready'] is True and gate['operator_no_use'] is True and
            gate['recovery_only'] is True and gate['automatic_restore'] is False and
            gate['wal_unattributed'] is True, 'BACKUP_ATTESTATION_MISMATCH')
    created=datetime.fromisoformat(gate['backup_created_at'])
    checked=datetime.fromisoformat(gate['checked_at'])
    expires=datetime.fromisoformat(gate['expires_at'])
    now=datetime.now(timezone.utc)
    require(created.tzinfo is not None and checked.tzinfo is not None and expires.tzinfo is not None and
            datetime.fromisoformat('2026-12-31T07:43:40+00:00')<=created<=checked<=now<=expires and
            0<(expires-checked).total_seconds()<=1800,
            'BACKUP_ATTESTATION_EXPIRED')
    return gate


def raw_ledger(connection):
    from django.db.migrations.recorder import MigrationRecorder
    recorder=MigrationRecorder(connection)
    require(recorder.has_table(), 'MIGRATION_LEDGER_ABSENT')
    rows=Counter(recorder.migration_qs.values_list('app','name'))
    require(rows and all(count==1 for count in rows.values()), 'MIGRATION_LEDGER_DUPLICATE_OR_EMPTY')
    return rows


def exact_forward_plan(executor):
    target=[('core',TARGET)]
    plan=executor.migration_plan(target)
    require(not executor.loader.replacements and
            [(m.app_label,m.name,backwards) for m,backwards in plan] ==
            [('core',name,False) for name,_ in EXPECTED] and
            all(m.atomic and not m.replaces for m,_ in plan),
            'EXACT_FORWARD_PLAN_REQUIRED')
    return target,plan


def verify_result_catalog(connection,state,tables,index_names,functions,triggers,*,product=False):
    from django.db.models import CheckConstraint, UniqueConstraint
    model_names=('D2NotificationPreference','D2Notification','D2ProactiveEmissionReceipt',
                 'D3FeatureIntent','D1VaultInventory','D1SessionChallenge',
                 'D1WebAuthnCeremony','D1WebAuthnCredential','D1AccountBirth','D1ProvisionOperation')
    if product:
        model_names+=('D1ProductInitialConsumption',)
    models=[state.apps.get_model('core',name) for name in model_names]
    require(tuple(m._meta.db_table for m in models)==tables, 'FINAL_MODEL_TABLES_MISMATCH')
    expected_triggers={
        'core_d1_session_user_changed':('auth_user','core_d1_invalidate_session_user'),
        'core_d1_session_profile_changed':('core_basepatientprofile','core_d1_invalidate_session_profile'),
        'core_d1_wa_user_changed':('auth_user','core_d1_wa_invalidate_user'),
        'core_d1_wa_profile_changed':('core_basepatientprofile','core_d1_wa_invalidate_profile'),
        'core_d1_wa_credential_guard':('core_d1webauthncredential','core_d1_wa_guard_credential'),
        'core_d1_birth_user_insert':('auth_user','core_d1_birth_user_insert'),
        'core_d1_birth_user_update':('auth_user','core_d1_birth_user_update'),
        'core_d1_birth_profile_change':('core_basepatientprofile','core_d1_birth_profile_change'),
        'core_d1_birth_inventory_change':('core_d1vaultinventory','core_d1_birth_inventory_change'),
        'core_d1_birth_receipt_guard':('core_d1accountbirth','core_d1_birth_receipt_guard'),
        'core_d1_provision_birth_guard':('core_d1accountbirth','core_d1_provision_birth_guard'),
        'core_d1_provision_operation_guard':('core_d1provisionoperation','core_d1_provision_operation_guard'),
    }
    if product:
        expected_triggers['core_d1_product_initial_guard']=('core_d1productinitialconsumption','core_d1_product_initial_guard')
    require(set(expected_triggers)==set(triggers), 'FINAL_TRIGGER_SPEC_MISMATCH')
    with connection.cursor() as cur:
        cur.execute("""SELECT c.relname::text,c.relkind,c.relowner=current_user::regrole
                         FROM pg_catalog.pg_class c
                         JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                        WHERE n.nspname='public' AND c.relname::text=ANY(%s)""", [list(tables)])
        require(Counter(cur.fetchall())==Counter((table,'r',True) for table in tables), 'FINAL_TABLE_CATALOG_MISMATCH')
        cur.execute("""SELECT p.proname::text,p.pronargs,p.prorettype='pg_catalog.trigger'::regtype,
                              p.proowner=current_user::regrole,p.prosecdef,l.lanname::text,p.proconfig
                         FROM pg_catalog.pg_proc p
                         JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                         JOIN pg_catalog.pg_language l ON l.oid=p.prolang
                        WHERE n.nspname='public' AND p.proname::text=ANY(%s)""", [list(functions)])
        rows=cur.fetchall()
        require(Counter(r[0] for r in rows)==Counter(functions) and
                all(r[1:6]==(0,True,True,False,'plpgsql') and r[6] and
                    len(r[6])==1 and r[6][0].startswith('search_path=') for r in rows),
                'FINAL_FUNCTION_CATALOG_MISMATCH')
        cur.execute("""SELECT t.tgname::text,c.relname::text,p.proname::text,t.tgenabled,t.tgisinternal,
                              pn.nspname::text
                         FROM pg_catalog.pg_trigger t
                         JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
                         JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                         JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
                         JOIN pg_catalog.pg_namespace pn ON pn.oid=p.pronamespace
                        WHERE n.nspname='public' AND t.tgname::text=ANY(%s)""", [list(triggers)])
        rows=cur.fetchall()
        require(Counter(r[0] for r in rows)==Counter(triggers) and
                all(r[1:]==(*expected_triggers[r[0]],'O',False,'public') for r in rows),
                'FINAL_TRIGGER_CATALOG_MISMATCH')
        checked_indexes=set()
        for model in models:
            table=model._meta.db_table
            fields=list(model._meta.local_concrete_fields)
            actual=connection.introspection.get_table_description(cur,table)
            require({f.name for f in actual}=={f.column for f in fields}, 'FINAL_COLUMN_SET_MISMATCH')
            constraints=connection.introspection.get_constraints(cur,table)
            def has(columns,key,value=True):
                return any(list(spec['columns'])==list(columns) and spec.get(key)==value for spec in constraints.values())
            for field in fields:
                if field.primary_key:
                    require(has([field.column],'primary_key'), 'FINAL_PRIMARY_KEY_MISMATCH')
                elif field.unique:
                    require(has([field.column],'unique'), 'FINAL_UNIQUE_FIELD_MISMATCH')
                if field.is_relation and getattr(field,'db_constraint',False):
                    target=field.target_field
                    require(has([field.column],'foreign_key',(target.model._meta.db_table,target.column)), 'FINAL_FOREIGN_KEY_MISMATCH')
            for item in model._meta.constraints:
                spec=constraints.get(item.name)
                require(spec is not None, 'FINAL_NAMED_CONSTRAINT_MISSING')
                if isinstance(item,CheckConstraint):
                    require(spec.get('check') is True, 'FINAL_CHECK_CONSTRAINT_MISMATCH')
                elif isinstance(item,UniqueConstraint):
                    require(spec.get('unique') is True, 'FINAL_UNIQUE_CONSTRAINT_MISMATCH')
                else:
                    require(False, 'FINAL_UNKNOWN_CONSTRAINT')
            for item in model._meta.indexes:
                require(item.name in constraints and constraints[item.name].get('index') is True,
                        'FINAL_NAMED_INDEX_MISSING')
            checked_indexes.update(constraints)
        require(set(index_names)<=checked_indexes, 'FINAL_EXPECTED_INDEX_MISSING')


def verify_ceremony_constraint(connection,*,product):
    with connection.cursor() as cur:
        cur.execute("""SELECT pg_catalog.pg_get_constraintdef(k.oid), k.convalidated
                         FROM pg_catalog.pg_constraint k
                         JOIN pg_catalog.pg_class c ON c.oid=k.conrelid
                         JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                        WHERE n.nspname='public' AND c.relname='core_d1webauthnceremony'
                          AND k.conname='d1_wa_ceremony_purpose_valid' AND k.contype='c'""")
        required=PURPOSE_AFTER if product else PURPOSE_BEFORE
        require(cur.fetchall()==[(required,True)], 'CEREMONY_PURPOSE_CONSTRAINT_MISMATCH')


def verify_product_guard(connection):
    # Exact migration source supplies the guard body, with quote_name on the six
    # historical table identifiers. Compare catalog metadata, never patient rows.
    expected_types={'id':'bigint','owner_id':'integer','operation_id':'character varying(64)',
                    'ceremony_id':'character varying(64)','session_digest':'character varying(64)',
                    'credential_digest':'character varying(64)','birth_nonce':'character varying(64)',
                    'profile_anchor':'bigint','origin':'character varying(255)','consumed_at':'timestamp with time zone'}
    named_checks=('d1_product_initial_profile_positive','d1_product_initial_operation_id_valid',
                  'd1_product_initial_ceremony_id_valid','d1_product_initial_session_digest_valid',
                  'd1_product_initial_credential_digest_valid','d1_product_initial_birth_nonce_valid')
    with connection.cursor() as cur:
        cur.execute("""SELECT a.attname::text,pg_catalog.format_type(a.atttypid,a.atttypmod),a.attnotnull
                         FROM pg_catalog.pg_attribute a
                         JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
                         JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                        WHERE n.nspname='public' AND c.relname=%s AND a.attnum>0 AND NOT a.attisdropped""",
                    [PRODUCT_TABLE])
        require(Counter(cur.fetchall())==Counter((name,kind,True) for name,kind in expected_types.items()),
                'PRODUCT_COLUMN_TYPES_MISMATCH')
        cur.execute("""SELECT k.conname::text,k.contype,k.convalidated
                         FROM pg_catalog.pg_constraint k
                         JOIN pg_catalog.pg_class c ON c.oid=k.conrelid
                         JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                        WHERE n.nspname='public' AND c.relname=%s AND k.conname::text=ANY(%s)""",
                    [PRODUCT_TABLE,list(named_checks)])
        require(Counter(cur.fetchall())==Counter((name,'c',True) for name in named_checks),
                'PRODUCT_CHECK_VALIDATION_MISMATCH')
        cur.execute("""SELECT p.prosrc,t.tgtype,t.tgenabled,t.tgisinternal
                         FROM pg_catalog.pg_trigger t
                         JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
                         JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                         JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
                         JOIN pg_catalog.pg_namespace pn ON pn.oid=p.pronamespace
                        WHERE n.nspname='public' AND c.relname=%s AND t.tgname=%s
                          AND pn.nspname='public' AND p.proname=%s""",
                    [PRODUCT_TABLE,PRODUCT_GUARD,PRODUCT_GUARD])
        rows=cur.fetchall()
        require(len(rows)==1 and rows[0][1:]==(23,'O',False) and
                hashlib.sha256(rows[0][0].encode('utf-8')).hexdigest()==
                'af462357c42e3b2fe3e7cc1e0cee1589939c634bc218329a6ca21df1dd9982ac',
                'PRODUCT_GUARD_BODY_OR_TRIGGER_MISMATCH')



def verify_registrar_dormant(connection, *, installed):
    # Only metadata. Expected PUBLIC defaults documented at creation; they
    # do not authorize login, table access, SET ROLE or clinical use.
    role = 'iamina_d1_registrar_v1'
    oid = 212992
    with connection.cursor() as cur:
        cur.execute("""SELECT oid,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,
                              rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil,rolconfig IS NULL
                         FROM pg_catalog.pg_roles WHERE rolname=%s""", [role])
        require(cur.fetchall()==[(oid,False,False,False,False,False,False,False,-1,None,True)],
                'REGISTRAR_DORMANT_ROLE_MISMATCH')
        cur.execute("""SELECT a.roleid,a.member,a.grantor,a.admin_option,a.inherit_option,a.set_option,
                              m.rolname,g.rolname,g.rolsuper
                         FROM pg_catalog.pg_auth_members a
                         JOIN pg_catalog.pg_roles m ON m.oid=a.member
                         JOIN pg_catalog.pg_roles g ON g.oid=a.grantor
                        WHERE a.roleid=%s OR a.member=%s""", [oid,oid])
        require(cur.fetchall()==[(oid,16390,10,True,False,False,'neondb_owner','cloud_admin',True)],
                'REGISTRAR_DORMANT_MEMBERSHIP_MISMATCH')
        cur.execute("""SELECT count(*) FROM pg_catalog.pg_shdepend
                        WHERE refclassid='pg_catalog.pg_authid'::regclass AND refobjid=%s""", [oid])
        require(cur.fetchone()==(0,), 'REGISTRAR_DORMANT_OWNERSHIP_OR_ACL_MISMATCH')
        cur.execute("""SELECT (SELECT count(*) FROM pg_catalog.pg_class WHERE relowner=%s),
                              (SELECT count(*) FROM pg_catalog.pg_namespace WHERE nspowner=%s),
                              (SELECT count(*) FROM pg_catalog.pg_proc WHERE proowner=%s),
                              (SELECT count(*) FROM pg_catalog.pg_database WHERE datdba=%s),
                              (SELECT count(*) FROM pg_catalog.pg_default_acl WHERE defaclrole=%s),
                              (SELECT count(*) FROM pg_catalog.pg_db_role_setting WHERE setrole=%s)""", [oid]*6)
        require(cur.fetchone()==(0,0,0,0,0,0), 'REGISTRAR_DORMANT_OWNERSHIP_OR_ACL_MISMATCH')
        cur.execute("""SELECT pg_catalog.has_database_privilege(%s,d.oid,'CONNECT'),
                              pg_catalog.has_database_privilege(%s,d.oid,'TEMPORARY'),
                              pg_catalog.has_database_privilege(%s,d.oid,'CREATE'),
                              EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(d.datacl,pg_catalog.acldefault('d',d.datdba))) a WHERE a.grantee=%s),
                              ARRAY(SELECT a.privilege_type FROM pg_catalog.aclexplode(COALESCE(d.datacl,pg_catalog.acldefault('d',d.datdba))) a WHERE a.grantee=0 ORDER BY a.privilege_type)
                         FROM pg_catalog.pg_database d WHERE datname=pg_catalog.current_database()""", [role,role,role,oid])
        require(cur.fetchall()==[(True,True,False,False,['CONNECT','TEMPORARY'])],
                'REGISTRAR_DORMANT_PUBLIC_ACL_MISMATCH')
        cur.execute("""SELECT n.nspname,pg_catalog.has_schema_privilege(%s,n.oid,'USAGE'),
                              pg_catalog.has_schema_privilege(%s,n.oid,'CREATE'),
                              EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) a WHERE a.grantee=%s),
                              ARRAY(SELECT a.privilege_type FROM pg_catalog.aclexplode(COALESCE(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) a WHERE a.grantee=0 ORDER BY a.privilege_type)
                         FROM pg_catalog.pg_namespace n WHERE n.nspname NOT LIKE 'pg_%%' AND n.nspname<>'information_schema'
                         ORDER BY n.nspname""", [role,role,oid])
        require(cur.fetchall()==[('e16_source',False,False,False,[]),('public',True,False,False,['USAGE'])],
                'REGISTRAR_DORMANT_PUBLIC_ACL_MISMATCH')
        cur.execute("""SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                        WHERE n.nspname NOT LIKE 'pg_%%' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f','S')
                          AND (CASE WHEN c.relkind='S' THEN pg_catalog.has_sequence_privilege(%s,c.oid,'USAGE,SELECT,UPDATE')
                                    ELSE pg_catalog.has_table_privilege(%s,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') END
                               OR EXISTS(SELECT 1 FROM pg_catalog.aclexplode(c.relacl) a WHERE a.grantee IN (0,%s)))""", [role,role,oid])
        require(cur.fetchone()==(0,), 'REGISTRAR_DORMANT_RELATION_ACL_MISMATCH')
        cur.execute("""SELECT count(*) FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
                         JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                        WHERE n.nspname NOT LIKE 'pg_%%' AND n.nspname<>'information_schema'
                          AND c.relkind IN ('r','p','v','m','f') AND a.attnum>0 AND NOT a.attisdropped
                          AND (pg_catalog.has_column_privilege(%s,c.oid,a.attnum,'SELECT,INSERT,UPDATE,REFERENCES')
                               OR EXISTS(SELECT 1 FROM pg_catalog.aclexplode(a.attacl) x WHERE x.grantee IN (0,%s)))""", [role,oid])
        require(cur.fetchone()==(0,), 'REGISTRAR_DORMANT_RELATION_ACL_MISMATCH')
        cur.execute("""SELECT n.nspname,count(*),
                              count(*) FILTER(WHERE pg_catalog.has_function_privilege(%s,p.oid,'EXECUTE')),
                              count(*) FILTER(WHERE p.prosecdef AND pg_catalog.has_function_privilege(%s,p.oid,'EXECUTE')),
                              count(*) FILTER(WHERE EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a WHERE a.grantee=%s)),
                              count(*) FILTER(WHERE EXISTS(SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE'))
                         FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                        WHERE n.nspname NOT LIKE 'pg_%%' AND n.nspname<>'information_schema'
                        GROUP BY n.nspname ORDER BY n.nspname""", [role,role,oid])
        n = 16 if installed else 13
        require(cur.fetchall()==[('e16_source',1,0,0,0,0),('public',n,n,0,0,n)],
                'REGISTRAR_DORMANT_PUBLIC_ACL_MISMATCH')


def verify_registrar_guards(connection):
    # Compare exact function bodies and trigger topology; no patient reads.
    with connection.cursor() as cur:
        cur.execute("""SELECT p.proname,p.prosrc,p.pronargs,p.prorettype='pg_catalog.trigger'::regtype,
                              p.proowner=current_user::regrole,p.prosecdef,l.lanname,p.proconfig
                         FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                         JOIN pg_catalog.pg_language l ON l.oid=p.prolang
                        WHERE n.nspname='public' AND p.proname::text=ANY(%s)""", [list(REGISTRAR_GUARDS)])
        rows=cur.fetchall()
        require(Counter(r[0] for r in rows)==Counter(tuple(REGISTRAR_GUARDS)) and
                all(r[2:]==(0,True,True,False,'plpgsql',['search_path=pg_catalog']) and
                    hashlib.sha256(r[1].encode('utf-8')).hexdigest()==REGISTRAR_GUARDS[r[0]][4] for r in rows),
                'REGISTRAR_GUARD_BODY_MISMATCH')
        cur.execute("""SELECT t.tgname,c.relname,p.proname,pn.nspname,t.tgtype,t.tgenabled,
                              t.tgisinternal,t.tgdeferrable,t.tginitdeferred,t.tgnargs,t.tgattr::text,
                              pg_catalog.pg_get_expr(t.tgqual,t.tgrelid)
                         FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
                         JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                         JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
                         JOIN pg_catalog.pg_namespace pn ON pn.oid=p.pronamespace
                        WHERE n.nspname='public' AND t.tgname::text=ANY(%s)""", [list(REGISTRAR_GUARDS)])
        rows=cur.fetchall()
        require(Counter(r[0] for r in rows)==Counter(tuple(REGISTRAR_GUARDS)), 'REGISTRAR_GUARD_TRIGGER_MISMATCH')
        for name, table, proc, schema, kind, enabled, internal, deferred, initially, nargs, attrs, condition in rows:
            spec=REGISTRAR_GUARDS[name]
            require((table,proc,schema,kind,enabled,internal,deferred,initially,nargs,attrs)==
                    (spec[0],name,'public',spec[1],'O',False,spec[2],spec[3],0,''),
                    'REGISTRAR_GUARD_TRIGGER_MISMATCH')
            if not deferred:
                require(condition is None,'REGISTRAR_GUARD_TRIGGER_MISMATCH')
            else:
                # Deparser introduces redundant parentheses and implicit name/text
                # casts. This predicate is exclusively an ordered OR of four
                # identity checks; reject every other token or connective.
                require(isinstance(condition,str),'REGISTRAR_GUARD_TRIGGER_MISMATCH')
                normalized=re.sub(r'[\s()]','',condition.lower()).replace('pg_catalog.','')
                normalized=normalized.replace('::name','').replace('::text','').replace("'212992'::oid",'212992::oid')
                expected=("current_user='iamina_d1_registrar_v1'orsession_user='iamina_d1_registrar_v1'"
                          "orto_regrolequote_identcurrent_user::oid=212992::oid"
                          "orto_regrolequote_identsession_user::oid=212992::oid")
                require(normalized==expected,'REGISTRAR_GUARD_TRIGGER_MISMATCH')


def observe_client_count(row):
    # Bounded metadata sample only. Any positive valid count is observational,
    # not evidence of a conflicting write and never a refusal on its own.
    require(type(row) is tuple and len(row)==1 and type(row[0]) is int and
            0<=row[0]<=100000, 'CLIENT_SAMPLE_INVALID')
    return row[0]>0


def conflict_category(exc, stage):
    # Classify only actual driver SQLSTATE categories; no raw exception text.
    if stage not in {'apply_locks','baseline_schema_reconciliation','apply_execution','apply_reconciliation',
                     'apply_schema_reconciliation','apply_recheck','transaction_exit'}:
        return None
    try:
        from psycopg2 import Error as DriverError
    except Exception:
        return None
    known={'55P03':'SQLSTATE_LOCK_NOT_AVAILABLE',
           '40P01':'SQLSTATE_DEADLOCK',
           '40001':'SQLSTATE_SERIALIZATION_FAILURE',
           '57014':'SQLSTATE_QUERY_CANCELED_OR_STATEMENT_TIMEOUT'}
    codes=set()
    current=exc
    for _ in range(3):
        if current is None:
            break
        code=getattr(current,'pgcode',None) if isinstance(current,DriverError) else None
        if isinstance(code,str) and code in known:
            codes.add(code)
        current=getattr(current,'__cause__',None)
    return known[next(iter(codes))] if len(codes)==1 else None


def transaction_state_ok(connection, *, committed):
    # No implicit reconnect and no successful normal exit after a rollback-only state.
    return (connection.connection is not None and connection.connection.closed==0 and
            not connection.needs_rollback and not connection.closed_in_transaction and
            connection.in_atomic_block is (not committed) and
            connection.get_autocommit() is committed)


def main():
    global STAGE
    require(len(sys.argv) == 2 and sys.argv[1] in {'registry-only', 'apply-only'}, 'EXPLICIT_MODE_REQUIRED')
    require(not any(k in os.environ for k in ('DJANGO_SETTINGS_MODULE', 'VERCEL_ENV', 'SECRET_KEY',
            'DATABASE_URL', 'IAMINA_ENV', 'IAMINA_D1_HTTP_MODE')), 'PRODUCT_ENVIRONMENT_FORBIDDEN')
    sys.path.insert(0, str(BACKEND))
    if sys.argv[1] == 'apply-only':
        deps = BACKEND / '.vercel_python_packages'
        require(Path.cwd().resolve() == BACKEND and deps.is_dir()
                and not deps.is_symlink() and deps.resolve().parent == BACKEND,
                'PROVIDER_DEPENDENCY_DIR_UNVERIFIED')
        sys.path.insert(1, str(deps))
    verify_manifest()
    STAGE = 'maintenance_registry'
    if sys.argv[1] == 'registry-only':
        require('D1_MAINTENANCE_DATABASE_URL' not in os.environ, 'CREDENTIALS_FORBIDDEN_FOR_REGISTRY_CHECK')
        registry({'ENGINE': 'django.db.backends.dummy'})
        from django.db.migrations.loader import MigrationLoader
        from django.db import connections
        loader = MigrationLoader(None)
        for name, _ in EXPECTED:
            require(('core', name) in loader.graph.nodes, 'MIGRATION_GRAPH_NODE_MISSING')
        require(connections['default'].connection is None, 'UNEXPECTED_REGISTRY_CONNECTION')
        print('D1_MAINTENANCE_REGISTRY_ONLY loaded=true graph=true database=false web=false')
        return

    # The attestation is non-secret, source-pinned, and checked before any connection.
    STAGE = 'backup_attestation'
    gate=backup_gate()
    # Only a genuinely authorized maintainer injects these through its secure
    # environment. The role fingerprint is independently approved metadata.
    STAGE = 'maintenance_input'
    require(not any(k.startswith('PG') or k in {'SSL_CERT_FILE','SSL_CERT_DIR','OPENSSL_CONF'}
                    for k in os.environ), 'UNREVIEWED_CONNECTION_OVERRIDE')
    uri = os.environ.get('D1_MAINTENANCE_DATABASE_URL', '')
    role_sha = '6f198191100386e1f0c093fc1c902c0520c6382059d75fb4743ec1ec75cc7842'
    require(bool(uri), 'SECURE_MAINTENANCE_INJECTION_REQUIRED')
    from psycopg2.extensions import parse_dsn, libpq_version
    require(libpq_version() >= 160000 and sys.platform.startswith('linux'), 'VERIFIED_SYSTEM_TRUST_CLIENT_REQUIRED')
    parsed = parse_dsn(uri)
    require(set(parsed) <= {'host','port','dbname','user','password','sslmode','channel_binding'},
            'UNREVIEWED_DIRECT_DSN_OPTIONS')
    supplied_host = parsed.get('host', '').lower()
    expected_host = supplied_host.replace('-pooler.c-', '.c-', 1)
    expected_name = parsed.get('dbname', '')
    original_user = parsed.get('user', '')
    require(expected_name == 'neondb' and '-pooler' not in expected_host
            and expected_host.count('.c-') == 1
            and supplied_host in {expected_host, expected_host.replace('.c-', '-pooler.c-', 1)}
            and hashlib.sha256((expected_host + '\n' + expected_name).encode()).hexdigest() == CANONICAL_TARGET_SHA256,
            'CANONICAL_TARGET_MISMATCH')
    require(bool(original_user) and bool(parsed.get('password'))
            and hashlib.sha256(original_user.encode()).hexdigest() == role_sha,
            'APPROVED_ROLE_MISMATCH')
    require(parsed.get('port', '5432') == '5432'
            and parsed.get('sslmode') in {'require','verify-ca','verify-full'},
            'DIRECT_TLS_INPUT_REQUIRED')
    require(parsed.get('channel_binding', 'require') == 'require', 'CHANNEL_BINDING_REQUIRED')
    # Explicit initial trust chosen by the owner only for this maintenance build.
    # No fallback or substitution of any root supplied in DSN/environment.
    ca_bundle = Path(__file__).with_name('cacert-2026-12-03.pem')
    require(ca_bundle.is_file() and not ca_bundle.is_symlink()
            and ca_bundle.resolve().parent == Path(__file__).resolve().parent,
            'CA_BUNDLE_PATH_UNVERIFIED')
    ca_bytes = ca_bundle.read_bytes()
    require(len(ca_bytes) == 189475 and hashlib.sha256(ca_bytes).hexdigest() ==
            'e356a5219f234da64b8589947e3a6f1ed9fc0906358c8d354d804bf3c0ff2f12'
            and ca_bytes.count(b'-----BEGIN CERTIFICATE-----') == 113
            and ca_bytes.count(b'-----END CERTIFICATE-----') == 113
            and ca_bytes.count(b'-----BEGIN ') == 113 and ca_bytes.count(b'-----END ') == 113,
            'CA_BUNDLE_UNVERIFIED')
    db = {'ENGINE':'django.db.backends.postgresql', 'HOST':expected_host, 'PORT':'5432',
          'NAME': expected_name, 'USER': original_user, 'PASSWORD':parsed['password'],
          'OPTIONS': {'sslmode':'verify-full','sslrootcert':str(ca_bundle),'channel_binding':'require',
                      'options':'-c default_transaction_read_only=on -c statement_timeout=15000 -c lock_timeout=2000'},
          'CONN_MAX_AGE':0}
    del uri, parsed
    registry(db)
    from django.db import connections, transaction
    from django.db.backends.postgresql.base import Database
    require(Database.__name__ == 'psycopg2', 'UNREVIEWED_POSTGRES_DRIVER')
    connection = connections['default']
    require(connection.connection is None, 'UNEXPECTED_IMPORT_CONNECTION')
    STAGE = 'transaction_entry'
    require(connection.features.can_rollback_ddl, 'TRANSACTIONAL_DDL_REQUIRED')
    client_samples=[]
    with transaction.atomic(using='default', durable=True):
        STAGE = 'apply_snapshot'
        with connection.cursor() as cur:
            # Session default remains read-only; the sole outer transaction is explicitly write.
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ WRITE')
            cur.execute('SHOW transaction_read_only')
            require(cur.fetchone()[0] == 'off' and connection.in_atomic_block and not connection.get_autocommit(),
                    'ATOMIC_WRITE_NOT_ENFORCED')
            cur.execute('SHOW default_transaction_read_only')
            require(cur.fetchone()[0]=='on', 'SESSION_DEFAULT_READ_ONLY_LOST')
            cur.execute('SHOW transaction_isolation')
            require(cur.fetchone()[0] == 'repeatable read', 'COHERENT_SNAPSHOT_NOT_ENFORCED')
            STAGE = 'driver_identity'
            driver_parameters = connection.connection.get_dsn_parameters()
            require(driver_parameters.get('host', '').lower() == expected_host
                    and driver_parameters.get('port') == '5432'
                    and driver_parameters.get('dbname') == expected_name
                    and driver_parameters.get('user') == original_user
                    and driver_parameters.get('sslmode') == 'verify-full'
                    and bool(connection.connection.info.ssl_in_use), 'DIRECT_TLS_IDENTITY_NOT_VERIFIED')
            require(driver_parameters.get('sslrootcert') == str(ca_bundle) and
                    driver_parameters.get('channel_binding') == 'require', 'STRICT_TLS_OPTIONS_NOT_IN_USE')
            # Acquire only exact prescribed locks before the first transactional metadata read.
            STAGE = 'apply_locks'
            cur.execute('LOCK TABLE public.django_migrations IN SHARE ROW EXCLUSIVE MODE')
            cur.execute('LOCK TABLE public.auth_user, public.core_basepatientprofile, public.core_d1accountbirth, public.core_d1provisionoperation, public.core_d1webauthncredential, public.core_d1vaultinventory, public.core_d1webauthnceremony IN SHARE ROW EXCLUSIVE MODE')
            STAGE = 'backup_point'
            gate=backup_gate()
            # Confirm the live primary only. The approved backup is a historical
            # recovery option; do not compare it to or infer coverage of later WAL.
            cur.execute('SELECT pg_catalog.pg_current_wal_lsn() IS NOT NULL, NOT pg_catalog.pg_is_in_recovery()')
            require(cur.fetchone()==(True,True), 'PRIMARY_STATE_UNVERIFIED')
            cur.execute('SELECT pg_catalog.pg_stat_clear_snapshot()')
            cur.execute("""SELECT count(*) FROM pg_catalog.pg_stat_activity
                             WHERE datname=pg_catalog.current_database() AND backend_type='client backend'
                               AND pid<>pg_catalog.pg_backend_pid()""")
            client_samples.append(observe_client_count(cur.fetchone()))
            STAGE = 'role_metadata'
            cur.execute('SELECT current_user, session_user')
            require(tuple(cur.fetchone()) == (original_user, original_user), 'ROLE_CHANGED')
            cur.execute("""SELECT pg_catalog.current_database(), pg_catalog.current_schema(), pg_catalog.current_schemas(true),
                                  pg_catalog.current_setting('server_version_num')::integer,
                                  pg_catalog.current_setting('default_tablespace'),
                                  pg_catalog.has_schema_privilege(current_user, 'public', 'USAGE'),
                                  pg_catalog.has_schema_privilege(current_user, 'public', 'CREATE'),
                                  pg_catalog.has_language_privilege(current_user, 'plpgsql', 'USAGE')""")
            dbname, schema, path, version, tablespace, usage, create, plpgsql = cur.fetchone()
            require(dbname == expected_name and schema == 'public'
                    and list(path) == ['pg_catalog', 'public'] and 160000 <= version < 170000
                    and tablespace in ('', 'pg_default'), 'TARGET_SCHEMA_CONTEXT_UNVERIFIED')
            require(usage and create and plpgsql, 'SCHEMA_OR_LANGUAGE_PRIVILEGE_MISSING')
            cur.execute("""SELECT t.spcname::text FROM pg_catalog.pg_database d
                             JOIN pg_catalog.pg_tablespace t ON t.oid=d.dattablespace
                            WHERE d.datname=pg_catalog.current_database()""")
            require(cur.fetchall() == [('pg_default',)], 'DATABASE_TABLESPACE_UNVERIFIED')

            # Existing objects only. Restrict catalogs by exact public schema and names.
            STAGE = 'relation_metadata'
            names = ('auth_user', 'core_basepatientprofile', 'django_migrations')
            cur.execute("""SELECT c.relname::text, c.oid, c.relkind, c.relrowsecurity, c.relforcerowsecurity
                             FROM pg_catalog.pg_class c
                             JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                            WHERE n.nspname='public' AND c.relname::text=ANY(%s)""", [list(names)])
            rels = {name:(oid, kind, rls or force_rls) for name, oid, kind, rls, force_rls in cur.fetchall()}
            require(set(rels) == set(names) and all(v[1] == 'r' for v in rels.values())
                    and not rels['django_migrations'][2], 'EXISTING_RELATION_SHAPE_UNVERIFIED')
            user, profile, ledger = (rels[n][0] for n in names)
            cur.execute("""SELECT a.attrelid, a.attname::text, a.attnum, t.typname::text
                             FROM pg_catalog.pg_attribute a
                             JOIN pg_catalog.pg_type t ON t.oid=a.atttypid
                            WHERE a.attrelid=ANY(%s::oid[]) AND a.attnum>0 AND NOT a.attisdropped""",
                        [[user, profile, ledger]])
            cols = {(oid, name):(number, typ) for oid, name, number, typ in cur.fetchall()}
            needed = {user:{'id':('int4',), 'password':('varchar',), 'email':('varchar',),
                            'username':('varchar',), 'is_active':('bool',), 'is_staff':('bool',),
                            'is_superuser':('bool',)},
                      profile:{'id':('int8',), 'patient_id':('int4',), 'firebase_uid':('varchar',),
                               'auth_token_version':('int4',)},
                      ledger:{'id':('int4','int8'), 'app':('varchar',), 'name':('varchar',),
                              'applied':('timestamptz',)}}
            require(all((oid, name) in cols and cols[oid, name][1] in allowed
                        for oid, fields in needed.items() for name, allowed in fields.items()),
                    'EXISTING_COLUMN_SHAPE_UNVERIFIED')
            cur.execute("""SELECT conrelid, contype, conkey, confrelid, confkey, convalidated
                             FROM pg_catalog.pg_constraint
                            WHERE conrelid=ANY(%s::oid[]) AND contype IN ('p','u','f')""",
                        [[user, profile, ledger]])
            constraints = cur.fetchall()
            for oid in (user, profile, ledger):
                require(any(rel==oid and typ=='p' and list(keys)==[cols[oid,'id'][0]]
                            and valid for rel,typ,keys,_,_,valid in constraints), 'PRIMARY_KEY_UNVERIFIED')
            require(any(rel==profile and typ=='u' and list(keys)==[cols[profile,'patient_id'][0]]
                        and valid for rel,typ,keys,_,_,valid in constraints), 'PROFILE_UNIQUE_LINK_UNVERIFIED')
            require(any(rel==profile and typ=='f' and list(keys)==[cols[profile,'patient_id'][0]]
                        and foreign==user and list(fkeys)==[cols[user,'id'][0]]
                        and valid for rel,typ,keys,foreign,fkeys,valid in constraints), 'PROFILE_FOREIGN_KEY_UNVERIFIED')

            # Existing exact privilege and collision prerequisites remain mandatory.
            STAGE = 'ddl_privilege_metadata'
            for oid in (user, profile):
                cur.execute("""SELECT pg_catalog.has_table_privilege(current_user,%s::oid,'TRIGGER'),
                                      pg_catalog.has_table_privilege(current_user,%s::oid,'UPDATE')
                                      OR pg_catalog.has_table_privilege(current_user,%s::oid,'DELETE')
                                      OR pg_catalog.has_table_privilege(current_user,%s::oid,'TRUNCATE')""",
                            [oid,oid,oid,oid])
                trigger, lock = cur.fetchone()
                require(trigger and lock, 'EXISTING_TRIGGER_OR_LOCK_PRIVILEGE_MISSING')
            cur.execute("SELECT pg_catalog.has_column_privilege(current_user,%s::oid,'id','REFERENCES')", [user])
            require(cur.fetchone()[0], 'AUTH_USER_REFERENCE_PRIVILEGE_MISSING')
            cur.execute("""SELECT pg_catalog.has_table_privilege(current_user,%s::oid,'SELECT'),
                                  pg_catalog.has_table_privilege(current_user,%s::oid,'INSERT'),
                                  pg_catalog.pg_get_serial_sequence('public.django_migrations','id')""", [ledger,ledger])
            can_select, can_insert, sequence = cur.fetchone()
            require(can_select and can_insert and bool(sequence), 'LEDGER_INSERT_PRIVILEGE_UNVERIFIED')
            cur.execute("""SELECT pg_catalog.has_sequence_privilege(current_user,%s,'USAGE')
                                  OR pg_catalog.has_sequence_privilege(current_user,%s,'UPDATE')""", [sequence,sequence])
            require(cur.fetchone()[0], 'LEDGER_SEQUENCE_PRIVILEGE_MISSING')

            # Fail closed on conflicting future relation/index/function/trigger names.
            STAGE = 'collision_metadata'
            tables = ('core_d2notificationpreference','core_d2notification','core_d2proactiveemissionreceipt',
                      'core_d3featureintent','core_d1vaultinventory','core_d1sessionchallenge',
                      'core_d1webauthnceremony','core_d1webauthncredential','core_d1accountbirth','core_d1provisionoperation')
            index_names = ('core_d2_notice_owner_active','core_d2_notice_event_key_unique',
                           'core_d2_proactive_recent','core_d2_proactive_receipt_unique','core_d3_intent_owner_feature')
            functions = ('core_d1_invalidate_session_user','core_d1_invalidate_session_profile',
                         'core_d1_wa_invalidate_user','core_d1_wa_invalidate_profile','core_d1_wa_guard_credential',
                         'core_d1_birth_user_insert','core_d1_birth_user_update','core_d1_birth_profile_change',
                         'core_d1_birth_inventory_change','core_d1_birth_receipt_guard',
                         'core_d1_provision_birth_guard','core_d1_provision_operation_guard')
            triggers = ('core_d1_session_user_changed','core_d1_session_profile_changed',
                        'core_d1_wa_user_changed','core_d1_wa_profile_changed','core_d1_wa_credential_guard',
                        'core_d1_birth_user_insert','core_d1_birth_user_update','core_d1_birth_profile_change',
                        'core_d1_birth_inventory_change','core_d1_birth_receipt_guard',
                        'core_d1_provision_birth_guard','core_d1_provision_operation_guard')
            cur.execute("""SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_class c
                             JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                            WHERE n.nspname='public' AND
                                  (c.relname::text=ANY(%s) OR EXISTS(
                                      SELECT 1 FROM pg_catalog.unnest(%s::text[]) AS prefix(name)
                                      WHERE pg_catalog.left(c.relname::text,pg_catalog.length(prefix.name)+1)=prefix.name||'_')))""",
                        [[ALTERNATE_SETUP_TABLE],[ALTERNATE_SETUP_TABLE]])
            require(not cur.fetchone()[0], 'FUTURE_RELATION_COLLISION')
            cur.execute("""SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_proc p
                             JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                            WHERE n.nspname='public' AND p.proname::text=ANY(%s))""", [list(REGISTRAR_GUARDS)])
            require(not cur.fetchone()[0], 'FUTURE_FUNCTION_COLLISION')
            cur.execute("""SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_trigger t
                             JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
                             JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                            WHERE n.nspname='public' AND t.tgname::text=ANY(%s))""", [list(REGISTRAR_GUARDS)])
            require(not cur.fetchone()[0], 'FUTURE_TRIGGER_COLLISION')

        STAGE = 'ledger_metadata'
        from django.db.migrations.executor import MigrationExecutor
        raw_applied=raw_ledger(connection)
        require(len(raw_applied)==78 and sum(1 for key in raw_applied if key[0]=='core')==30,
                'BASELINE_LEDGER_COUNT_CHANGED')
        executor=MigrationExecutor(connection)
        loader=executor.loader
        require(set(raw_applied)<=set(loader.disk_migrations) and
                set(raw_applied)<=set(loader.graph.nodes) and
                set(raw_applied)==set(loader.applied_migrations) and
                ('core',BASELINE) in raw_applied and
                all(('core',name) in raw_applied for name,_ in ACQUIRED) and
                not any(('core',name) in raw_applied for name,_ in EXPECTED) and
                not loader.replacements, 'BASELINE_OR_LEDGER_CHANGED')
        require(all(parent.key in raw_applied for key in raw_applied
                    for parent in loader.graph.node_map[key].parents), 'APPLIED_DEPENDENCY_MISSING')
        loader.check_consistent_history(connection)
        STAGE = 'migration_plan'
        target,plan=exact_forward_plan(executor)
        STAGE = 'baseline_schema_reconciliation'
        baseline_state=loader.project_state([('core',BASELINE)])
        verify_result_catalog(connection,baseline_state,tables+(PRODUCT_TABLE,),index_names,
                              functions+(PRODUCT_GUARD,),triggers+(PRODUCT_GUARD,),product=True)
        verify_ceremony_constraint(connection,product=True)
        verify_product_guard(connection)
        verify_registrar_dormant(connection, installed=False)
        # Recheck freshness, primary and client observation before first DDL.
        STAGE = 'apply_precommit_gate'
        gate=backup_gate()
        with connection.cursor() as cur:
            # Confirm the live primary only. The approved backup is a historical
            # recovery option; do not compare it to or infer coverage of later WAL.
            cur.execute('SELECT pg_catalog.pg_current_wal_lsn() IS NOT NULL, NOT pg_catalog.pg_is_in_recovery()')
            require(cur.fetchone()==(True,True), 'PRIMARY_STATE_UNVERIFIED')
            cur.execute('SELECT pg_catalog.pg_stat_clear_snapshot()')
            cur.execute("""SELECT count(*) FROM pg_catalog.pg_stat_activity
                             WHERE datname=pg_catalog.current_database() AND backend_type='client backend'
                               AND pid<>pg_catalog.pg_backend_pid()""")
            client_samples.append(observe_client_count(cur.fetchone()))
        # Exact migration graph, no management-command post_migrate and no fake path.
        STAGE = 'apply_execution'
        state=executor.migrate(targets=target,plan=plan,fake=False,fake_initial=False)
        STAGE = 'apply_reconciliation'
        expected=raw_applied+Counter({('core',name):1 for name,_ in EXPECTED})
        actual=raw_ledger(connection)
        require(actual==expected and len(actual)==79 and
                sum(1 for key in actual if key[0]=='core')==31, 'FINAL_LEDGER_MISMATCH')
        final_executor=MigrationExecutor(connection)
        final_loader=final_executor.loader
        require(not final_loader.replacements and set(actual)==set(final_loader.applied_migrations) and
                set(actual)<=set(final_loader.graph.nodes) and
                all(parent.key in actual for key in actual
                    for parent in final_loader.graph.node_map[key].parents) and
                final_executor.migration_plan(target)==[], 'FINAL_GRAPH_OR_PLAN_MISMATCH')
        final_loader.check_consistent_history(connection)
        STAGE = 'apply_schema_reconciliation'
        verify_result_catalog(connection,state,tables+(PRODUCT_TABLE,),index_names,
                              functions+(PRODUCT_GUARD,),triggers+(PRODUCT_GUARD,),product=True)
        verify_ceremony_constraint(connection,product=True)
        verify_product_guard(connection)
        verify_registrar_guards(connection)
        verify_registrar_dormant(connection, installed=True)
        STAGE = 'apply_recheck'
        with connection.cursor() as cur:
            cur.execute('SHOW transaction_read_only')
            require(cur.fetchone()[0]=='off' and connection.in_atomic_block and not connection.get_autocommit(),
                    'ATOMIC_WRITE_LOST')
            cur.execute('SHOW default_transaction_read_only')
            require(cur.fetchone()[0]=='on','SESSION_DEFAULT_READ_ONLY_LOST')
        # Operator no-use remains required; this last client sample is observational.
        # Conflicting SQL is governed by the existing locks/timeouts and exact gates.
        with connection.cursor() as cur:
            cur.execute('SELECT pg_catalog.pg_stat_clear_snapshot()')
            cur.execute("""SELECT count(*) FROM pg_catalog.pg_stat_activity
                             WHERE datname=pg_catalog.current_database() AND backend_type='client backend'
                               AND pid<>pg_catalog.pg_backend_pid()""")
            client_samples.append(observe_client_count(cur.fetchone()))
        # Recheck historical recovery attestation freshness immediately before commit.
        # No WAL equality rule or global freeze claim; client counts are samples only.
        backup_gate()
        require(len(client_samples)==3 and all(type(v) is bool for v in client_samples),
                'CLIENT_SAMPLE_INVALID')
        require(transaction_state_ok(connection,committed=False), 'ATOMIC_PRECOMMIT_STATE_UNVERIFIED')
        # No success marker until the durable transaction exits and commits.
        STAGE = 'transaction_exit'
    require(transaction_state_ok(connection,committed=True), 'ATOMIC_COMMIT_STATE_UNVERIFIED')
    STAGE = 'connection_close'
    connection.close()
    STAGE = 'result_report'
    print('D1_CERTIFIED_APPLY_COMMITTED count=1 target=0031 atomic=true recovery_backup=true exact_ledger=true schema_verified=true residual_plan=0 publication=false')
    print('D1_MAINTENANCE_CONTEXT no_web=true no_product_secret=true tls_verified=true initial_ca=verified_mozilla')
    print('D1_DEPENDENCY_VERSIONS django=' + importlib.metadata.version('Django') + ' psycopg2_binary=' + importlib.metadata.version('psycopg2-binary'))
    print('D1_CLIENT_ACTIVITY_SAMPLES count=3 other_clients_seen=' + ('true' if any(client_samples) else 'false'))

if __name__ == '__main__':
    try:
        main()
    except PreflightHold as exc:
        print('D1_MAINTENANCE_HOLD ' + str(exc), file=sys.stderr)
        raise SystemExit(1)
    except Exception as exc:
        category=conflict_category(exc,STAGE)
        print('D1_MAINTENANCE_HOLD ' + (category if category else 'stage=' + STAGE), file=sys.stderr)
        raise SystemExit(1)
