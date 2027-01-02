"""D1 protected-development product rights. No fixture authority, no public/real owner admission."""
from dataclasses import dataclass
from datetime import datetime, timezone as utc_timezone
from importlib import import_module
from uuid import UUID,uuid4
import unicodedata

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connections, transaction, IntegrityError
from django.utils import timezone
from ninja.errors import HttpError

from core.auth_abuse import _hash_identifier, _normalize_identity
from core.native_auth import decode_native_identity, NativeTokenError
from core.models import BasePatientProfile, D1AccountBirth, AIConsentReceipt, AIMediaConsentGrant, AuditLog
from core.models.account_rights_operation import AccountRightsOperation as Op

FIELDS=("ai_consent_given_at","ai_consent_notice_version","ai_consent_notice_hash","ai_consent_notice_locale")
WITHDRAW=("owner","profile_cleared","receipts_revoked","media_grants_revoked","local_commit","audit_confirmed")
RESOURCE="D1ProtectedAccountRights"
DB="d1_rights"
FRONTEND="https://iamina-review.vercel.app"
BACKEND_HOST="iamina-certified-d1-reg-review-achraf-benmoussa-s-projects.vercel.app"
RIGHTS_ROLE="iamina_d1_rights_v1"
NATIVE_ROLE="iamina_d1_native_v1"
RIGHTS_BINDING_APPROVED=True
RIGHTS_ROLE_OID=262267
RIGHTS_ACL_SHA256="eb853fcd0a16034626b489f853781afdca2854fefe232d1fed091085a01071d1"
RIGHTS_ROUTES=frozenset(("POST","/api/v1/account/rights/"+x) for x in ("access","rectify-names","export-metadata","withdraw-consent","status","erase","erase-evidence"))
_MARKER=object()
@dataclass(frozen=True)
class Owner:
    pk:int
    profile_pk:int
    version:int
    session_id:str
    reference:UUID
    relay_ip:str

@dataclass(frozen=True)
class RightsTransport:
    marker:object
    request:object
    refs:dict
    ip:str

def refuse(code,status=503): raise HttpError(status,code)

def _assert_rights_alias():
    db=connections[DB]
    oid=RIGHTS_ROLE_OID
    if (not db.in_atomic_block or db.get_autocommit()
        or getattr(settings,"D1_RIGHTS_RUNTIME_ROLE",None)!=RIGHTS_ROLE or type(oid) is not int or oid<=0
        or getattr(settings,"D1_RIGHTS_RUNTIME_ROLE_OID",None)!=oid
        or type(RIGHTS_ACL_SHA256) is not str or len(RIGHTS_ACL_SHA256)!=64
        or getattr(settings,"D1_RIGHTS_RUNTIME_ACL_SHA256",None)!=RIGHTS_ACL_SHA256
        or getattr(settings,"D1_RIGHTS_RUNTIME_ACL_ADMITTED",False) is not True or db.vendor!="postgresql"):
        refuse("RIGHTS_ROLE_PIN_REQUIRED")
    from core.d1_protected_tls_policy import negotiated_tls_ok
    with db.cursor() as c:
        p=db.connection.get_dsn_parameters()
        if not (p.get("host")==settings.D1_REGISTRATION_DIRECT_HOST and p.get("dbname")=="neondb"
                and p.get("user")==RIGHTS_ROLE and p.get("port")=="5432"
                and p.get("sslmode")=="verify-full" and p.get("sslrootcert")==settings.D1_REGISTRATION_CA_PATH
                and p.get("channel_binding")=="require"
                and p.get("ssl_min_protocol_version")=="TLSv1.2" and p.get("gssencmode")=="disable"
                and negotiated_tls_ok(db.connection.info)):
            refuse("RIGHTS_DB_DSN_REFUSED")
        c.execute("""SELECT CURRENT_USER,SESSION_USER,
            pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid,
            pg_catalog.to_regrole(pg_catalog.quote_ident(SESSION_USER))::oid,
            pg_catalog.current_database(),NOT pg_catalog.pg_is_in_recovery(),
            pg_catalog.current_setting('session_replication_role')""")
        if c.fetchone()!=(RIGHTS_ROLE,RIGHTS_ROLE,oid,oid,"neondb",True,"origin"):
            refuse("RIGHTS_ROLE_REFUSED")
        c.execute("""SELECT rolcanlogin,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls
            FROM pg_catalog.pg_roles WHERE oid=%s""",[oid])
        if c.fetchone()!=(True,False,False,False,False,False,False):
            refuse("RIGHTS_ROLE_REFUSED")
        from core import d1_native_review_db as native_db
        if not (native_db.NATIVE_BINDING_APPROVED is True and native_db.NATIVE_ROLE==NATIVE_ROLE
                and type(native_db.NATIVE_ROLE_OID) is int and native_db.NATIVE_ROLE_OID>0
                and getattr(settings,"D1_RIGHTS_NATIVE_ROLE_OID",None)==native_db.NATIVE_ROLE_OID):
            refuse("NATIVE_ROLE_PIN_REQUIRED")
        # Shared reviewed actual-catalog verifier from combined 0034; literal scope pin
        # is None in this dormant source, no env-only digest or owner connection.
        verifier=native_db.authority_module()
        pair=verifier.verify_runtime_role_catalog(c,RIGHTS_ROLE,oid,native_db.NATIVE_ROLE_OID,oid,RIGHTS_ACL_SHA256)
        return pair

