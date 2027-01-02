"""Vercel-specific production settings for IAMINA backend."""
from __future__ import annotations

import os
from urllib.parse import urlparse

import dj_database_url

from .middleware.vercel_csrf import IAMINA_FRONTEND_STABLE_ORIGIN
from .settings import *  # noqa: F403,F401
from .vercel_environment import is_vercel_production, validate_vercel_database_identity

if DEBUG:  # noqa: F405
    raise ValueError("IAMINA Vercel backend requires DEBUG=False")

from core.d1_registration_configuration import configure as _configure_d1_registration

_d1_registration = _configure_d1_registration()
if _d1_registration:
    # Protected native/rights uses only the three pinned explicit aliases. No legacy
    # owner/default ORM, database fallback, or provider cache is available.
    DATABASES = {"default": {"ENGINE": "django.db.backends.dummy"}}
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
    SECRET_KEY_FALLBACKS = []
else:
    _database_url = os.environ.get("DATABASE_URL", "").strip()
    if not _database_url:
        raise ValueError("DATABASE_URL is required on Vercel; SQLite fallback is forbidden")

    _database_scheme = urlparse(_database_url).scheme.lower()
    if _database_scheme not in {"postgres", "postgresql"}:
        raise ValueError("IAMINA Vercel backend requires PostgreSQL DATABASE_URL")

    validate_vercel_database_identity(_database_url)

    # Preserve main's all-hosted-development quarantine when the separately
    # protected Review binding is dormant or absent. Never widen admission.
    if os.environ.get("IAMINA_ENV", "").strip().lower() == "development":
        IAMINA_D1_HTTP_MODE = os.environ.get("IAMINA_D1_HTTP_MODE", "quarantine")
        if IAMINA_D1_HTTP_MODE != "quarantine":
            raise ValueError("IAMINA Vercel development target requires D1 HTTP quarantine")

    DATABASES = {  # noqa: F405
        "default": dj_database_url.parse(
            _database_url,
            conn_max_age=0,
        )
    }


def _require_https_origins(name: str, origins: list[str]) -> None:
    if not origins:
        raise ValueError(f"{name} is required on Vercel")
    invalid = [
        origin
        for origin in origins
        if (parsed := urlparse(origin)).scheme != "https" or not parsed.netloc
    ]
    if invalid:
        raise ValueError(f"{name} must contain only valid HTTPS origins on Vercel")


# The stable frontend alias is always trusted. Deployment/preview hostnames are
# handled by narrow project/account-specific regex policy below; never trust
# all of ``*.vercel.app``.
if IAMINA_FRONTEND_STABLE_ORIGIN not in CORS_ALLOWED_ORIGINS:  # noqa: F405
    CORS_ALLOWED_ORIGINS.append(IAMINA_FRONTEND_STABLE_ORIGIN)  # noqa: F405
if IAMINA_FRONTEND_STABLE_ORIGIN not in CSRF_TRUSTED_ORIGINS:  # noqa: F405
    CSRF_TRUSTED_ORIGINS.append(IAMINA_FRONTEND_STABLE_ORIGIN)  # noqa: F405

CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https://iamina-review-[a-z0-9-]+-achraf-benmoussa-s-projects\.vercel\.app$",
]

_csrf_middleware = "django.middleware.csrf.CsrfViewMiddleware"
_vercel_csrf_middleware = "amina.middleware.vercel_csrf.IaminaVercelCsrfViewMiddleware"
MIDDLEWARE = [
    _vercel_csrf_middleware if item == _csrf_middleware else item
    for item in MIDDLEWARE  # noqa: F405
]
if _vercel_csrf_middleware not in MIDDLEWARE:
    raise ValueError("Django CSRF middleware is missing from IAMINA Vercel settings")

_require_https_origins("CORS_ALLOWED_ORIGINS", CORS_ALLOWED_ORIGINS)  # noqa: F405
_require_https_origins("CSRF_TRUSTED_ORIGINS", CSRF_TRUSTED_ORIGINS)  # noqa: F405

# Native password recovery is a production capability, so its delivery path
# must be explicit in production. Preview deployments intentionally do not need
# SMTP secrets just to boot and exercise unrelated integration paths.
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "").strip()
EMAIL_HOST = os.environ.get("EMAIL_HOST", "").strip()
_email_port = os.environ.get("EMAIL_PORT", "").strip()
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "").strip()
PASSWORD_RESET_FRONTEND_URL = os.environ.get(
    "PASSWORD_RESET_FRONTEND_URL",
    "",
).strip()
EMAIL_USE_TLS = (
    os.environ.get("EMAIL_USE_TLS", "True").strip().lower() == "true"
)
EMAIL_USE_SSL = (
    os.environ.get("EMAIL_USE_SSL", "False").strip().lower() == "true"
)
EMAIL_TIMEOUT = 10

