"""Exact dormant Review backend registration-only database/relay configuration."""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from urllib.parse import urlsplit


CONFIG_BINDING_APPROVED = False
NATIVE_CONFIG_APPROVED = False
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
    _require(native_requested != "1" or NATIVE_CONFIG_APPROVED is True)
    _require(requested == "1" and CONFIG_BINDING_APPROVED is True)
    _require(os.environ.get("VERCEL_ENV") == "preview"
             and os.environ.get("IAMINA_ENV") == "development"
             and os.environ.get("VERCEL_PROJECT_ID") == BACKEND_PROJECT
             and os.environ.get("IAMINA_D1_HTTP_MODE") == "admission"
             and os.environ.get("IAMINA_D1_WEB_ORIGIN") == ORIGIN)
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
    _require(issuer in {"https://oidc.vercel.com", "https://oidc.vercel.com/"+TEAM_SLUG}
             and audience == "https://vercel.com/"+TEAM_SLUG
             and subject == "owner:"+TEAM_SLUG+":project:iamina-review:environment:production"
             and owner == "team_NNhXPDOIfjGNBcn253btpyk0"
             and re.fullmatch(r"dpl_[A-Za-z0-9]{8,80}", deployment))
    url = urlsplit(jwks)
    _require(jwks == issuer + "/.well-known/jwks"
             and url.scheme=="https" and url.netloc=="oidc.vercel.com"
             and url.path.startswith("/") and len(url.path)<=256
             and re.fullmatch(r"/[A-Za-z0-9_./-]+", url.path)
             and not url.query and not url.fragment and ".." not in url.path.split("/"))
    _require(not any(k.startswith("PG") or k in {"SSL_CERT_FILE","SSL_CERT_DIR","OPENSSL_CONF"}
                     for k in os.environ))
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
    if native_requested == "1":
        native = _alias("IAMINA_D1_NATIVE_DATABASE_URL", "iamina_d1_native_v1", ca)
        _require(native["HOST"] == registrar["HOST"])
        databases["d1_native"] = native
    return {"databases":databases,"native_enabled":native_requested=="1",
            "host":request_host, "direct":registrar["HOST"], "ca":str(ca),
            "relay":{"issuer":issuer,"audience":audience,"subject":subject,"owner_id":owner,
                     "deployment_id":deployment,"jwks_url":jwks}}
