"""Exact protected Review native/rights phase; registration permanently closed."""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from urllib.parse import urlsplit


CONFIG_BINDING_APPROVED = False
NATIVE_CONFIG_APPROVED = False
RIGHTS_CONFIG_APPROVED = False
NATIVE_ROLE_OID = 262265
RIGHTS_ROLE_OID = 262267
RUNTIME_SCOPE_SHA256 = "eb853fcd0a16034626b489f853781afdca2854fefe232d1fed091085a01071d1"
# Exact two previously born fictive owners; no caller/env-supplied registry.
RIGHTS_OWNER_REFERENCES = {"200":"506e20e9-3111-442b-92e3-be142c8050be", "201":"31424019-8b95-4b9e-8d35-3d9c1f91d930"}
REVIEW_FRONTEND_DEPLOYMENT_ID = "dpl_5vMJXD3FpEHno7XbcsSGi5pyvYQr"  # exact READY Review deployment
REVIEW_SIGNER_SHA256 = "77af4c1d94b589b244f7b5af930b374a98b2b94958b2feabe0fa5888e8956926"  # fresh branch-specific non-secret digest only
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
                             "channel_binding":"require", "ssl_min_protocol_version":"TLSv1.2",
                             "gssencmode":"disable",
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
    # The two approved registrations already exist. This source never reopens
    # registration, even if a provider flag is missing or stale.
    _require(native_requested == "1" and NATIVE_CONFIG_APPROVED is True
             and RIGHTS_CONFIG_APPROVED is True)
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
    from core.d1_protected_tls_policy import assert_protected_tls_policy
    assert_protected_tls_policy()
    ca = Path(__file__).resolve().parents[1]/"scripts"/"cacert-2026-12-03.pem"
    _require(ca.is_file() and not ca.is_symlink())
    raw=ca.read_bytes()
    _require(len(raw)==189475 and hashlib.sha256(raw).hexdigest()==CA_SHA
             and raw.count(b"-----BEGIN CERTIFICATE-----")==113
             and raw.count(b"-----END CERTIFICATE-----")==113)
    # Never parse or construct the retired registrar alias. Its role remains
    # NOLOGIN and no application fallback is possible.
    rate = _alias("IAMINA_D1_REGISTRATION_RATE_DATABASE_URL", "iamina_d1_rate_v1", ca)
    native = _alias("IAMINA_D1_NATIVE_DATABASE_URL", "iamina_d1_native_v1", ca)
    rights = _alias("IAMINA_D1_RIGHTS_DATABASE_URL", "iamina_d1_rights_v1", ca)
    _require(native["HOST"] == rate["HOST"] == rights["HOST"])
    databases={"d1_registration_rate":rate,"d1_native":native,"d1_rights":rights}
    return {"databases":databases,"native_enabled":True,"rights_enabled":True,
            "rights_refs":dict(RIGHTS_OWNER_REFERENCES),"native_oid":NATIVE_ROLE_OID,
            "rights_oid":RIGHTS_ROLE_OID,"runtime_scope_sha":RUNTIME_SCOPE_SHA256,
            "host":request_host, "direct":native["HOST"], "ca":str(ca),
            "relay":{"issuer":issuer,"audience":audience,"subject":subject,"owner_id":owner,
                     "deployment_id":deployment,"jwks_url":jwks}}
