"""Dormant D1 registration service candidate; no route or settings binding."""
from __future__ import annotations

import hashlib
import re
import secrets

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core import signing
from django.core.exceptions import RequestDataTooBig, ValidationError
from django.http.request import RawPostDataException
from django.db import connections, transaction
from pydantic import BaseModel, ConfigDict, field_validator

from core.d1_webauthn_verifier import WebAuthnRefused, _origin
from core.d1_protected_tls_policy import negotiated_tls_ok
from core.models import BasePatientProfile, D1AccountBirth


REGISTRATION_BINDING_APPROVED = True
DATABASE_ALIAS = "d1_registrar"
REGISTRAR_NAME = "iamina_d1_registrar_v1"
REGISTRAR_OID = 212992
ORIGIN = "https://iamina-review.vercel.app"
CANONICAL_TARGET_SHA256 = "16c0f47d83b17bbbf2746fd334d7a5b52d3130e904f7e725f8ec290ca81fcd9b"
# Existing auth-abuse middleware extracts identity only up to 4096 bytes.
# Protected ingress must enforce this same raw bound before any parser, not
# merely skip account throttling. The service repeats a cheap defense-in-depth check.
MAX_AUTH_BODY_BYTES = 4096
MAX_PASSWORD_BYTES = MAX_AUTH_BODY_BYTES
# Exact owner-approved two fictive normalized identities; no generic signup.
FICTIVE_EMAIL_SHA256S = frozenset({
    "d4b15d1b437f5305345d80c63be7fba538e67764c4a03204dbda44563942d6c7",
    "688225bf783b688faf78e7391c523c5f98e38160441178f247c7e8d52ba721fa",
})


def protected_email_allowed(email):
    try:
        return (type(email) is str and email == email.strip().lower()
                and hashlib.sha256(email.encode("utf-8")).hexdigest() in FICTIVE_EMAIL_SHA256S)
    except UnicodeError:
        return False

# Root catalog read confirmed the first eight (including exact source hashes).
# Ninth receipt guard is committed in 0032; runtime still must verify all nine.
# Function owner remains the existing maintenance role, never registrar.
TRIGGER_OWNER_OID = 16390
TRIGGER_EXPECTATIONS = {
    "core_d1_birth_user_insert": ("auth_user", 5, False, [],
        "search_path=\"$user\", public", 994, "8fb7743d1ae55aa565a1217fa83655a5065bfeebcda6ac7ef025ca6bbad0f5ed"),
    "core_d1_birth_user_update": ("auth_user", 17, False, ["email","id","is_active","is_staff","is_superuser","password","username"],
        "search_path=\"$user\", public", 449, "f3e978a217a2cd2c756f0f7290b50383565e6a12d4371733f72ac20696265c11"),
    "core_d1_birth_profile_change": ("core_basepatientprofile", 29, False, ["firebase_uid","id","patient_id"],
        "search_path=\"$user\", public", 1249, "b676165667840fa835cc2d58159a2411d40a56cb28e8061ee25a706680b040a1"),
    "core_d1_birth_inventory_change": ("core_d1vaultinventory", 29, False, [],
        "search_path=\"$user\", public", 485, "bc0cf52cd8706243e990390bb3926f522bdf9c5891ec5f05179a4a09a6d87f09"),
    "core_d1_birth_receipt_guard": ("core_d1accountbirth", 23, False, [],
        "search_path=\"$user\", public", 1617, "f4ffb3b678d62ea43d84772f88af2ab29bcfdae738991d65ea647c4e1887a9cb"),
    "core_d1_registrar_user_guard_v1": ("auth_user", 7, False, [],
        "search_path=pg_catalog", 2025, "af2979e7a884ca9fddedbd7ca3dab74a74f2183e7c179c40b9a7baa3c7e49c51"),
    "core_d1_registrar_profile_guard_v1": ("core_basepatientprofile", 7, False, [],
        "search_path=pg_catalog", 2665, "f5116b7fd51c11f200d40691729a9e43e6121fccfc7038b147d715fe7997ae50"),
    "core_d1_registrar_complete_guard_v1": ("auth_user", 5, True, [],
        "search_path=pg_catalog", 1437, "d5c351cdfabaafd954641dcff3432663c8a5b00af700497c9657003d4d6b62a6"),
    "core_d1_registrar_receipt_update_guard_v1": ("core_d1accountbirth", 19, False, [],
        "search_path=pg_catalog", 2068, "cb0490657606f7ecbb6dc3c04df8616cb362ca64666d116b596db90f446e96c6"),
}


