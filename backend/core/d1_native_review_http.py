"""Trusted Review native login, logout and exact R6 lifecycle ingress, dormant."""
from __future__ import annotations

import re
from django.conf import settings
from django.core.exceptions import RequestDataTooBig, SuspiciousOperation
from django.db import DatabaseError
from django.http import UnreadablePostError
from core.api.v1.d1_session import _decode, _payload, _reply
from core.api.v1.d1_webauthn import MAX_CREDENTIAL, MAX_FINISH, _b64
from core.auth_abuse import _hash_identifier
from core.d1_native_review_auth import (
    NativeCredentialRefused, native_login, native_logout, normalized_login,
    verified_owner_for_rate,
)
from core.d1_native_review_db import NativeReviewRefused, native_review_enabled
from core.d1_product_initial import (begin_product_initial, finish_product_initial,
    begin_product_open, finish_product_open)
from core.d1_registration_http import (
    HTTP_BINDING_APPROVED, ORIGIN, RateExceeded, Refused, _consume,
    _csrf_check, _verify_relay,
)
from core.d1_session_proof import SessionProofRefused
from core.d1_webauthn_identity import begin_enrollment, finish_enrollment
from core.d1_webauthn_verifier import WebAuthnRefused

NATIVE_HTTP_APPROVED = True
LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
ENROLL = "/api/v1/d1/webauthn/enroll"
INITIAL = "/api/v1/d1/product/initial"
OPEN = "/api/v1/d1/product/open"
ROUTES = frozenset(("POST", p) for p in (
    LOGIN,LOGOUT,ENROLL+"/begin",ENROLL+"/finish",
    INITIAL+"/begin",INITIAL+"/finish",OPEN+"/begin",OPEN+"/finish"))


def _need(ok):
    if not ok:
        raise Refused()


def _transport(request, *, routes, login=False):
    # Callers supply a fixed internal frozenset, never a request-selected URL.
    _need(NATIVE_HTTP_APPROVED is True and HTTP_BINDING_APPROVED is True
          and native_review_enabled() and settings.D1_REGISTRATION_HTTP_ENABLED is True
          and settings.IAMINA_D1_HTTP_MODE=="admission" and settings.IAMINA_D1_WEB_ORIGIN==ORIGIN
          and type(routes) is frozenset and request.method=="POST"
          and request.path==request.path_info and (request.method,request.path) in routes
          and request.is_secure() and request.META.get("wsgi.url_scheme")=="https"
          and getattr(settings,"USE_X_FORWARDED_HOST",False) is False
          and request.META.get("HTTP_HOST")==settings.D1_REGISTRATION_BACKEND_HOST
          and request.get_host()==settings.D1_REGISTRATION_BACKEND_HOST
          and request.headers.get("Origin")==ORIGIN and not request.META.get("QUERY_STRING")
          and not getattr(getattr(request,"user",None),"is_authenticated",False)
          and not getattr(request,"_dont_enforce_csrf_checks",False)
          and not getattr(request,"csrf_processing_done",False)
          and request.headers.get("Content-Encoding") is None
          and request.headers.get("Transfer-Encoding") is None
          and settings.SESSION_COOKIE_NAME not in request.COOKIES)
    if login:
        _need(request.path==LOGIN and request.headers.get("Authorization") is None
              and set(request.COOKIES)=={"csrftoken"}
              and settings.CSRF_COOKIE_NAME=="csrftoken" and settings.CSRF_COOKIE_SECURE is True
              and settings.CSRF_COOKIE_HTTPONLY is True and settings.CSRF_COOKIE_SAMESITE=="Strict"
              and settings.CSRF_COOKIE_PATH=="/" and settings.CSRF_COOKIE_DOMAIN is None
              and settings.CSRF_USE_SESSIONS is False)
    else:
        _need(not request.COOKIES and request.headers.get("X-CSRFToken") is None)
    return _verify_relay(request)


def _bearer(request):
    auth=request.headers.get("Authorization","")
    _need(type(auth) is str and len(auth)<=4103 and auth.isascii() and auth==auth.strip()
          and auth.startswith("Bearer iamina.") and len(auth)>14)
    return auth[7:]


def _bound(request, maximum):
    declared=request.META.get("CONTENT_LENGTH")
    _need(type(declared) is str and re.fullmatch(r"[1-9][0-9]{0,4}",declared)
          and int(declared)<=maximum and request.META.get("CONTENT_TYPE")=="application/json")


