"""Dormant protected Review registration ingress; no legacy/auth middleware fallback."""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import math
import re
import time
from datetime import timedelta
from importlib import import_module
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, HTTPSHandler, ProxyHandler

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.db import connections, transaction
from django.http import JsonResponse
from django.middleware.csrf import CsrfViewMiddleware, get_token
from django.utils import timezone
from pydantic import ValidationError

from core.auth_abuse import _hash_identifier
from core.d1_protected_tls_policy import negotiated_tls_ok
from core.models import AuthAbuseBucket


HTTP_BINDING_APPROVED = True
ORIGIN = "https://iamina-review.vercel.app"
PROJECT_ID = "prj_AYaUi32KTDHak8I7dmdQpDrqd8SI"
RATE_ALIAS = "d1_registration_rate"
RATE_ROLE = "iamina_d1_rate_v1"
RATE_ROLE_OID = 237568
REGISTER = "/api/v1/auth/register"
CSRF = REGISTER + "/csrf"
ROUTES = frozenset({("POST", REGISTER), ("GET", CSRF)})
_MAX_BODY = 4096
_MARKER = object()
_B64 = re.compile(r"^[A-Za-z0-9_-]+$")
_KID = re.compile(r"^[A-Za-z0-9_.:-]{1,256}$")


class Refused(Exception):
    pass


class RateExceeded(Exception):
    def __init__(self, retry_after):
        self.retry_after = max(1, int(retry_after))


def _require(ok):
    if not ok:
        raise Refused()


def _response(detail, code, status):
    result = JsonResponse({"detail": detail, "code": code}, status=status)
    result["Cache-Control"] = "no-store"
    result["X-Content-Type-Options"] = "nosniff"
    return result


def _unique(pairs):
    out = {}
    for key, value in pairs:
        _require(key not in out)
        out[key] = value
    return out


def _json(data):
    return json.loads(data.decode("utf-8"), object_pairs_hook=_unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(Refused()))


def _decode(value, maximum):
    _require(type(value) is str and 0 < len(value) <= maximum
             and _B64.fullmatch(value) is not None)
    decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    _require(base64.urlsafe_b64encode(decoded).rstrip(b"=").decode("ascii") == value)
    return decoded


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise Refused()


