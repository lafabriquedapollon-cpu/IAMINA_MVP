"""R2 exact protected product wire seam, unmounted and disabled.

Authenticated actions use existing rights /erase route AFTER exact _admitted.
Separate post-identity /erase-status route has no IAMINA bearer, cookie or legacy
session and must verify same Review OIDC/Host/Origin plus distinct status rate.
No actual mount until backend+frontend relay exact reviewed changes and ports.
"""
from .d1_erasure_review_contract import ErasureContractRefused,_uuid,_hex64
from . import d1_erasure_r2_service as service

HTTP_BINDING_APPROVED=True
ERASE="/api/v1/account/rights/erase"
STATUS="/api/v1/account/rights/erase-status"
EVIDENCE="/api/v1/account/rights/erase-evidence"
STATUS_ROUTES=frozenset({("POST",STATUS)})

def _need(ok):
    if ok is not True: raise ErasureContractRefused("ERASURE_R2_WIRE_REFUSED")

def _password(value):
    _need(type(value) is str and 1<=len(value)<=1024)
    return value

def parse_authenticated(data):
    _need(type(data) is dict and type(data.get("action")) is str)
    action=data["action"]
    if action=="prepare":
        _need(set(data)=={"action","password","confirmation"})
        _need(data["confirmation"]==service.CONFIRMATION)
        return action,(_password(data["password"]),data["confirmation"])
    _need(action in ("custody","local-disposition"))
    _need(set(data)=={"action","password","operation","receipt"})
    return action,(_password(data["password"]),_uuid(data["operation"]),_uuid(data["receipt"]))

def parse_evidence(data):
    _need(type(data) is dict and set(data)=={"operation","password","kind"})
    _need(data["kind"] in ("STATUS_POSSESSION","LOCAL_DEVICE_INTENT","LOCAL_B_DISPOSITION"))
    return _password(data["password"]),_uuid(data["operation"]),data["kind"]

def parse_status(data):
    _need(type(data) is dict and set(data)=={"operation","status_capability"})
    return _uuid(data["operation"]),_hex64(data["status_capability"])

def handle_authenticated(request,admission,data):
    """Only after existing rights handler's _admitted and strict _payload."""
    from .d1_account_rights_http import _reply,_refuse
    if HTTP_BINDING_APPROVED is not True:
        return _refuse(503,"ERASURE_POLICY_AND_PROVIDER_EVIDENCE_REQUIRED")
    try:
        _need(request.path==request.path_info and request.method=="POST" and request.path in (ERASE,EVIDENCE))
        if request.path==EVIDENCE:
            return _reply(service.retrieve_evidence(request,admission,*parse_evidence(data)))
        action,args=parse_authenticated(data)
        if action=="prepare":
            return _reply(service.prepare_request(request,admission,*args))
        if action=="custody":
            value=service.confirm_custody(request,admission,*args)
            _need(value=="PENDING_LOCAL")
        else:
            value=service.confirm_local_disposition(request,admission,*args)
            _need(value=="PENDING_TERMINAL")
        return _reply({"status":value,"scope":"PROTECTED_DEV"})
    except Exception:
        # Finite error only, no arbitrary exception text or password/token.
        return _refuse(503,"ERASURE_R2_REQUEST_UNAVAILABLE")

def matches_status(request):
    return request.path_info==STATUS

def handle_status(request):
    from .d1_account_rights_http import _payload,_reply,_refuse
    if HTTP_BINDING_APPROVED is not True:
        return _refuse(503,"ERASURE_STATUS_UNAVAILABLE")
    try:
        # Same exact cryptographic OIDC, origin, backend host, TLS and no cookies;
        # no native role access. Bound status adapter independently enforces rate.
        from .d1_native_review_http import _transport
        _need(request.method=="POST" and request.path==request.path_info==STATUS)
        _need(request.headers.get("Authorization") is None)
        _transport(request,routes=STATUS_ROUTES,login=False)
        operation,token=parse_status(_payload(request))
        return _reply(service.status_request(request,operation,token))
    except Exception:
        return _refuse(403,"ERASURE_STATUS_UNAVAILABLE")