def _refused(status=403):
    return _reply({"error":{"code":"D1_NATIVE_HTTP_REFUSED","retryable":False}},status)


def handle(request):
    try:
        path=request.path
        ip=_transport(request,routes=ROUTES,login=path==LOGIN)
        if path==LOGIN:
            _consume("login_ip",_hash_identifier("ip",ip))
            _bound(request,4096)
            cookie=request.COOKIES.get("csrftoken")
            csrf=request.headers.get("X-CSRFToken")
            _need(type(cookie) is str and re.fullmatch(r"[A-Za-z0-9]{32}",cookie)
                  and type(csrf) is str and re.fullmatch(r"[A-Za-z0-9]{64}",csrf))
            _csrf_check(request)
            email,password=normalized_login(_payload(request,{"email","password"}))
            _consume("login_account",_hash_identifier("account",email))
            try:
                return _reply(native_login(email,password))
            except NativeCredentialRefused:
                return _reply({"detail":"Invalid authentication credential"},401)
        if path==LOGOUT:
            # Revocation must not be prevented by exhausted proof quota.
            # No legacy/default session or arbitrary data is passed.
            _bound(request,4096)
            _payload(request,set())
            return _reply(native_logout(_bearer(request)))
        _consume("d1_probe_ip",_hash_identifier("ip",ip))
        token=_bearer(request)
        owner=verified_owner_for_rate(token)
        _consume("d1_probe_account",_hash_identifier("account",str(owner)))
        start=path.endswith("/begin")
        enrollment=path.startswith(ENROLL+"/")
        initial=path.startswith(INITIAL+"/")
        if start:
            _bound(request,4096)
            data=_payload(request,{"password"})
            if enrollment:
                options=begin_enrollment(token,data["password"],origin=ORIGIN)
                return _reply({"ceremonyId":options.ceremony_id,
                    "createChallenge":_b64(options.create_challenge),
                    "proofChallenge":_b64(options.proof_challenge),
                    "userHandle":_b64(options.user_handle),
                    "credentialId":_b64(options.credential_id),"admissionAuthorized":False})
            options=(begin_product_initial if initial else begin_product_open)(
                token,data["password"],origin=ORIGIN)
            _need(options.create_challenge is None and options.credential_id is not None)
            return _reply({"ceremonyId":options.ceremony_id,
                "proofChallenge":_b64(options.proof_challenge),
                "userHandle":_b64(options.user_handle),
                "credentialId":_b64(options.credential_id),"admissionAuthorized":False})
        _bound(request,MAX_FINISH)
        fields={"ceremonyId","assertion"}
        if enrollment:
            fields.add("registration")
        data=_payload(request,fields,maximum=MAX_FINISH)
        assertion=_decode(data["assertion"],MAX_CREDENTIAL)
        if enrollment:
            result=finish_enrollment(token,data["ceremonyId"],
                _decode(data["registration"],MAX_CREDENTIAL),assertion,origin=ORIGIN)
            _need(result is True)
            return _reply({"proofVerified":True,"admissionAuthorized":False})
        receipt=(finish_product_initial if initial else finish_product_open)(
            token,data["ceremonyId"],assertion,origin=ORIGIN)
        _need(receipt.owner==owner and receipt.origin==ORIGIN
              and receipt.ceremony_id==data["ceremonyId"] and receipt.initial_consumed_now is initial)
        # Same exact R6 receipt, no grant or PRF material/server claim of local storage.
        return _reply({"productLifecycleVerified":True,"admissionAuthorized":False,
            "owner":receipt.owner,"profileAnchor":receipt.profile_anchor,"origin":receipt.origin,
            "sessionDigest":receipt.session_digest,"credentialDigest":receipt.credential_digest,
            "bindingDigest":receipt.binding_digest,"ceremonyId":receipt.ceremony_id,
            "operationId":receipt.operation_id,"initialConsumedNow":receipt.initial_consumed_now})
    except RateExceeded as exc:
        response=_refused(429)
        response["Retry-After"]=str(exc.retry_after)
        return response
    except (NativeReviewRefused,DatabaseError):
        return _refused(503)
    except (Refused,NativeCredentialRefused,SessionProofRefused,WebAuthnRefused,
            RequestDataTooBig,UnreadablePostError,SuspiciousOperation,ValueError,
            TypeError,OverflowError,RecursionError):
        return _refused()
    except Exception:
        # No user identity, token, password, PRF or underlying exception logging.
        # An uncertain state transition is never success and never auto retried.
        return _refused(503)