class RegistrationRefused(Exception):
    pass


class RegistrationExisting(RegistrationRefused):
    """Existing identity is not eligible for a new birth."""


class RegistrationOutcomeUnverified(Exception):
    """Commit/rollback outcome may be uncertain; do not retry account creation."""


class RegistrationCommittedSignInUnavailable(Exception):
    """Registration committed; never repeat the create operation."""


class RegistrationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    email: str
    password: str
    first_name: str = ""
    last_name: str = ""

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized or "@" not in normalized or len(normalized) > 254:
            raise ValueError("invalid_email")
        return normalized


def _require(ok):
    if not ok:
        raise RegistrationRefused("D1_REGISTRATION_REFUSED")


def _request_guard(request):
    _require(REGISTRATION_BINDING_APPROVED is True)
    _require(getattr(settings, "IAMINA_D1_HTTP_MODE", None) == "admission"
             and getattr(settings, "IAMINA_D1_WEB_ORIGIN", None) == ORIGIN)
    try:
        _origin(ORIGIN)
    except (WebAuthnRefused, ValueError, TypeError):
        raise RegistrationRefused("D1_REGISTRATION_REFUSED") from None
    # Ordinary protected routing, CSRF admission, raw-body bound before the
    # parser and register_ip/register_account abuse authority must be proven
    # before binding. This service is not itself proof those controls ran.
    _require(request.method == "POST" and request.path == request.path_info
             and request.path == "/api/v1/auth/register"
             and request.META.get("wsgi.url_scheme") == "https" and request.is_secure()
             and request.headers.get("Origin") == ORIGIN
             and not request.META.get("QUERY_STRING")
             and request.headers.get("Authorization") is None
             and settings.SESSION_COOKIE_NAME not in request.COOKIES
             and not getattr(getattr(request, "user", None), "is_authenticated", False))
    _require((request.META.get("CONTENT_TYPE") or "").split(";", 1)[0].strip().lower()
             == "application/json")
    declared = request.META.get("CONTENT_LENGTH")
    if declared not in (None, ""):
        _require(isinstance(declared, str) and declared.isascii() and declared.isdecimal()
                 and len(declared) <= 5 and 0 < int(declared) <= MAX_AUTH_BODY_BYTES)
    try:
        body = request.body
    except (RequestDataTooBig, RawPostDataException):
        raise RegistrationRefused("D1_REGISTRATION_REFUSED") from None
    _require(type(body) is bytes and 0 < len(body) <= MAX_AUTH_BODY_BYTES)
    if declared not in (None, ""):
        _require(len(body) == int(declared))


def _prepare(connection):
    _require(connection.alias == DATABASE_ALIAS and connection.vendor == "postgresql"
             and connection.in_atomic_block and not connection.get_autocommit())
    with connection.cursor() as cursor:
        params = connection.connection.get_dsn_parameters()
        host = params.get("host", "").lower()
        direct = host.replace("-pooler.c-", ".c-", 1)
        _require(direct.count(".c-") == 1 and "-pooler" not in direct
                 and host in {direct, direct.replace(".c-", "-pooler.c-", 1)}
                 and hashlib.sha256((direct + "\\n" + params.get("dbname", "")).encode()).hexdigest()
                     == CANONICAL_TARGET_SHA256
                 and params.get("dbname") == "neondb" and params.get("user") == REGISTRAR_NAME
                 and params.get("port") == "5432" and params.get("sslmode") == "verify-full"
                 and params.get("channel_binding") == "require"
                 and host == settings.D1_REGISTRATION_DIRECT_HOST
                 and params.get("sslrootcert") == settings.D1_REGISTRATION_CA_PATH
                 and params.get("ssl_min_protocol_version") == "TLSv1.2" and params.get("gssencmode") == "disable"
                 and negotiated_tls_ok(connection.connection.info))
        cursor.execute("""
            SELECT CURRENT_USER, SESSION_USER,
                   pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid,
                   pg_catalog.to_regrole(pg_catalog.quote_ident(SESSION_USER))::oid,
                   pg_catalog.current_database(), NOT pg_catalog.pg_is_in_recovery(),
                   pg_catalog.current_setting('iamina.d1_birth_nonce', true),
                   pg_catalog.current_setting('iamina.d1_birth_origin', true),
                   pg_catalog.current_setting('session_replication_role')
        """)
        row = cursor.fetchone()
        _require(row[:6] == (REGISTRAR_NAME, REGISTRAR_NAME, REGISTRAR_OID,
                             REGISTRAR_OID, "neondb", True)
                 and not row[6] and not row[7] and row[8] == "origin")
        from core.d1_registration_runtime_role import verify_runtime_registration_role
        _require(verify_runtime_registration_role(cursor, REGISTRAR_NAME) == REGISTRAR_OID)
        _verify_trigger_catalog(cursor)
        nonce = secrets.token_hex(32)
        cursor.execute("SELECT pg_catalog.set_config('iamina.d1_birth_nonce', %s, true), "
                       "pg_catalog.set_config('iamina.d1_birth_origin', %s, true)", [nonce, ORIGIN])
    return nonce



