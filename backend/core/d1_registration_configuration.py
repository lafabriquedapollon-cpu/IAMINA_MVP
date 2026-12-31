"""Exact dormant Review backend registration-only database/relay configuration."""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from urllib.parse import urlsplit


CONFIG_BINDING_APPROVED = True
NATIVE_CONFIG_APPROVED = False
REVIEW_FRONTEND_DEPLOYMENT_ID = "dpl_BPC4NgTVtKFiXkNrHhuiNT5P3dhR"  # exact READY Review deployment
REVIEW_SIGNER_SHA256 = "923a13b42c76641ffc12699b3f69f84e7f329d4fcd6e5a44b8cd678fe0ab9fff"  # fresh branch-specific non-secret digest only
ORIGIN = "https://iamina-review.vercel.app"
BACKEND_PROJECT = "prj_Pn9FnyconF3h2w9gOU74iV98kJoU"
REVIEW_PROJECT = "prj_AYaUi32KTDHak8I7dmdQpDrqd8SI"
TEAM_SLUG = "achraf-benmoussa-s-projects"
TARGET_SHA = "16c0f47d83b17bbbf2746fd334d7a5b52d3130e904f7e725f8ec290ca81fcd9b"
CA_SHA = "e356a5219f234da64b8589947e3a6f1ed9fc0906358c8d354d804bf3c0ff2f12"


def _require(ok):
    if not ok:
        raise ValueError("IAMINA protected registration binding refused")


def _alias(name, role, ca):
    # Never accept broad DSN options, implicit owner, alternate host, or fallback.
    from psycopg2.extensions import parse_dsn
    try:
        supplied = parse_dsn(os.environ.get(name,""))
        _require(set(supplied) <= {"host","port","dbname","user","password","sslmode","channel_binding"}
                 and supplied.get("dbname") == "neondb" and supplied.get("user") == role
                 and bool(supplied.get("password"))
                 and supplied.get("port","5432") == "5432"
                 and supplied.get("sslmode") in {"require","verify-ca","verify-full"}
                 and supplied.get("channel_binding","require") == "require")
        host = supplied.get("host","")
        _require(type(host) is str and host == host.lower() and "-pooler" not in host
                 and host.count(".c-") == 1
                 and hashlib.sha256((host+"\n"+"neondb").encode()).hexdigest() == TARGET_SHA)
        result = {"ENGINE":"django.db.backends.postgresql", "HOST":host, "PORT":"5432",
                  "NAME":"neondb","USER":role,"PASSWORD":supplied["password"],
                  "CONN_MAX_AGE":0,"ATOMIC_REQUESTS":False,
                  "OPTIONS":{"sslmode":"verify-full","sslrootcert":str(ca),
                             "channel_binding":"require",
                             "options":"-c search_path=pg_catalog,public -c statement_timeout=15000 -c lock_timeout=2000"}}
        return result
    except Exception:
        raise ValueError("IAMINA protected registration database binding refused") from None


