"""Bearer-only protected Review identity path. No default DB or session cookie."""
from __future__ import annotations

import secrets
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.core import signing
from django.db import transaction

from core.d1_native_review_db import (NativeReviewRefused, native_connection,
    native_manager, native_review_enabled, native_owner_allowed, verify_native_transaction)
from core.d1_session_proof import _locked, _native_identity, _session_digest
from core.models import BasePatientProfile


class NativeCredentialRefused(RuntimeError):
    pass


def _need(ok):
    if not ok:
        raise NativeCredentialRefused("D1_NATIVE_CREDENTIAL_REFUSED")


def normalized_login(data):
    _need(type(data) is dict and set(data)=={"email","password"})
    email,password = data["email"],data["password"]
    _need(type(email) is str and type(password) is str)
    email=email.strip().lower()
    try:
        _need(0<len(email)<=254 and 0<len(password.encode("utf-8"))<=1024
              and 0<len(email.encode("utf-8"))<=1024 and "\x00" not in email and "\x00" not in password)
    except UnicodeError:
        raise NativeCredentialRefused("D1_NATIVE_CREDENTIAL_REFUSED") from None
    return email,password


def _profile(users, user, *, lock):
    _need(user.is_active and not user.is_staff and not user.is_superuser and user.has_usable_password())
    q=native_manager(BasePatientProfile).only("id","patient_id","firebase_uid","auth_token_version")
    if lock:
        q=q.select_for_update()
    try:
        profile=q.get(patient_id=user.pk)
    except BasePatientProfile.DoesNotExist:
        raise NativeCredentialRefused("D1_NATIVE_CREDENTIAL_REFUSED") from None
    _need(not profile.firebase_uid and type(profile.auth_token_version) is int
          and 0<=profile.auth_token_version<2**31)
    return profile


def native_login(email,password):
    _need(native_review_enabled() and normalized_login({"email":email,"password":password})==(email,password))
    db=native_connection()
    _need(not db.in_atomic_block and db.get_autocommit())
    users=get_user_model()
    with transaction.atomic(using=db.alias,durable=True):
        verify_native_transaction(db)
        matches=list(native_manager(users).select_for_update().only(
            "id","username","email","password","is_active","is_staff","is_superuser","first_name","last_name","date_joined"
        ).filter(email__iexact=email).order_by("id")[:2])
        if len(matches)!=1:
            # Preserve no-account dummy password work; no write or account creation.
            make_password(password)
            raise NativeCredentialRefused("D1_NATIVE_CREDENTIAL_REFUSED")
        user=matches[0]
        _need(native_owner_allowed(user.pk) and user.email.strip().lower()==email and check_password(password,user.password))
        profile=_profile(users,user,lock=True)
        version=profile.auth_token_version
        result={"id":user.pk,"email":user.email,"first_name":user.first_name,
                "last_name":user.last_name,"created_at":user.date_joined.isoformat()}
        _need(type(result["id"]) is int and 0<result["id"]<=2**53-1)
    # No Django session/last_login or fallback, no hash upgrade/reset, no
    # get_or_create. A signed identity is NOT a passkey or vault admission.
    token="iamina."+signing.TimestampSigner(salt="iamina.native-auth.v1",fallback_keys=[]).sign_object(
        {"uid":result["id"],"v":version,"sid":secrets.token_hex(32)},compress=True)
    return {"user":result,"message":"Authenticated","access_token":token,"token_type":"Bearer"}


def verified_owner_for_rate(token):
    _need(native_review_enabled())
    identity=_native_identity(token)
    _need(native_owner_allowed(identity.user_id))
    db=native_connection()
    _need(not db.in_atomic_block and db.get_autocommit())
    users=get_user_model()
    with transaction.atomic(using=db.alias,durable=True):
        verify_native_transaction(db)
        try:
            user=native_manager(users).only("id","password","is_active","is_staff","is_superuser").get(pk=identity.user_id)
        except users.DoesNotExist:
            raise NativeCredentialRefused("D1_NATIVE_CREDENTIAL_REFUSED") from None
        profile=_profile(users,user,lock=False)
        _session_digest(token,user,profile,origin="https://iamina-review.vercel.app")
    return identity.user_id


def native_logout(token):
    _need(native_review_enabled())
    identity=_native_identity(token)
    _need(native_owner_allowed(identity.user_id))
    def revoke(user,profile):
        _session_digest(token,user,profile,origin="https://iamina-review.vercel.app")
        _need(type(profile.auth_token_version) is int and 0<=profile.auth_token_version<2**31-1)
        profile.auth_token_version+=1
        # Actual 0024/0027 invoker cleanup of transient challenges remains.
        # Native role guard must allow only this exact +1, no profile replacement.
        profile.save(using=native_connection().alias,update_fields=["auth_token_version"])
        return True
    _need(_locked(identity.user_id,revoke) is True)
    return {"detail":"Signed out"}


def reauthenticate_owner(token,password):
    _need(native_review_enabled() and type(password) is str)
    try:
        _need(0<len(password.encode("utf-8"))<=1024 and "\x00" not in password)
    except UnicodeError:
        raise NativeCredentialRefused("D1_NATIVE_CREDENTIAL_REFUSED") from None
    identity=_native_identity(token)
    _need(native_owner_allowed(identity.user_id))
    def checked(user,profile):
        _session_digest(token,user,profile,origin="https://iamina-review.vercel.app")
        _need(check_password(password,user.password))
        return user.pk
    return _locked(identity.user_id,checked)