def _admitted(request):
    if not (RIGHTS_BINDING_APPROVED is True
            and getattr(settings,"D1_RIGHTS_PROTECTED_REVIEW",False) is True
            and getattr(settings,"D1_RIGHTS_PRODUCT_ADMITTED",False) is True
            and getattr(settings,"D1_RIGHTS_RUNTIME_LOGIN_RATE_ADMITTED",False) is True
            and getattr(settings,"D1_RIGHTS_NATIVE_ROLE",None)==NATIVE_ROLE
            and getattr(settings,"D1_RIGHTS_OTHER_WRITERS_CLOSED",False) is True
            and DB in connections and not connections[DB].in_atomic_block):
        refuse("RIGHTS_PROTECTED_ADMISSION_REQUIRED")
    if not (settings.D1_REGISTRATION_BACKEND_HOST==BACKEND_HOST
            and settings.IAMINA_D1_WEB_ORIGIN==FRONTEND
            and getattr(settings,"USE_X_FORWARDED_HOST",False) is False
            and request.META.get("HTTP_HOST")==BACKEND_HOST
            and request.get_host()==BACKEND_HOST and request.is_secure()
            and request.META.get("wsgi.url_scheme")=="https"):
        refuse("RIGHTS_BACKEND_HOST_REFUSED")
    from core import d1_native_review_db as native_db
    if not (native_db.NATIVE_BINDING_APPROVED is True and native_db.NATIVE_ROLE==NATIVE_ROLE
            and type(native_db.NATIVE_ROLE_OID) is int and native_db.NATIVE_ROLE_OID>0
            and getattr(settings,"D1_RIGHTS_NATIVE_ROLE_OID",None)==native_db.NATIVE_ROLE_OID):
        refuse("NATIVE_ROLE_PIN_REQUIRED")
    # Shared exact native raw transport cryptographically verifies Review deployment JWT,
    # exact route/HTTPS/origin and authoritative normalized relay IP; no client Origin/IP fallback.
    from core.d1_native_review_http import _transport
    ip=_transport(request,routes=RIGHTS_ROUTES,login=False)
    import ipaddress
    if type(ip) is not str or ipaddress.ip_address(ip).compressed!=ip:
        refuse("RIGHTS_RELAY_IP_REFUSED")
    with transaction.atomic(using=DB,durable=True):
        bound_pair=_assert_rights_alias()
    refs=getattr(settings,"D1_RIGHTS_DEV_OWNER_REFERENCES",None)
    if type(refs) is not dict or len(refs)!=2:
        refuse("RIGHTS_SYNTHETIC_REGISTRY_REQUIRED")
    try:
        keys=[int(k) for k in refs if type(k) is str and k.isdecimal() and str(int(k))==k and int(k)>0]
        values=[UUID(v) for v in refs.values() if type(v) is str]
    except (TypeError,ValueError): refuse("RIGHTS_SYNTHETIC_REGISTRY_REQUIRED")
    if len(keys)!=2 or len(set(keys))!=2 or len(values)!=2 or len(set(values))!=2:
        refuse("RIGHTS_SYNTHETIC_REGISTRY_REQUIRED")
    if type(bound_pair) is not tuple or tuple(sorted((int(k),str(UUID(v))) for k,v in refs.items()))!=bound_pair:
        refuse("RIGHTS_CATALOG_PAIR_MISMATCH")
    return RightsTransport(_MARKER,request,dict(refs),ip)