def configure():
    # This routine is imported only in Vercel settings; dormant means no
    # registration aliases, no reading secret values, no new route.
    requested = os.environ.get("IAMINA_D1_REGISTRATION_HTTP_ENABLED", "")
    native_requested = os.environ.get("IAMINA_D1_NATIVE_REVIEW_ENABLED", "")
    _require(native_requested in {"", "0", "1"})
    if requested in {"", "0"}:
        _require(native_requested in {"", "0"})
        return {}
    # This revision is registration-only: no native/rights mode is admitted.
    _require(native_requested in {"", "0"} and NATIVE_CONFIG_APPROVED is False)
    _require(requested == "1" and CONFIG_BINDING_APPROVED is True
             and type(REVIEW_FRONTEND_DEPLOYMENT_ID) is str
             and re.fullmatch(r"dpl_[A-Za-z0-9]{8,80}", REVIEW_FRONTEND_DEPLOYMENT_ID)
             and type(REVIEW_SIGNER_SHA256) is str and re.fullmatch(r"[0-9a-f]{64}", REVIEW_SIGNER_SHA256))
    _require(os.environ.get("VERCEL") == "1"
             and os.environ.get("DATABASE_URL") == "D1_REGISTRATION_NO_DEFAULT"
             and os.environ.get("GROQ_API_KEY") == "D1_REGISTRATION_DISABLED"
             and os.environ.get("VERCEL_ENV") == "preview"
             and os.environ.get("IAMINA_ENV") == "development"
             and os.environ.get("VERCEL_PROJECT_ID") == BACKEND_PROJECT
             and os.environ.get("IAMINA_D1_HTTP_MODE") == "admission"
             and os.environ.get("IAMINA_D1_WEB_ORIGIN") == ORIGIN)
    _require(all(os.environ.get(name,"").lower() in {"","0","false"} for name in (
        "ENABLE_DJANGO_ADMIN","USE_KIMI","MEDICAL_PILOT_MODE","LLM_MEDICAL_STREAMING",
        "NARRATION_PROTECTED_PROVIDER_SHADOW","NARRATION_PROTECTED_PROVIDER_INTERNAL_LIVE",
        "ALLOW_INSULIN_ADVICE","ALLOW_DIAGNOSIS","IAMINA_D1_WEBAUTHN_HTTP_ENABLED",
        "IAMINA_D1_PRODUCT_INITIAL_ENABLED","IAMINA_D1_PRODUCT_HTTP_ENABLED","D1_RIGHTS_PROTECTED_REVIEW",
        "D1_RIGHTS_PRODUCT_ADMITTED")))
    signer = os.environ.get("SECRET_KEY","")
    _require(type(signer) is str and len(signer.encode("utf-8")) >= 32
             and hashlib.sha256(signer.encode("utf-8")).hexdigest() == REVIEW_SIGNER_SHA256)
    host = os.environ.get("VERCEL_URL","")
    _require(re.fullmatch(r"iamina-certified-[a-z0-9-]+-achraf-benmoussa-s-projects\.vercel\.app", host))
    # Exact reviewed request hostname may be the protected Preview branch alias.
    # Never use the old shared production alias. Provider alias→immutable
    # deployment identity must be proven before the dormant pins are enabled.
    request_host = os.environ.get("IAMINA_D1_REGISTRATION_BACKEND_HOST", "")
    _require(request_host == "iamina-certified-d1-reg-review-achraf-benmoussa-s-projects.vercel.app")
    # Provider identity values must come from exact separately reviewed
    # production Review deployment, never request-selected or guessed.
    issuer = os.environ.get("IAMINA_D1_REVIEW_OIDC_ISSUER","")
    audience = os.environ.get("IAMINA_D1_REVIEW_OIDC_AUDIENCE","")
    subject = os.environ.get("IAMINA_D1_REVIEW_OIDC_SUBJECT","")
    owner = os.environ.get("IAMINA_D1_REVIEW_OIDC_OWNER_ID","")
    deployment = os.environ.get("IAMINA_D1_REVIEW_OIDC_DEPLOYMENT_ID","")
    jwks = os.environ.get("IAMINA_D1_REVIEW_OIDC_JWKS_URL","")
    _require(issuer == "https://oidc.vercel.com/"+TEAM_SLUG
             and audience == "https://vercel.com/"+TEAM_SLUG
             and subject == "owner:"+TEAM_SLUG+":project:iamina-review:environment:production"
             and owner == "team_NNhXPDOIfjGNBcn253btpyk0"
             and deployment == REVIEW_FRONTEND_DEPLOYMENT_ID)
    url = urlsplit(jwks)
    _require(jwks == issuer + "/.well-known/jwks"
             and url.scheme=="https" and url.netloc=="oidc.vercel.com"
             and url.path.startswith("/") and len(url.path)<=256
             and re.fullmatch(r"/[A-Za-z0-9_./-]+", url.path)
             and not url.query and not url.fragment and ".." not in url.path.split("/"))
    # Diagnostic only: static names/categories, never values or unknown names.
    forbidden_pg = any(k.startswith("PG") for k in os.environ)
    forbidden_ssl = any(k in os.environ for k in ("SSL_CERT_FILE","SSL_CERT_DIR","OPENSSL_CONF"))
    if forbidden_pg:
        for key, marker in (
            ("PGHOST","D1_ENV_PGHOST"), ("PGPORT","D1_ENV_PGPORT"),
            ("PGDATABASE","D1_ENV_PGDATABASE"), ("PGUSER","D1_ENV_PGUSER"),
            ("PGPASSWORD","D1_ENV_PGPASSWORD"), ("PGSSLMODE","D1_ENV_PGSSLMODE"),
            ("PGSSLROOTCERT","D1_ENV_PGSSLROOTCERT"), ("PGSERVICE","D1_ENV_PGSERVICE"),
            ("PGSERVICEFILE","D1_ENV_PGSERVICEFILE"), ("PGOPTIONS","D1_ENV_PGOPTIONS"),
            ("PGSSLCERT","D1_ENV_PGSSLCERT"), ("PGSSLKEY","D1_ENV_PGSSLKEY"),
            ("PGPASSFILE","D1_ENV_PGPASSFILE"), ("PGHOSTADDR","D1_ENV_PGHOSTADDR"),
            ("PGAPPNAME","D1_ENV_PGAPPNAME"), ("PGCHANNELBINDING","D1_ENV_PGCHANNELBINDING"),
            ("PGCONNECT_TIMEOUT","D1_ENV_PGCONNECT_TIMEOUT"),
        ):
            if key in os.environ:
                print(marker, flush=True)
        print("D1_ENV_PG_PRESENT", flush=True)
    if "SSL_CERT_FILE" in os.environ:
        print("D1_ENV_SSL_CERT_FILE", flush=True)
    if "SSL_CERT_DIR" in os.environ:
        print("D1_ENV_SSL_CERT_DIR", flush=True)
    if "OPENSSL_CONF" in os.environ:
        print("D1_ENV_OPENSSL_CONF", flush=True)
        # Read only known OS OpenSSL config paths; reject unknown or writable.
        known = {
            "/etc/ssl/openssl.cnf": "ETC_SSL",
            "/etc/pki/tls/openssl.cnf": "ETC_PKI_TLS",
            "/usr/lib/ssl/openssl.cnf": "USR_LIB_SSL",
            "/var/lang/etc/openssl.cnf": "VAR_LANG_ETC",
            "/var/lang/ssl/openssl.cnf": "VAR_LANG_SSL",
            "/var/lang/lib/ssl/openssl.cnf": "VAR_LANG_LIB_SSL",
            "/opt/openssl/ssl/openssl.cnf": "OPT_OPENSSL_SSL",
        }
        configured = os.environ["OPENSSL_CONF"]
        if configured not in known:
            print("D1_OPENSSL_PATH_UNKNOWN", flush=True)
        else:
            print("D1_OPENSSL_PATH_"+known[configured], flush=True)
            try:
                import stat
                path = Path(configured)
                canonical = path.resolve(strict=True)
                if str(canonical) not in known:
                    print("D1_OPENSSL_CANONICAL_UNKNOWN", flush=True)
                else:
                    print("D1_OPENSSL_CANONICAL_"+known[str(canonical)], flush=True)
                    safe = path.lstat().st_uid == 0
                    for parent in set(path.parents) | set(canonical.parents):
                        info = parent.stat()
                        safe = safe and info.st_uid == 0 and stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o022
                    before = canonical.stat()
                    safe = safe and before.st_uid == 0 and stat.S_ISREG(before.st_mode) and not before.st_mode & 0o022 and 0 < before.st_size <= 262144
                    if not safe:
                        raise ValueError("unsafe system config")
                    fd = os.open(canonical, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                    try:
                        info = os.fstat(fd)
                        safe = safe and (before.st_dev,before.st_ino,before.st_size) == (info.st_dev,info.st_ino,info.st_size) and info.st_uid == 0 and stat.S_ISREG(info.st_mode) and not info.st_mode & 0o022 and 0 < info.st_size <= 262144
                        if safe:
                            raw = os.read(fd, 262145)
                            if len(raw) == info.st_size:
                                print("D1_OPENSSL_FILE_SHA256_"+hashlib.sha256(raw).hexdigest(), flush=True)
                            else:
                                print("D1_OPENSSL_FILE_CHANGED", flush=True)
                        else:
                            print("D1_OPENSSL_FILE_UNSAFE", flush=True)
                    finally:
                        os.close(fd)
            except (OSError, RuntimeError, ValueError):
                print("D1_OPENSSL_FILE_UNATTESTED", flush=True)
        for key, marker in (
            ("OPENSSL_CONF_INCLUDE","D1_OPENSSL_INCLUDE_PRESENT"),
            ("OPENSSL_MODULES","D1_OPENSSL_MODULES_PRESENT"),
            ("OPENSSL_ENGINES","D1_OPENSSL_ENGINES_PRESENT"),
        ):
            if key in os.environ:
                print(marker, flush=True)
    _require(not (forbidden_pg or forbidden_ssl))
    ca = Path(__file__).resolve().parents[1]/"scripts"/"cacert-2026-12-03.pem"
    _require(ca.is_file() and not ca.is_symlink())
    raw=ca.read_bytes()
    _require(len(raw)==189475 and hashlib.sha256(raw).hexdigest()==CA_SHA
             and raw.count(b"-----BEGIN CERTIFICATE-----")==113
             and raw.count(b"-----END CERTIFICATE-----")==113)
    registrar = _alias("IAMINA_D1_REGISTRAR_DATABASE_URL", "iamina_d1_registrar_v1", ca)
    rate = _alias("IAMINA_D1_REGISTRATION_RATE_DATABASE_URL", "iamina_d1_rate_v1", ca)
    _require(registrar["HOST"] == rate["HOST"])
    databases={"d1_registrar":registrar,"d1_registration_rate":rate}
    return {"databases":databases,"native_enabled":False,
            "host":request_host, "direct":registrar["HOST"], "ca":str(ca),
            "relay":{"issuer":issuer,"audience":audience,"subject":subject,"owner_id":owner,
                     "deployment_id":deployment,"jwks_url":jwks}}
