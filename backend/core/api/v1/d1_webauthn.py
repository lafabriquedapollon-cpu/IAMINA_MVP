"""Opt-in native WebAuthn HTTP proof. Never a vault admission or PRF grant."""
import base64

from django.conf import settings
from django.core.exceptions import RequestDataTooBig, SuspiciousOperation
from django.db import DatabaseError, connection
from django.http import UnreadablePostError

from core.api.v1.d1_session import _decode, _origin, _payload, _reply, _require
from core.auth_abuse import AuthRateLimitExceeded, enforce_d1_probe_account, enforce_d1_probe_ip
from core.d1_session_proof import SessionProofRefused, _native_identity
from core.d1_webauthn_identity import (
    begin_assertion, begin_enrollment, finish_assertion, finish_enrollment,
)
from core.d1_webauthn_verifier import WebAuthnRefused
from core.native_auth import NativeTokenError, verify_native_token

MAX_FINISH = 98304
MAX_CREDENTIAL = 32768


def _refused(status=403):
    return _reply({"error": {"code": "D1_WEBAUTHN_HTTP_REFUSED", "retryable": False}}, status)


def _b64(value):
    return None if value is None else base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _handle(request, *, start, enrollment):
    if (getattr(settings, "IAMINA_D1_HTTP_MODE", None) != "admission"
            or getattr(settings, "IAMINA_D1_WEBAUTHN_HTTP_ENABLED", False) is not True):
        return _refused(404)
    if request.method != "POST":
        return _refused(405)
    try:
        _require(connection.vendor == "postgresql" and connection.get_autocommit()
                 and not connection.in_atomic_block)
        origin = _origin(request)
        _require(request.path == request.path_info and not request.META.get("QUERY_STRING"))
        enforce_d1_probe_ip(request)
        auth = request.headers.get("Authorization", "")
        _require(type(auth) is str and auth.startswith("Bearer iamina.")
                 and len(auth) <= 4103 and auth.isascii() and auth == auth.strip())
        token = auth[7:]
        _native_identity(token)
        user = verify_native_token(token)
        _require(settings.SESSION_COOKIE_NAME not in request.COOKIES
                 and not getattr(getattr(request, "user", None), "is_authenticated", False))
        enforce_d1_probe_account(user.pk)
        if start:
            data = _payload(request, {"password"})
            options = (begin_enrollment if enrollment else begin_assertion)(
                token, data["password"], origin=origin)
            return _reply({"ceremonyId": options.ceremony_id,
                           "createChallenge": _b64(options.create_challenge),
                           "proofChallenge": _b64(options.proof_challenge),
                           "userHandle": _b64(options.user_handle),
                           "credentialId": _b64(options.credential_id),
                           "admissionAuthorized": False})
        fields = {"ceremonyId", "assertion"}
        if enrollment:
            fields.add("registration")
        data = _payload(request, fields, maximum=MAX_FINISH)
        assertion = _decode(data["assertion"], MAX_CREDENTIAL)
        if enrollment:
            registration = _decode(data["registration"], MAX_CREDENTIAL)
            result = finish_enrollment(token, data["ceremonyId"], registration, assertion,
                                       origin=origin)
        else:
            result = finish_assertion(token, data["ceremonyId"], assertion, origin=origin)
        _require(result is True)
        return _reply({"proofVerified": True, "admissionAuthorized": False})
    except AuthRateLimitExceeded as exc:
        response = _refused(429)
        response["Retry-After"] = str(exc.retry_after)
        return response
    except (SessionProofRefused, WebAuthnRefused, NativeTokenError, RequestDataTooBig,
            UnreadablePostError, SuspiciousOperation, DatabaseError, ValueError,
            TypeError, OverflowError, RecursionError):
        return _refused()


def enroll_begin(request):
    return _handle(request, start=True, enrollment=True)


def enroll_finish(request):
    return _handle(request, start=False, enrollment=True)


def assert_begin(request):
    return _handle(request, start=True, enrollment=False)


def assert_finish(request):
    return _handle(request, start=False, enrollment=False)