def _native_owner(request,transport):
    if type(transport) is not RightsTransport or transport.marker is not _MARKER or transport.request is not request:
        refuse("RIGHTS_TRANSPORT_REQUIRED")
    refs=transport.refs
    from core.d1_native_review_http import _bearer
    token=_bearer(request)
    try: ident=decode_native_identity(token,require_session=True)
    except NativeTokenError: refuse("NATIVE_OWNER_REQUIRED",401)
    # Dedicated first middleware: no Django session/cookie/default owner path.
    from core.d1_native_review_auth import verified_owner_for_rate
    if verified_owner_for_rate(token)!=ident.user_id:
        refuse("NATIVE_OWNER_REQUIRED",401)
    # Registry is server-held and attested against newly created fictive IDs; no caller-selected owner.
    try: ref=UUID(refs[str(ident.user_id)])
    except (KeyError,TypeError,ValueError,AttributeError): refuse("RIGHTS_SUBJECT_NOT_ADMITTED",403)
    try:
        p=BasePatientProfile.objects.using(DB).only("id","patient_id","auth_token_version").get(
            patient_id=ident.user_id,auth_token_version=ident.version,patient__is_active=True)
        b=D1AccountBirth.objects.using(DB).only("owner_id","profile_anchor","origin","held").get(owner_id=ident.user_id,
            profile_anchor=p.pk,origin=FRONTEND,held=False)
    except (BasePatientProfile.DoesNotExist,D1AccountBirth.DoesNotExist):
        refuse("NATIVE_OWNER_REQUIRED",401)
    return Owner(ident.user_id,p.pk,ident.version,ident.session_id,ref,transport.ip)

def _same_owner_password(request,owner,password):
    # Reuse exact shared admitted native/rate capability. No password hash under rights role.
    from core.d1_native_review_auth import reauthenticate_owner
    from core.d1_registration_http import _consume, RateExceeded
    u=get_user_model().objects.using(DB).only("id","email").get(pk=owner.pk,is_active=True)
    account=_normalize_identity(u.email)
    if account is None: refuse("RIGHTS_RATE_OWNER_REQUIRED")
    # Same reviewed login scopes/buckets as native login, using provider-attested IP.
    # The cumulative shared comparator extension must be separately admitted; no fallback.
    try:
        _consume("login_ip",_hash_identifier("ip",owner.relay_ip))
        _consume("login_account",_hash_identifier("account",account))
    except RateExceeded: refuse("RIGHTS_REAUTH_RATE_LIMITED",429)
    if type(password) is not str or not 1<=len(password)<=1024:
        refuse("NATIVE_REAUTH_REQUIRED",401)
    from core.d1_native_review_http import _bearer
    token=_bearer(request)
    if reauthenticate_owner(token,password)!=owner.pk:
        refuse("NATIVE_REAUTH_REQUIRED",401)
    return uuid4()