def _complete_condition_exact(condition):
    # Exact PostgreSQL 16 canonical deparser value independently observed
    # after the committed 0031 guard. Do not normalize quoted role identity.
    expected = ("((CURRENT_USER = 'iamina_d1_registrar_v1'::name) OR "
                "(SESSION_USER = 'iamina_d1_registrar_v1'::name) OR "
                "((to_regrole(quote_ident((CURRENT_USER)::text)))::oid = (212992)::oid) OR "
                "((to_regrole(quote_ident((SESSION_USER)::text)))::oid = (212992)::oid))")
    return type(condition) is str and condition == expected


def _verify_trigger_catalog(cursor):
    cursor.execute("""
        SELECT c.relname::text,t.tgname::text,p.proname::text,pn.nspname::text,
               t.tgtype,t.tgenabled,t.tgisinternal,t.tgdeferrable,t.tginitdeferred,
               t.tgconstraint<>0,t.tgnargs,
               ARRAY(SELECT a.attname::text FROM pg_catalog.pg_attribute a
                     WHERE a.attrelid=t.tgrelid AND a.attnum=ANY(t.tgattr::smallint[])
                     ORDER BY a.attname::text),
               pg_catalog.pg_get_expr(t.tgqual,t.tgrelid),
               p.proowner,p.pronargs,p.prorettype='pg_catalog.trigger'::regtype,
               p.prosecdef,l.lanname::text,p.proconfig,p.prosrc
          FROM pg_catalog.pg_trigger t
          JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
          JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
          JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
          JOIN pg_catalog.pg_namespace pn ON pn.oid=p.pronamespace
          JOIN pg_catalog.pg_language l ON l.oid=p.prolang
         WHERE n.nspname='public' AND t.tgname::text=ANY(%s)
    """, [list(TRIGGER_EXPECTATIONS)])
    rows = cursor.fetchall()
    _require(len(rows) == len(TRIGGER_EXPECTATIONS)
             and {row[1] for row in rows} == set(TRIGGER_EXPECTATIONS))
    for (table, name, proc, schema, kind, enabled, internal, deferred, initially,
         constraint, nargs, attrs, condition, owner, pronargs, rettrigger,
         secdef, language, config, body) in rows:
        expected = TRIGGER_EXPECTATIONS[name]
        _require((table, proc, schema, kind, enabled, internal, deferred, initially,
                  constraint, nargs, attrs, owner, pronargs, rettrigger, secdef, language, config)
                 == (expected[0], name, "public", expected[1], "O", False,
                     expected[2], expected[2], expected[2], 0, expected[3],
                     TRIGGER_OWNER_OID, 0, True, False, "plpgsql", [expected[4]])
                 and isinstance(body, str) and len(body.encode("utf-8")) == expected[5]
                 and hashlib.sha256(body.encode("utf-8")).hexdigest() == expected[6])
        _require(_complete_condition_exact(condition) if expected[2] else condition is None)


