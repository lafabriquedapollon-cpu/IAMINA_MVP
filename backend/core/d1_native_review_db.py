"""Private native Review alias boundary. Dormant until exact role/catalog binding."""
from __future__ import annotations

import hashlib
from importlib import import_module
from pathlib import Path

from django.conf import settings
from django.db import connection, connections

NATIVE_ALIAS = "d1_native"
NATIVE_ROLE = "iamina_d1_native_v1"
NATIVE_ROLE_OID = 262265
RIGHTS_ROLE_OID = 262267
NATIVE_BINDING_APPROVED = True
RUNTIME_SCOPE_SHA256 = "eb853fcd0a16034626b489f853781afdca2854fefe232d1fed091085a01071d1"
AUTHORITY_SOURCE_SHA256 = "edf02e632de5290792db2f7877d8e5d11edef515db7bd58341ce2e24b7aaa6ce"


class NativeReviewRefused(RuntimeError):
    pass


def _require(ok):
    if not ok:
        raise NativeReviewRefused("D1_NATIVE_REVIEW_REFUSED")


def authority_module():
    # Exact committed migration source, never a replacement or request-selected
    # role/catalogue policy. Verify bytes before importing the module.
    path=Path(__file__).resolve().parent/"migrations"/"0034_d1_account_rights_product_review.py"
    _require(path.is_file() and not path.is_symlink() and path.resolve()==path)
    raw=path.read_bytes()
    _require(len(raw)==74981 and hashlib.sha256(raw).hexdigest()==AUTHORITY_SOURCE_SHA256)
    module=import_module("core.migrations.0034_d1_account_rights_product_review")
    _require(Path(module.__file__).resolve()==path and module.BOUND_REVISION_APPROVED is True)
    return module


def native_owner_allowed(user_id):
    if not native_review_enabled() or NATIVE_BINDING_APPROVED is not True or type(user_id) is not int:
        return False
    return user_id in authority_module()._pairs()[0]


def native_review_enabled():
    return getattr(settings, "D1_NATIVE_REVIEW_ENABLED", False) is True


def native_connection():
    registration = getattr(settings, "D1_REGISTRATION_HTTP_ENABLED", False) is True
    if not registration and not native_review_enabled():
        return connection
    # Registration-only is never permitted to fall back to a default owner.
    _require(registration and native_review_enabled()
             and NATIVE_BINDING_APPROVED is True
             and type(NATIVE_ROLE_OID) is int and NATIVE_ROLE_OID > 0
             and type(RIGHTS_ROLE_OID) is int and RIGHTS_ROLE_OID>0 and RIGHTS_ROLE_OID!=NATIVE_ROLE_OID
             and type(RUNTIME_SCOPE_SHA256) is str and len(RUNTIME_SCOPE_SHA256)==64
             and settings.IAMINA_D1_HTTP_MODE == "admission"
             and settings.IAMINA_D1_WEB_ORIGIN == "https://iamina-review.vercel.app"
             and NATIVE_ALIAS in connections and NATIVE_ALIAS != "default")
    c = connections[NATIVE_ALIAS]
    _require(c.alias == NATIVE_ALIAS and c.vendor == "postgresql")
    return c


def native_manager(model):
    if not native_review_enabled() and not getattr(settings, "D1_REGISTRATION_HTTP_ENABLED", False):
        return model.objects
    return model.objects.using(native_connection().alias)


def verify_native_transaction(c):
    if not native_review_enabled():
        return
    _require(c is native_connection() and c.in_atomic_block and not c.get_autocommit())
    p = c.connection.get_dsn_parameters()
    from core.d1_protected_tls_policy import negotiated_tls_ok
    _require(p.get("host") == settings.D1_REGISTRATION_DIRECT_HOST
             and p.get("dbname") == "neondb" and p.get("user") == NATIVE_ROLE
             and p.get("port") == "5432" and p.get("sslmode") == "verify-full"
             and p.get("sslrootcert") == settings.D1_REGISTRATION_CA_PATH
             and p.get("channel_binding") == "require"
             and p.get("ssl_min_protocol_version") == "TLSv1.2" and p.get("gssencmode") == "disable"
             and negotiated_tls_ok(c.connection.info))
    with c.cursor() as cur:
        cur.execute("""SELECT CURRENT_USER,SESSION_USER,
            pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid,
            pg_catalog.to_regrole(pg_catalog.quote_ident(SESSION_USER))::oid,
            pg_catalog.current_database(), NOT pg_catalog.pg_is_in_recovery(),
            pg_catalog.current_setting('session_replication_role')""")
        _require(cur.fetchone() == (NATIVE_ROLE,NATIVE_ROLE,NATIVE_ROLE_OID,NATIVE_ROLE_OID,"neondb",True,"origin"))
        cur.execute("""SELECT rolcanlogin,rolsuper,rolinherit,rolcreaterole,rolcreatedb,
            rolreplication,rolbypassrls FROM pg_catalog.pg_roles WHERE oid=%s""", [NATIVE_ROLE_OID])
        _require(cur.fetchone() == (True,False,False,False,False,False,False))
    module=authority_module()
    with c.cursor() as cur:
        pair=module.verify_runtime_role_catalog(cur,NATIVE_ROLE,NATIVE_ROLE_OID,
            NATIVE_ROLE_OID,RIGHTS_ROLE_OID,RUNTIME_SCOPE_SHA256)
        _require(type(pair) is tuple and pair==module.OWNER_PAIR)