def _locked_owner(owner):
    pair=_assert_rights_alias()
    if type(pair) is not tuple or (owner.pk,str(owner.reference)) not in pair:
        refuse("RIGHTS_CATALOG_PAIR_MISMATCH")
    # Re-check the exact native profile/version and account after credential verification; no get_or_create.
    try:
        u=get_user_model().objects.using(DB).select_for_update().only("id","email","first_name","last_name","date_joined","is_active").get(pk=owner.pk,is_active=True)
        p=BasePatientProfile.objects.using(DB).select_for_update().only("id","patient_id","auth_token_version",*FIELDS).get(
            pk=owner.profile_pk,patient_id=owner.pk,auth_token_version=owner.version)
        D1AccountBirth.objects.using(DB).only("owner_id","profile_anchor","held").get(owner_id=owner.pk,profile_anchor=p.pk,origin="https://iamina-review.vercel.app",held=False)
    except (get_user_model().DoesNotExist,BasePatientProfile.DoesNotExist,D1AccountBirth.DoesNotExist):
        refuse("NATIVE_OWNER_CHANGED",401)
    return u,p

def _metadata(u):
    return {"email":u.email,"first_name":u.first_name,"last_name":u.last_name,"created_at":u.date_joined.isoformat()}

def _name(s):
    if type(s) is not str: refuse("NAME_INVALID",422)
    v=unicodedata.normalize("NFC",s.strip())
    if len(v)>150 or any(unicodedata.category(c).startswith("C") for c in v): refuse("NAME_INVALID",422)
    return v

def _db_clock():
    # One authoritative clock, selected inside the current scoped rights transaction.
    db=connections[DB]
    if not db.in_atomic_block or db.get_autocommit():
        refuse("RIGHTS_CLOCK_TRANSACTION_REQUIRED")
    with db.cursor() as c:
        c.execute("SELECT pg_catalog.clock_timestamp()")
        row=c.fetchone()
    if not row or len(row)!=1 or type(row[0]) is not datetime or not timezone.is_aware(row[0]):
        refuse("RIGHTS_CLOCK_UNAVAILABLE")
    return row[0].astimezone(utc_timezone.utc)

def _audit(owner,action,resource_id,metadata):
    # Existing real core.AuditLog. Its Django auto_now_add field is not used
    # as chronology authority; immutable DB-selected receipt clock is in proof metadata.
    if (not connections[DB].in_atomic_block or action not in ("view","update","export")
        or type(metadata) is not dict or "receipt_clock_utc" in metadata):
        refuse("RIGHTS_AUDIT_REFUSED")
    metadata={**metadata,"receipt_clock_utc":_db_clock().isoformat()}
    row=AuditLog.objects.using(DB).create(actor_id=owner.pk,action=action,resource_type=RESOURCE,
        resource_id=str(resource_id),metadata=metadata,ip_address=None,user_agent="")
    found=AuditLog.objects.using(DB).only("id","actor_id","action","resource_type","resource_id","metadata","ip_address","user_agent").get(
        pk=row.pk,actor_id=owner.pk,action=action,resource_type=RESOURCE,resource_id=str(resource_id))
    if found.metadata!=metadata or found.ip_address is not None or found.user_agent!="":
        refuse("RIGHTS_AUDIT_UNVERIFIED")
    return row.pk

def _owned(request,transport,password):
    o=_native_owner(request,transport)
    return o,_same_owner_password(request,o,password)

def metadata_access(request,transport,password):
    o,actor=_owned(request,transport,password)
    with transaction.atomic(using=DB,durable=True):
        u,p=_locked_owner(o)
        _audit(o,"view",actor,{"scope":"PROTECTED_DEV","purpose":"ACCESS","actor_proof":str(actor)})
        result=_metadata(u)
    return {"scope":"PROTECTED_DEV","data":result}

def rectify_names(request,transport,password,first_name,last_name):
    first,last=_name(first_name),_name(last_name)
    o,actor=_owned(request,transport,password)
    with transaction.atomic(using=DB,durable=True):
        u,p=_locked_owner(o)
        u.first_name=first;u.last_name=last
        u.save(using=DB,update_fields=["first_name","last_name"])
        u.refresh_from_db(using=DB,fields=["first_name","last_name"])
        if (u.first_name,u.last_name)!=(first,last): refuse("RECTIFICATION_UNVERIFIED")
        _audit(o,"update",actor,{"scope":"PROTECTED_DEV","purpose":"RECTIFY_NAMES","actor_proof":str(actor)})
        result=_metadata(u)
    return {"scope":"PROTECTED_DEV","data":result}