def _confirm(connection, user_id, profile_id, nonce):
    _require(connection.alias == DATABASE_ALIAS and connection.vendor == "postgresql"
             and connection.in_atomic_block and not connection.get_autocommit())
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT pg_catalog.pg_current_xact_id()::text,
                   pg_catalog.current_setting('iamina.d1_birth_nonce', true),
                   pg_catalog.current_setting('iamina.d1_birth_origin', true),
                   pg_catalog.current_setting('session_replication_role'),
                   CURRENT_USER, SESSION_USER
        """)
        xid, actual_nonce, origin, replication, effective, session = cursor.fetchone()
        _require(actual_nonce == nonce and origin == ORIGIN and replication == "origin"
                 and effective == session == REGISTRAR_NAME)
        _verify_trigger_catalog(cursor)
        _require(D1AccountBirth.objects.using(DATABASE_ALIAS).filter(
            owner_id=user_id, profile_anchor=profile_id, birth_nonce=nonce,
            birth_xid=xid, origin=ORIGIN, held=False).exists())
        cursor.execute("SELECT pg_catalog.set_config('iamina.d1_birth_nonce', '', true), "
                       "pg_catalog.set_config('iamina.d1_birth_origin', '', true)")


def register_protected_native(request, data: RegistrationInput):
    _request_guard(request)
    _require(type(data) is RegistrationInput
             and all(type(v) is str for v in (data.email, data.password, data.first_name, data.last_name))
             and data.email == data.email.strip().lower() and "@" in data.email
             and protected_email_allowed(data.email)
             and 0 < len(data.email) <= 254
             and not any("\\x00" in v for v in (data.email, data.password, data.first_name, data.last_name)))
    # Only the exact first-party HTTP admission path can establish this mark.
    from core.d1_registration_http import admission_matches
    _require(admission_matches(request, data.email))
    # The existing legacy identifier is also the Django username. Refuse
    # values outside actual field bounds rather than truncate or rely on SQL.
    first_name, last_name = data.first_name.strip(), data.last_name.strip()
    _require(User._meta.get_field("username").max_length == 150
             and User._meta.get_field("first_name").max_length == 150
             and User._meta.get_field("last_name").max_length == 150
             and len(data.email) <= 150 and len(first_name) <= 150 and len(last_name) <= 150)
    try:
        password_bytes = len(data.password.encode("utf-8"))
        data.email.encode("utf-8")
        first_name.encode("utf-8")
        last_name.encode("utf-8")
    except UnicodeEncodeError:
        raise RegistrationRefused("D1_REGISTRATION_REFUSED") from None
    _require(0 < password_bytes <= MAX_PASSWORD_BYTES)
    # No default connection or fallback. Actual dedicated alias, transport,
    # narrowly reviewed privileges and receipt guard are prerequisites.
    _require(DATABASE_ALIAS in connections and DATABASE_ALIAS != "default")
    candidate = User(username=data.email, email=data.email)
    try:
        validate_password(data.password, user=candidate)
    except ValidationError:
        raise RegistrationRefused("D1_REGISTRATION_REFUSED") from None
    try:
        connection = connections[DATABASE_ALIAS]
        _require(not connection.in_atomic_block and connection.get_autocommit())
        with transaction.atomic(using=DATABASE_ALIAS, durable=True):
            nonce = _prepare(connection)
            # Retain historical case-insensitive duplicate rejection.
            # Explicit technical email SELECT privilege must be separately approved.
            if User.objects.using(DATABASE_ALIAS).filter(email__iexact=data.email).exists():
                raise RegistrationExisting("D1_EXISTING_IDENTITY")
            user = User.objects.db_manager(DATABASE_ALIAS).create_user(
                username=data.email, email=data.email, password=data.password,
                first_name=first_name, last_name=last_name,
                is_staff=False, is_superuser=False, is_active=True,
            )
            profile = BasePatientProfile.objects.using(DATABASE_ALIAS).create(
                patient_id=user.pk, firebase_uid=None, auth_token_version=0,
                preferred_language="ar-MA", ai_consent_given_at=None,
                ai_consent_notice_version=None, ai_consent_notice_hash=None,
                ai_consent_notice_locale=None, premium_valid_until=None,
                gender=None, date_of_birth=None, weight=None, height=None,
            )
            _require(type(user.pk) is int and user.pk > 0
                     and type(profile.pk) is int and profile.pk > 0)
            _confirm(connection, user.pk, profile.pk, nonce)
            identity = {"id": user.pk, "email": user.email,
                        "first_name": user.first_name, "last_name": user.last_name,
                        "created_at": user.date_joined.isoformat()}
    except RegistrationRefused:
        raise
    except Exception:
        raise RegistrationOutcomeUnverified("D1_REGISTRATION_OUTCOME_UNVERIFIED") from None
    # Durable atomic block (including deferred 0031 constraint trigger)
    # must exit before producing bearer. No cookie, get_or_create or
    # last_login update. A failed signature after commit must not recreate.
    try:
        signer = signing.TimestampSigner(salt="iamina.native-auth.v1", fallback_keys=[])
        token = "iamina." + signer.sign_object(
            {"uid": identity["id"], "v": 0, "sid": secrets.token_hex(32)}, compress=True)
    except Exception:
        raise RegistrationCommittedSignInUnavailable("D1_REGISTRATION_COMMITTED_SIGNIN_UNAVAILABLE") from None
    return {"user": identity, "message": "Account created", "access_token": token,
            "token_type": "Bearer"}
