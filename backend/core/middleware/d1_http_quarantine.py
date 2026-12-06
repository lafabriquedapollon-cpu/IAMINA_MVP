"""D1 preparatory HTTP quarantine, not a provisioning authority.

The server configuration, not request headers, selects the mode. This is
a deny-by-default boundary for this Django deployment only. It cannot
revoke offline storage, old deployments, direct database access, or
in-flight work on another instance. No patient activation is authorized.
"""
from django.conf import settings
from django.http import JsonResponse

_ALLOWED = frozenset({
    ("GET", "/api/v1/health"),
    ("POST", "/api/v1/auth/logout"),
})


# A separately gated, nonclinical cutover transport. No vault admission yet.
# Account rights must not depend on a successful possession probe.
_ADMISSION = _ALLOWED | frozenset({
    ("POST", "/api/v1/auth/login"),
    ("DELETE", "/api/v1/account/consent"),
    ("DELETE", "/api/v1/account"),
    ("POST", "/api/v1/d1/session/begin"),
    ("POST", "/api/v1/d1/session/finish"),
})


_WEBAUTHN = frozenset({
    ("POST", "/api/v1/d1/webauthn/enroll/begin"),
    ("POST", "/api/v1/d1/webauthn/enroll/finish"),
    ("POST", "/api/v1/d1/webauthn/assert/begin"),
    ("POST", "/api/v1/d1/webauthn/assert/finish"),
})

class D1HttpQuarantineMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        mode = getattr(settings, "IAMINA_D1_HTTP_MODE", None)
        if mode == "legacy":
            return self.get_response(request)
        # No prefix matching, redirects, request-supplied mode, method
        # overrides or identity exceptions. Unknown configuration denies all.
        if (mode == "quarantine"
                and request.path == request.path_info
                and (request.method, request.path_info) in _ALLOWED):
            return self.get_response(request)
        if (mode == "admission"
                and request.path == request.path_info
                and ((request.method, request.path_info) in _ADMISSION
                     or (getattr(settings, "IAMINA_D1_WEBAUTHN_HTTP_ENABLED", False) is True
                         and (request.method, request.path_info) in _WEBAUTHN))):
            response = self.get_response(request)
            response["Cache-Control"] = "no-store"
            response["X-Content-Type-Options"] = "nosniff"
            return response
        response = JsonResponse(
            {"error": {"code": "D1_HTTP_QUARANTINE", "retryable": False}},
            status=503,
        )
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