def export_account_metadata(request,transport,password):
    o,actor=_owned(request,transport,password)
    with transaction.atomic(using=DB,durable=True):
        u,p=_locked_owner(o)
        _audit(o,"export",actor,{"scope":"PROTECTED_DEV","purpose":"EXPORT_METADATA","actor_proof":str(actor)})
        result=_metadata(u)
    return {"scope":"PROTECTED_DEV","coverage":"SERVER_ACCOUNT_METADATA_ONLY","full_export":False,"vault":"NOT_INCLUDED","data":result}

def _out(op):
    return {"operation_id":str(op.operation_id),"scope":"PROTECTED_DEV","purpose":op.purpose,
            "status":op.status,"revision":op.revision,"account_erased":False,"local_vault_changed":False}

def rights_status(request,transport,operation_id):
    o=_native_owner(request,transport)
    # Recheck the same native version under lock through the status read.
    with transaction.atomic(using=DB,durable=True):
        _locked_owner(o)
        op=Op.objects.using(DB).filter(operation_id=operation_id,owner_reference=o.reference,scope="PROTECTED_DEV").first()
        if op is None: refuse("OPERATION_UNAVAILABLE",404)
        result=_out(op)
    return result

def withdraw_consented(request,transport,password):
    o,actor=_owned(request,transport,password)
    try:
        with transaction.atomic(using=DB,durable=True):
            _,p=_locked_owner(o)
            if Op.objects.using(DB).filter(owner_reference=o.reference,status__in=[Op.State.PENDING,Op.State.INCOMPLETE,Op.State.REVIEW]).exists():
                refuse("ONE_ACTIVE_OPERATION",409)
            op=Op.objects.using(DB).create(owner_reference=o.reference,request_actor_evidence_ref=actor,purpose=Op.Purpose.WITHDRAW,scope="PROTECTED_DEV")
    except IntegrityError:
        refuse("RIGHTS_REQUEST_CONFLICT",409)
    # The committed PENDING request is not a successful withdrawal. Apply exactly once;
    # exceptions leave it active/unknown for authorized reconciliation, no automatic retry.
    with transaction.atomic(using=DB,durable=True):
        op=Op.objects.using(DB).select_for_update().get(operation_id=op.operation_id,owner_reference=o.reference,status=Op.State.PENDING,revision=0)
        _,p=_locked_owner(o)
        receipts=AIConsentReceipt.objects.using(DB).filter(patient_id=o.pk,revoked_at__isnull=True)
        grants=AIMediaConsentGrant.objects.using(DB).filter(patient_id=o.pk,revoked_at__isnull=True)
        before_receipts,before_grants=receipts.count(),grants.count()
        now=_db_clock()
        for f in FIELDS: setattr(p,f,None)
        p.save(using=DB,update_fields=list(FIELDS))
        if receipts.update(revoked_at=now)!=before_receipts or grants.update(revoked_at=now)!=before_grants:
            refuse("WITHDRAWAL_CONCURRENT_CHANGE")
        p.refresh_from_db(using=DB,fields=list(FIELDS))
        if (any(getattr(p,f) is not None for f in FIELDS) or receipts.exists() or grants.exists()
            or AIConsentReceipt.objects.using(DB).filter(patient_id=o.pk,revoked_at=now).count()!=before_receipts
            or AIMediaConsentGrant.objects.using(DB).filter(patient_id=o.pk,revoked_at=now).count()!=before_grants):
            refuse("WITHDRAWAL_POSTCONDITION")
        refs={k:str(uuid4()) for k in WITHDRAW}
        metadata={"scope":"PROTECTED_DEV","purpose":"WITHDRAW_CONSENT","actor_proof":str(actor),
                  "operation":str(op.operation_id),"component_refs":refs,
                  "receipts_revoked":before_receipts,"media_grants_revoked":before_grants,"revoked_clock_utc":now.isoformat()}
        op.audit_receipt_id=_audit(o,"update",op.operation_id,metadata)
        op.component_evidence_refs=refs;op.status=Op.State.REVIEW;op.revision=1
        op.save(using=DB,update_fields=["audit_receipt_id","component_evidence_refs","status","revision","updated_at"])
    # Separate committed reread: never declare complete merely because the first transaction returned.
    return _finalize_withdrawal(o,op.operation_id,1)

