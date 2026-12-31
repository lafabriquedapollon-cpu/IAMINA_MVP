"""Private native Review alias boundary. Dormant until exact role/catalog binding."""
from __future__ import annotations

from django.conf import settings
from django.db import connection, connections

NATIVE_ALIAS = "d1_native"
NATIVE_ROLE = "iamina_d1_native_v1"
NATIVE_ROLE_OID = None
NATIVE_BINDING_APPROVED = False
NATIVE_TRIGGER_CATALOG_SHA = None
NATIVE_ROLE_CATALOG_SHA = None


class NativeReviewRefused(RuntimeError):
    pass


def _require(ok):
    if not ok:
        raise NativeReviewRefused("D1_NATIVE_REVIEW_REFUSED")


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
             and type(NATIVE_TRIGGER_CATALOG_SHA) is str and len(NATIVE_TRIGGER_CATALOG_SHA) == 64
             and type(NATIVE_ROLE_CATALOG_SHA) is str and len(NATIVE_ROLE_CATALOG_SHA) == 64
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
    _require(p.get("host") == settings.D1_REGISTRATION_DIRECT_HOST
             and p.get("dbname") == "neondb" and p.get("user") == NATIVE_ROLE
             and p.get("port") == "5432" and p.get("sslmode") == "verify-full"
             and p.get("sslrootcert") == settings.D1_REGISTRATION_CA_PATH
             and p.get("channel_binding") == "require" and c.connection.info.ssl_in_use)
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
    from core.d1_native_review_capability import verify_native_catalog
    with c.cursor() as cur:
        verify_native_catalog(cur, NATIVE_ROLE_OID, NATIVE_TRIGGER_CATALOG_SHA, NATIVE_ROLE_CATALOG_SHA)