def _verify_relay(request):
    # No client-selected issuer/key URL, dynamic discovery, redirect or token
    # forwarding to JWKS. Configuration requires a reviewed immutable source.
    config = settings.D1_REGISTRATION_RELAY
    token = request.headers.get("X-Iamina-D1-Relay-Oidc")
    _require(type(token) is str and 0 < len(token) <= 8192)
    pieces = token.split(".")
    _require(len(pieces) == 3)
    header = _json(_decode(pieces[0], 1024))
    claims = _json(_decode(pieces[1], 6000))
    sig = _decode(pieces[2], 1024)
    _require(type(header) is dict and set(header) == {"alg", "kid", "typ"}
             and header["alg"] == "RS256" and header["typ"] == "JWT"
             and type(header["kid"]) is str and _KID.fullmatch(header["kid"]) is not None
             and type(claims) is dict)
    required = {"iss": config["issuer"], "aud": config["audience"],
                "sub": config["subject"], "owner_id": config["owner_id"],
                "project_id": PROJECT_ID, "deployment_id": config["deployment_id"],
                "environment": "production"}
    _require(all(claims.get(k) == v for k, v in required.items()))
    iat, nbf, exp = (claims.get(k) for k in ("iat", "nbf", "exp"))
    now = int(time.time())
    _require(all(type(v) is int for v in (iat, nbf, exp))
             and iat <= now + 5 and nbf <= now + 5 and nbf >= iat - 5
             and now < exp and 0 < exp - iat <= 7200)
    url = urlsplit(config["jwks_url"])
    _require(config["owner_id"] == "team_NNhXPDOIfjGNBcn253btpyk0"
             and config["jwks_url"] == config["issuer"] + "/.well-known/jwks"
             and url.scheme == "https" and url.netloc == "oidc.vercel.com"
             and not url.query and not url.fragment)
    # Explicit pinned CA/hostname/minimum TLS, no environment proxy or redirect.
    from core.d1_protected_tls_policy import jwks_context
    opener = build_opener(ProxyHandler({}), _NoRedirect(),
                          HTTPSHandler(context=jwks_context(settings.D1_REGISTRATION_CA_PATH)))
    with opener.open(Request(config["jwks_url"], headers={"Accept":"application/json"}), timeout=5) as response:
        _require(response.status == 200)
        raw = response.read(65537)
    _require(0 < len(raw) <= 65536)
    keyset = _json(raw)
    _require(type(keyset) is dict and type(keyset.get("keys")) is list
             and len(keyset["keys"]) <= 64)
    matches = [k for k in keyset["keys"] if type(k) is dict and k.get("kid") == header["kid"]]
    _require(len(matches) == 1)
    key = matches[0]
    _require(key.get("kty") == "RSA" and key.get("alg", "RS256") == "RS256"
             and key.get("use", "sig") == "sig")
    n = int.from_bytes(_decode(key.get("n"), 1024), "big")
    e = int.from_bytes(_decode(key.get("e"), 16), "big")
    _require(2048 <= n.bit_length() <= 4096 and e == 65537)
    rsa.RSAPublicNumbers(e, n).public_key().verify(
        sig, (pieces[0] + "." + pieces[1]).encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    _require(int(time.time()) < exp)
    raw_ip = request.headers.get("X-Iamina-D1-Relay-Ip")
    _require(type(raw_ip) is str and len(raw_ip) <= 64 and "%" not in raw_ip
             and raw_ip == raw_ip.strip() and "," not in raw_ip)
    return ipaddress.ip_address(raw_ip).compressed


def _configured(request):
    _require(HTTP_BINDING_APPROVED is True
             and getattr(settings, "D1_REGISTRATION_HTTP_ENABLED", False) is True
             and settings.IAMINA_D1_HTTP_MODE == "admission"
             and settings.IAMINA_D1_WEB_ORIGIN == ORIGIN
             and request.method in {"GET", "POST"}
             and request.path == request.path_info
             and (request.method, request.path) in ROUTES
             and (request.path != REGISTER or getattr(settings, "D1_NATIVE_REVIEW_ENABLED", False) is not True)
             and request.is_secure() and request.META.get("wsgi.url_scheme") == "https"
             and getattr(settings, "USE_X_FORWARDED_HOST", False) is False
             and request.META.get("HTTP_HOST") == settings.D1_REGISTRATION_BACKEND_HOST
             and request.get_host() == settings.D1_REGISTRATION_BACKEND_HOST
             and request.headers.get("Origin") == ORIGIN
             and not request.META.get("QUERY_STRING")
             and request.headers.get("Authorization") is None
             and not getattr(request, "_dont_enforce_csrf_checks", False)
             and settings.SESSION_COOKIE_NAME not in request.COOKIES
             and set(request.COOKIES) <= {"csrftoken"}
             and not getattr(getattr(request, "user", None), "is_authenticated", False))
    _require(settings.CSRF_COOKIE_NAME == "csrftoken"
             and settings.CSRF_COOKIE_SECURE is True
             and settings.CSRF_COOKIE_HTTPONLY is True
             and settings.CSRF_COOKIE_SAMESITE == "Strict"
             and settings.CSRF_COOKIE_PATH == "/"
             and settings.CSRF_COOKIE_DOMAIN is None
             and settings.CSRF_USE_SESSIONS is False)
    return _verify_relay(request)


def _csrf_check(request):
    # This dedicated first middleware path never enters the legacy API/view
    # parser or its bearer CSRF exemptions. Invoke Django's ordinary check.
    _require(not getattr(request, "csrf_processing_done", False))
    middleware = CsrfViewMiddleware(lambda req: None)
    middleware.process_request(request)
    def nonexempt(req):
        return None
    _require(middleware.process_view(request, nonexempt, (), {}) is None
             and getattr(request, "csrf_processing_done", False) is True)
    return middleware


def _rate_identity(connection):
    identity = RATE_ROLE_OID
    _require(type(identity) is int and identity > 0
             and connection.alias == RATE_ALIAS and connection.vendor == "postgresql"
             and connection.in_atomic_block and not connection.get_autocommit())
    p = connection.connection.get_dsn_parameters()
    _require(p.get("host") == settings.D1_REGISTRATION_DIRECT_HOST
             and p.get("dbname") == "neondb" and p.get("user") == RATE_ROLE
             and p.get("port") == "5432" and p.get("sslmode") == "verify-full"
             and p.get("sslrootcert") == settings.D1_REGISTRATION_CA_PATH
             and p.get("channel_binding") == "require"
             and p.get("ssl_min_protocol_version") == "TLSv1.2" and p.get("gssencmode") == "disable"
             and negotiated_tls_ok(connection.connection.info))
    with connection.cursor() as cursor:
        cursor.execute("""SELECT CURRENT_USER,SESSION_USER,
            pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid,
            pg_catalog.to_regrole(pg_catalog.quote_ident(SESSION_USER))::oid,
            pg_catalog.current_database(), NOT pg_catalog.pg_is_in_recovery(),
            pg_catalog.current_setting('session_replication_role')""")
        _require(cursor.fetchone() == (RATE_ROLE,RATE_ROLE,identity,identity,"neondb",True,"origin"))
        cursor.execute("""SELECT rolcanlogin,rolsuper,rolinherit,rolcreaterole,rolcreatedb,
            rolreplication,rolbypassrls FROM pg_catalog.pg_roles WHERE oid=%s""", [identity])
        _require(cursor.fetchone() == (True,False,False,False,False,False,False))
        from core.d1_registration_runtime_role import verify_runtime_registration_role
        _require(verify_runtime_registration_role(cursor, RATE_ROLE) == RATE_ROLE_OID)
        # Reuse the actual acquired migration's exact rate-table/policy comparator.
        module = import_module("core.migrations.0033_d1_registrar_rate_acl")
        _require(module.BOUND_REVISION_APPROVED is True)
        if getattr(settings, "D1_NATIVE_REVIEW_ENABLED", False) is True:
            from core.d1_native_rate_contract import verify_rate_scope_catalog
            verify_rate_scope_catalog(cursor, identity)
        else:
            module._rate_table(cursor, True, identity)


def _consume(scope, key_hash):
    if getattr(settings, "D1_NATIVE_REVIEW_ENABLED", False) is True:
        from core.d1_native_rate_contract import RULES
        rules = RULES
    else:
        rules = {"register_ip": (10, 3600), "register_account": (5, 3600)}
    _require(scope in rules and re.fullmatch(r"[0-9a-f]{64}", key_hash) is not None)
    limit, window_seconds = rules[scope]
    _require(RATE_ALIAS in connections and RATE_ALIAS != "default")
    connection = connections[RATE_ALIAS]
    _require(not connection.in_atomic_block and connection.get_autocommit())
    now = timezone.now()
    with transaction.atomic(using=RATE_ALIAS, durable=True):
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            cursor.execute("SHOW transaction_isolation")
            _require(cursor.fetchone() == ("read committed",))
        _rate_identity(connection)
        bucket, _ = AuthAbuseBucket.objects.using(RATE_ALIAS).select_for_update().get_or_create(
            scope=scope, key_hash=key_hash, defaults={"window_started_at":now,"count":0})
        end = bucket.window_started_at + timedelta(seconds=window_seconds)
        if now >= end:
            bucket.window_started_at = now
            bucket.count = 0
            end = now + timedelta(seconds=window_seconds)
        if bucket.count >= limit:
            raise RateExceeded(math.ceil((end - now).total_seconds()))
        bucket.count += 1
        bucket.save(using=RATE_ALIAS, update_fields=("count","window_started_at","updated_at"))


def admission_matches(request, identity):
    marker = getattr(request, "_d1_registration_admission", None)
    return (type(marker) is tuple and len(marker) == 3 and marker[0] is _MARKER
            and hmac.compare_digest(marker[1], hashlib.sha256(request.body).digest())
            and hmac.compare_digest(marker[2], hashlib.sha256(identity.encode("utf-8")).digest()))


def handle(request):
    middleware = None
    try:
        client_ip = _configured(request)
        if request.method == "GET":
            _require(not request.META.get("CONTENT_LENGTH") or request.META["CONTENT_LENGTH"] == "0")
            _require(request.headers.get("X-CSRFToken") is None)
            middleware = CsrfViewMiddleware(lambda req: None)
            middleware.process_request(request)
            phase = "native" if getattr(settings, "D1_NATIVE_REVIEW_ENABLED", False) is True else "registration"
            result = JsonResponse({"csrfToken":get_token(request),"phase":phase})
            result["Cache-Control"] = "no-store"
            result["X-Content-Type-Options"] = "nosniff"
            return middleware.process_response(request, result)
        # Charge each authenticated relay POST before body/CSRF validation.
        _consume("register_ip", _hash_identifier("ip", client_ip))
        # Strict bound before body materialization, parsers and hashing work.
        declared = request.META.get("CONTENT_LENGTH")
        _require(type(declared) is str and re.fullmatch(r"[1-9][0-9]{0,3}", declared) is not None
                 and 0 < int(declared) <= _MAX_BODY
                 and request.META.get("CONTENT_TYPE") == "application/json"
                 and request.headers.get("Content-Encoding") is None
                 and request.headers.get("Transfer-Encoding") is None)
        csrf_cookie = request.COOKIES.get("csrftoken")
        csrf_token = request.headers.get("X-CSRFToken")
        _require(type(csrf_cookie) is str and re.fullmatch(r"[A-Za-z0-9]{32}", csrf_cookie)
                 and type(csrf_token) is str and re.fullmatch(r"[A-Za-z0-9]{64}", csrf_token))
        # For JSON, Django's CSRF middleware checks X-CSRFToken, not the body.
        middleware = _csrf_check(request)
        body = request.body
        _require(type(body) is bytes and len(body) == int(declared))
        try:
            payload = _json(body)
            _require(type(payload) is dict)
            email = payload.get("email")
            _require(type(email) is str)
            normalized = email.strip().lower()
            _require(0 < len(normalized) <= 254 and "\x00" not in normalized)
            normalized.encode("utf-8")
        except (ValueError, UnicodeError, Refused):
            return _response("Registration refused.", "D1_REGISTRATION_REFUSED", 400)
        _consume("register_account", _hash_identifier("account", normalized))
        from core.d1_registrar_service import (RegistrationInput, protected_email_allowed, register_protected_native,
             RegistrationRefused, RegistrationExisting, RegistrationOutcomeUnverified,
             RegistrationCommittedSignInUnavailable)
        if not protected_email_allowed(normalized):
            return _response("Registration refused.", "D1_REGISTRATION_REFUSED", 400)
        try:
            data = RegistrationInput.model_validate(payload)
            request._d1_registration_admission = (_MARKER, hashlib.sha256(body).digest(),
                                                hashlib.sha256(normalized.encode("utf-8")).digest())
            result = JsonResponse(register_protected_native(request, data))
            result["Cache-Control"] = "no-store"
            result["X-Content-Type-Options"] = "nosniff"
            return result
        except RegistrationExisting:
            return _response("Account already exists.", "D1_EXISTING_IDENTITY", 409)
        except (RegistrationRefused, ValidationError):
            return _response("Registration refused.", "D1_REGISTRATION_REFUSED", 400)
        except RegistrationCommittedSignInUnavailable:
            return _response("Account created; sign in or recover.", "D1_REGISTRATION_COMMITTED_SIGNIN_UNAVAILABLE", 503)
        except RegistrationOutcomeUnverified:
            return _response("Registration outcome unverified; sign in or recover.", "D1_REGISTRATION_OUTCOME_UNVERIFIED", 503)
        finally:
            if hasattr(request, "_d1_registration_admission"):
                del request._d1_registration_admission
    except RateExceeded as exc:
        response = _response("Too many authentication attempts. Try again later.", "auth_rate_limited", 429)
        response["Retry-After"] = str(exc.retry_after)
        return response
    except (Refused, RequestDataTooBig):
        return _response("Registration refused.", "D1_REGISTRATION_REFUSED", 403)
    except Exception:
        # No exception contents, credentials, body, token, IP or identity logged.
        return _response("Registration outcome unverified; sign in or recover.", "D1_REGISTRATION_OUTCOME_UNVERIFIED", 503)
