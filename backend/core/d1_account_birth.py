"""Trusted composition of native registration and DB-generated birth receipt.

No public route is enabled here. Birth proves creation of a Django identity and
profile under the configured quarantine policy; it does not prove empty
browser storage, physical PRF possession, legacy confinement, or vault rights.
No later login, inventory scan, password proof, or administrator backfill may
mint this receipt through the application.
"""
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection

from core.d1_webauthn_verifier import WebAuthnRefused, _origin
from core.models import BasePatientProfile, D1AccountBirth, D1VaultInventory


class BirthRefused(Exception):
    pass


def _require(ok):
    if not ok:
        raise BirthRefused("D1_ACCOUNT_BIRTH_REFUSED")


def prepare_native_birth(request):
    """Return an internal nonce, or None for unchanged legacy registration."""
    if getattr(settings, "IAMINA_D1_HTTP_MODE", None) != "admission":
        return None
    origin = getattr(settings, "IAMINA_D1_WEB_ORIGIN", "")
    try:
        _origin(origin)
    except (WebAuthnRefused, ValueError, TypeError):
        raise BirthRefused("D1_ACCOUNT_BIRTH_REFUSED") from None
    _require(connection.vendor == "postgresql" and connection.in_atomic_block
             and request.method == "POST" and request.path == request.path_info
             and request.path == "/api/v1/auth/register"
             and request.META.get("wsgi.url_scheme") == "https" and request.is_secure()
             and request.headers.get("Origin") == origin
             and not request.META.get("QUERY_STRING")
             and not request.headers.get("Authorization")
             and not getattr(getattr(request, "user", None), "is_authenticated", False))
    nonce = secrets.token_hex(32)
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT current_setting('iamina.d1_birth_nonce', true),
                   current_setting('iamina.d1_birth_origin', true),
                   current_setting('session_replication_role')
        """)
        old_nonce, old_origin, replication = cursor.fetchone()
        _require(not old_nonce and not old_origin and replication == "origin")
        cursor.execute("SELECT set_config('iamina.d1_birth_nonce', %s, true), "
                       "set_config('iamina.d1_birth_origin', %s, true)", [nonce, origin])
    return nonce


def confirm_native_birth(user, profile, nonce):
    """Called before login/response, in the very transaction that created both."""
    if nonce is None:
        return
    _require(connection.vendor == "postgresql" and connection.in_atomic_block)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_current_xact_id()::text, "
                       "current_setting('iamina.d1_birth_nonce', true), "
                       "current_setting('iamina.d1_birth_origin', true)")
        xid, actual_nonce, origin = cursor.fetchone()
        cursor.execute("""
            SELECT count(*) FROM pg_catalog.pg_trigger
             WHERE NOT tgisinternal AND tgenabled IN ('O', 'A')
               AND ((tgrelid=pg_catalog.to_regclass(%s)
                     AND tgname IN ('core_d1_birth_user_insert', 'core_d1_birth_user_update'))
                 OR (tgrelid=pg_catalog.to_regclass(%s) AND tgname='core_d1_birth_profile_change')
                 OR (tgrelid=pg_catalog.to_regclass(%s) AND tgname='core_d1_birth_inventory_change')
                 OR (tgrelid=pg_catalog.to_regclass(%s) AND tgname='core_d1_birth_receipt_guard'))
               AND current_setting('session_replication_role')='origin'
        """, [get_user_model()._meta.db_table, BasePatientProfile._meta.db_table,
              D1VaultInventory._meta.db_table, D1AccountBirth._meta.db_table])
        _require(cursor.fetchone()[0] == 5)
        _require(actual_nonce == nonce and origin == settings.IAMINA_D1_WEB_ORIGIN)
        _require(D1AccountBirth.objects.filter(
            owner_id=user.pk, profile_anchor=profile.pk, birth_nonce=nonce,
            birth_xid=xid, origin=origin, held=False).exists())
        cursor.execute("SELECT set_config('iamina.d1_birth_nonce', '', true), "
                       "set_config('iamina.d1_birth_origin', '', true)")
