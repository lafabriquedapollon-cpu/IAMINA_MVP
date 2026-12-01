"""Real native-login HTTP transport, non-authorizing and default denied.

A proof of a session key is NOT a WebAuthn/PRF credential, freshness receipt,
vault lease, or permission to read or write clinical data. The cutover mode
allows only this probe and the explicitly enumerated nonclinical routes.
Origin is a browser request constraint, not an authenticator attestation.
No hosted activation until the trusted TLS/proxy path is qualified.
"""
import base64
import binascii
import json
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import RequestDataTooBig, SuspiciousOperation
from django.db import DatabaseError, connection
from django.http import JsonResponse, UnreadablePostError

from core.auth_abuse import (
    AuthRateLimitExceeded, enforce_d1_probe_account, enforce_d1_probe_ip,
)
from core.d1_session_proof import (
    SessionProofRefused, begin_http_native_session_probe,
    verify_http_native_session_probe,
)
from core.native_auth import NativeTokenError, verify_native_token

_MAX_BODY = 4096
_B64 = re.compile(r"[A-Za-z0-9_-]+")
_HEX = re.compile(r"[0-9a-f]{64}")
_HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?")


def _reply(data, status=200):
    response = JsonResponse(data, status=status)
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _refused(status=403):
    return _reply({"error": {"code": "D1_SESSION_HTTP_REFUSED", "retryable": False}},
                  status)


def _require(ok):
    if not ok:
        raise SessionProofRefused("D1_SESSION_HTTP_REFUSED")


def _origin(request):
    configured = getattr(settings, "IAMINA_D1_WEB_ORIGIN", "")
    _require(type(configured) is str and configured.isascii()
             and 0 < len(configured) <= 255)
    try:
        parsed = urlsplit(configured)
        port = parsed.port
        host = parsed.hostname or ""
        _require(parsed.scheme == "https" and _HOST.fullmatch(host) is not None
                 and not parsed.username and not parsed.password
                 and not parsed.path and not parsed.query and not parsed.fragment
                 and (port is None or 0 < port < 65536))
        canonical = "https://" + host + (f":{port}" if port not in (None, 443) else "")
    except (ValueError, TypeError):
        raise SessionProofRefused("D1_SESSION_HTTP_REFUSED") from None
    # Never accept a header that merely *claims* TLS. Require actual WSGI
    # transport metadata, and the exact server-configured browser origin.
    _require(configured == canonical and request.headers.get("Origin") == canonical
             and request.META.get("wsgi.url_scheme") == "https" and request.is_secure())
    return canonical


def _no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result)
        result[key] = value
    return result


def _payload(request, keys, *, maximum=_MAX_BODY):
    _require(request.META.get("CONTENT_TYPE") == "application/json")
    length = request.META.get("CONTENT_LENGTH", "")
    _require(type(length) is str and re.fullmatch(r"[1-9][0-9]{0,4}", length) is not None
             and int(length) <= maximum)
    raw = request.read(int(length) + 1)
    _require(len(raw) == int(length))
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicates)
    except (ValueError, UnicodeError):
        raise SessionProofRefused("D1_SESSION_HTTP_REFUSED") from None
    _require(type(data) is dict and set(data) == keys and
             all(type(value) is str for value in data.values()))
    return data


def _decode(value, maximum):
    _require(type(value) is str and 0 < len(value) <= (maximum * 4 + 2) // 3
             and _B64.fullmatch(value) is not None)
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, binascii.Error):
        raise SessionProofRefused("D1_SESSION_HTTP_REFUSED") from None
    _require(0 < len(raw) <= maximum and
             base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") == value)
    return raw


def _handle(request, *, start):
    if getattr(settings, "IAMINA_D1_HTTP_MODE", None) != "admission":
        return _refused(404)
    if request.method != "POST":
        return _refused(405)
    try:
        _require(connection.vendor == "postgresql" and connection.get_autocommit()
                 and not connection.in_atomic_block)
        origin = _origin(request)
        _require(not request.META.get("QUERY_STRING"))
        # IP budget is persistent even for unauthenticated or malformed calls.
        enforce_d1_probe_ip(request)
        auth = request.headers.get("Authorization", "")
        _require(type(auth) is str and auth.startswith("Bearer iamina.")
                 and len(auth) <= 4103 and auth.isascii() and auth == auth.strip())
        token = auth[7:]
        owner = verify_native_token(token)
        session_user = getattr(request, "user", None)
        _require(session_user is None or not session_user.is_authenticated
                 or session_user.pk == owner.pk)
        enforce_d1_probe_account(owner.pk)
        if start:
            data = _payload(request, {"password", "publicKey"})
            key = _decode(data["publicKey"], 256)
            challenge = begin_http_native_session_probe(
                token, data["password"], key, origin=origin)
            return _reply({"nonce": challenge["nonce"],
                           "message": challenge["message"].decode("ascii"),
                           "admissionAuthorized": False})
        data = _payload(request, {"nonce", "signature"})
        _require(_HEX.fullmatch(data["nonce"]) is not None)
        sig = _decode(data["signature"], 64)
        _require(len(sig) == 64 and verify_http_native_session_probe(
            token, data["nonce"], sig, origin=origin) is True)
        return _reply({"proofVerified": True, "admissionAuthorized": False})
    except AuthRateLimitExceeded as exc:
        response = _refused(429)
        response["Retry-After"] = str(exc.retry_after)
        return response
    except (SessionProofRefused, NativeTokenError, RequestDataTooBig,
            UnreadablePostError, SuspiciousOperation, DatabaseError, ValueError,
            TypeError, OverflowError, RecursionError):
        return _refused()


def begin(request):
    return _handle(request, start=True)


def finish(request):
    return _handle(request, start=False)