def _finalize_withdrawal(o,operation_id,revision):
    with transaction.atomic(using=DB,durable=True):
        op=Op.objects.using(DB).select_for_update().get(operation_id=operation_id,owner_reference=o.reference,
            purpose=Op.Purpose.WITHDRAW,status=Op.State.REVIEW,revision=revision)
        _,p=_locked_owner(o)
        row=AuditLog.objects.using(DB).only("id","actor_id","action","resource_type","resource_id","metadata","ip_address","user_agent").get(
            pk=op.audit_receipt_id,actor_id=o.pk,action="update",resource_type=RESOURCE,resource_id=str(op.operation_id))
        meta=row.metadata
        expected={"scope","purpose","actor_proof","operation","component_refs","receipts_revoked","media_grants_revoked","revoked_clock_utc","receipt_clock_utc"}
        if (type(meta) is not dict or set(meta)!=expected or meta["scope"]!="PROTECTED_DEV"
            or meta["purpose"]!="WITHDRAW_CONSENT" or meta["actor_proof"]!=str(op.request_actor_evidence_ref)
            or meta["operation"]!=str(op.operation_id) or meta["component_refs"]!=op.component_evidence_refs
            or set(op.component_evidence_refs)!=set(WITHDRAW) or row.ip_address is not None or row.user_agent!=""
            or any(type(meta[k]) is not int or meta[k]<0 for k in ("receipts_revoked","media_grants_revoked"))
            or any(getattr(p,f) is not None for f in FIELDS)
            or AIConsentReceipt.objects.using(DB).filter(patient_id=o.pk,revoked_at__isnull=True).exists()
            or AIMediaConsentGrant.objects.using(DB).filter(patient_id=o.pk,revoked_at__isnull=True).exists()):
            # No repeat of withdrawal; keep active for explicit manual reconciliation.
            refuse("WITHDRAWAL_FINAL_EVIDENCE_UNVERIFIED")
        try:
            revoked_clock=datetime.fromisoformat(meta["revoked_clock_utc"])
            receipt_clock=datetime.fromisoformat(meta["receipt_clock_utc"])
        except (TypeError,ValueError): refuse("WITHDRAWAL_RECEIPT_CLOCK_UNVERIFIED")
        completed_clock=_db_clock()
        if (not timezone.is_aware(revoked_clock) or revoked_clock.utcoffset()!=utc_timezone.utc.utcoffset(None)
            or not timezone.is_aware(receipt_clock) or receipt_clock.utcoffset()!=utc_timezone.utc.utcoffset(None)
            or not revoked_clock<=receipt_clock<=completed_clock
            or AIConsentReceipt.objects.using(DB).filter(patient_id=o.pk,revoked_at=revoked_clock).count()!=meta["receipts_revoked"]
            or AIMediaConsentGrant.objects.using(DB).filter(patient_id=o.pk,revoked_at=revoked_clock).count()!=meta["media_grants_revoked"]):
            refuse("WITHDRAWAL_RECEIPT_CLOCK_UNVERIFIED")
        op.status=Op.State.COMPLETED;op.completed_at=completed_clock;op.revision+=1
        op.save(using=DB,update_fields=["status","completed_at","revision","updated_at"])
        result=_out(op)
    return result

def erase_account(request,transport,password):
    _owned(request,transport,password)
    # No irreversible action until independent recovery/retention/provider authority and exact
    # owner-approved synthetic erase scope are established. Never invoke a legacy deletion.
    refuse("ERASURE_POLICY_AND_PROVIDER_EVIDENCE_REQUIRED")
