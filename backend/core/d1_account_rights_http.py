"""Dormant raw rights dispatcher; attach only at shared first Review middleware.
No Ninja/session/default auth, no independently selected URL or proxy headers."""
import re
from uuid import UUID
from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from ninja.errors import HttpError

from core.d1_registration_http import _json
from core import account_rights_product as rights

MAX_BODY=4096

def _reply(payload,status=200):
    result=JsonResponse(payload,status=status)
    result["Cache-Control"]="no-store"
    result["X-Content-Type-Options"]="nosniff"
    return result

def _refuse(status=503,code="RIGHTS_REQUEST_REFUSED"):
    return _reply({"code":code,"detail":"Rights operation unavailable or refused."},status)

def matches(request):
    # Dispatch any exact rights path regardless of method, so wrong verb is refused
    # rather than falling through to legacy routing or an alternate parser.
    return request.path_info in {path for _,path in rights.RIGHTS_ROUTES}

def _payload(request):
    declared=request.META.get("CONTENT_LENGTH")
    if not (type(declared) is str and re.fullmatch(r"[1-9][0-9]{0,3}",declared)
            and int(declared)<=MAX_BODY and request.META.get("CONTENT_TYPE")=="application/json"
            and request.headers.get("Content-Encoding") is None
            and request.headers.get("Transfer-Encoding") is None):
        raise HttpError(400,"RIGHTS_BODY_REFUSED")
    try: body=request.body
    except RequestDataTooBig: raise HttpError(400,"RIGHTS_BODY_REFUSED") from None
    if len(body)!=int(declared): raise HttpError(400,"RIGHTS_BODY_REFUSED")
    try: data=_json(body)   # reviewed duplicate-key/nonfinite/UTF-8 strict parser
    except Exception: raise HttpError(400,"RIGHTS_BODY_REFUSED") from None
    if type(data) is not dict: raise HttpError(400,"RIGHTS_BODY_REFUSED")
    return data

def handle(request):
    try:
        if (request.method,request.path_info) not in rights.RIGHTS_ROUTES:
            return _refuse(405,"RIGHTS_METHOD_REFUSED")
        admission=rights._admitted(request)  # exact relay/host/bearer transport before body
        data=_payload(request)
        action=request.path_info.rsplit("/",1)[-1]
        if action in ('erase','erase-evidence'):
            from core import d1_erasure_r2_http as r2
            if r2.HTTP_BINDING_APPROVED is True:
                return r2.handle_authenticated(request,admission,data)
            if action=='erase-evidence':
                return _refuse(503,'ERASURE_POLICY_AND_PROVIDER_EVIDENCE_REQUIRED')
        if action=="status":
            if set(data)!={"operation_id"} or type(data["operation_id"]) is not str:
                raise HttpError(400,"RIGHTS_BODY_REFUSED")
            try: ident=UUID(data["operation_id"])
            except ValueError: raise HttpError(400,"RIGHTS_BODY_REFUSED") from None
            if str(ident)!=data["operation_id"]: raise HttpError(400,"RIGHTS_BODY_REFUSED")
            return _reply(rights.rights_status(request,admission,ident))
        fields={"password","first_name","last_name"} if action=="rectify-names" else {"password"}
        if set(data)!=fields or type(data["password"]) is not str or not 1<=len(data["password"])<=1024:
            raise HttpError(400,"RIGHTS_BODY_REFUSED")
        password=data["password"]  # never echo, log or persist; no cookie/session authority
        funcs={"access":rights.metadata_access,"export-metadata":rights.export_account_metadata,
               "withdraw-consent":rights.withdraw_consented,"erase":rights.erase_account}
        if action=="rectify-names":
            if type(data["first_name"]) is not str or type(data["last_name"]) is not str:
                raise HttpError(400,"RIGHTS_BODY_REFUSED")
            return _reply(rights.rectify_names(request,admission,password,data["first_name"],data["last_name"]))
        return _reply(funcs[action](request,admission,password))
    except HttpError as exc:
        # Only stable, source-defined labels; never echo arbitrary exception text.
        code=getattr(exc,"message",None)
        if exc.status_code not in (400,401,403,404,409,422,429,503) or type(code) is not str or not re.fullmatch(r"[A-Z_]{1,80}",code):
            return _refuse()
        return _refuse(exc.status_code,code)
    except Exception:
        return _refuse()