if is_vercel_production():
    if EMAIL_BACKEND != "django.core.mail.backends.smtp.EmailBackend":
        raise ValueError("IAMINA Vercel backend requires SMTP EMAIL_BACKEND")

    _required_email_settings = {
        "EMAIL_HOST": EMAIL_HOST,
        "EMAIL_PORT": _email_port,
        "EMAIL_HOST_USER": EMAIL_HOST_USER,
        "EMAIL_HOST_PASSWORD": EMAIL_HOST_PASSWORD,
        "DEFAULT_FROM_EMAIL": DEFAULT_FROM_EMAIL,
        "PASSWORD_RESET_FRONTEND_URL": PASSWORD_RESET_FRONTEND_URL,
    }
    _missing_email_settings = [
        name for name, value in _required_email_settings.items() if not value
    ]
    if _missing_email_settings:
        raise ValueError(
            "IAMINA Vercel password recovery requires: "
            + ", ".join(sorted(_missing_email_settings))
        )

    try:
        EMAIL_PORT = int(_email_port)
    except ValueError as exc:
        raise ValueError("EMAIL_PORT must be an integer") from exc
    if not 1 <= EMAIL_PORT <= 65535:
        raise ValueError("EMAIL_PORT must be between 1 and 65535")

    if EMAIL_USE_TLS == EMAIL_USE_SSL:
        raise ValueError("Exactly one of EMAIL_USE_TLS or EMAIL_USE_SSL must be enabled")

    if "@" not in DEFAULT_FROM_EMAIL:
        raise ValueError("DEFAULT_FROM_EMAIL must be a valid email-like address")

    _reset_url = urlparse(PASSWORD_RESET_FRONTEND_URL)
    if _reset_url.scheme not in {"https", "iamina"} or not (
        _reset_url.netloc or _reset_url.path
    ):
        raise ValueError("PASSWORD_RESET_FRONTEND_URL must use https:// or iamina://")

# Vercel terminates TLS before invoking the Django function.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Admit only the deployment host Vercel exposes for this exact deployment.
_vercel_url = os.environ.get("VERCEL_URL", "").strip().lower()
if _vercel_url:
    if not _vercel_url.endswith(".vercel.app"):
        raise ValueError("Unexpected VERCEL_URL host")
    if _vercel_url not in ALLOWED_HOSTS:  # noqa: F405
        ALLOWED_HOSTS.append(_vercel_url)  # noqa: F405

# The stable production alias remains explicit through ALLOWED_HOSTS env.

# Exact protected Review registration is separately dormant. No aliases are
# constructed, no DSN is read and no HTTP transport is enabled by default.
D1_REGISTRATION_HTTP_ENABLED = bool(_d1_registration)
D1_NATIVE_REVIEW_ENABLED = False
D1_RIGHTS_PROTECTED_REVIEW = False
D1_RIGHTS_PRODUCT_ADMITTED = False
D1_RIGHTS_RUNTIME_LOGIN_RATE_ADMITTED = False
D1_RIGHTS_RUNTIME_ACL_ADMITTED = False
D1_RIGHTS_OTHER_WRITERS_CLOSED = False
if D1_REGISTRATION_HTTP_ENABLED:
    D1_NATIVE_REVIEW_ENABLED = _d1_registration["native_enabled"]
    if D1_NATIVE_REVIEW_ENABLED:
        IAMINA_D1_WEBAUTHN_HTTP_ENABLED = True
        IAMINA_D1_PRODUCT_INITIAL_ENABLED = True
        IAMINA_D1_PRODUCT_HTTP_ENABLED = True
        if _d1_registration.get("rights_enabled") is not True:
            raise ValueError("IAMINA protected rights binding refused")
        D1_RIGHTS_PROTECTED_REVIEW = True
        D1_RIGHTS_PRODUCT_ADMITTED = True
        D1_RIGHTS_RUNTIME_LOGIN_RATE_ADMITTED = True
        D1_RIGHTS_RUNTIME_ACL_ADMITTED = True
        D1_RIGHTS_OTHER_WRITERS_CLOSED = True
        D1_RIGHTS_RUNTIME_ROLE = "iamina_d1_rights_v1"
        D1_RIGHTS_NATIVE_ROLE = "iamina_d1_native_v1"
        D1_RIGHTS_RUNTIME_ROLE_OID = _d1_registration["rights_oid"]
        D1_RIGHTS_NATIVE_ROLE_OID = _d1_registration["native_oid"]
        D1_RIGHTS_RUNTIME_ACL_SHA256 = _d1_registration["runtime_scope_sha"]
        D1_RIGHTS_DEV_OWNER_REFERENCES = _d1_registration["rights_refs"]
    DATABASES.update(_d1_registration["databases"])
    from core import d1_erasure_r2_bound_db as _d1_r2_db
    _d1_r2_db.verify_build_pin()
    if _d1_r2_db.BINDING_APPROVED is True:
        DATABASES.update(_d1_r2_db.configure(_d1_registration["ca"],("request","status")))
    del _d1_r2_db
    D1_REGISTRATION_BACKEND_HOST = _d1_registration["host"]
    D1_REGISTRATION_DIRECT_HOST = _d1_registration["direct"]
    D1_REGISTRATION_CA_PATH = _d1_registration["ca"]
    D1_REGISTRATION_RELAY = _d1_registration["relay"]
    if D1_REGISTRATION_BACKEND_HOST not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(D1_REGISTRATION_BACKEND_HOST)
    CSRF_COOKIE_NAME = "csrftoken"
    CSRF_COOKIE_SECURE = True
    CSRF_COOKIE_HTTPONLY = True
    CSRF_COOKIE_SAMESITE = "Strict"
    CSRF_COOKIE_PATH = "/"
    CSRF_COOKIE_DOMAIN = None
    CSRF_USE_SESSIONS = False
    del _d1_registration
