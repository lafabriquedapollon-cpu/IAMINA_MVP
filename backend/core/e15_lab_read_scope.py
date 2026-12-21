"""E1.5-I candidate: transaction-scoped Django ORM read boundary, LAB only.
No URL, no middleware activation, no change to production quarantine.
The ephemeral signer key is supplied by the trusted test harness, never by HTTP.
"""
from contextlib import contextmanager
import hashlib
import hmac

from django.conf import settings
from django.db import connections, transaction

from core.native_auth import decode_native_identity

ALIAS = "e15_lab"
DATABASE = "iamina_e15_positive_fixture"


class ScopeRefused(Exception):
    """Stable refusal without identity or signing details."""


@contextmanager
def lab_read_scope(native_bearer, *, signer_key):
    """Bind verified native identity to one physical connection/transaction."""
    if settings.IAMINA_D1_HTTP_MODE != "quarantine":
        raise ScopeRefused("lab_quarantine_required")
    conn = connections[ALIAS]
    if (conn.vendor != "postgresql" or conn.settings_dict["HOST"] != "127.0.0.1"
            or conn.settings_dict["NAME"] != DATABASE
            or conn.settings_dict["USER"] != "fixture_runtime"):
        raise ScopeRefused("lab_connection_required")
    if conn.in_atomic_block or not conn.get_autocommit():
        raise ScopeRefused("outer_transaction_required")
    if type(signer_key) is not bytes or len(signer_key) != 32:
        raise ScopeRefused("lab_key_required")
    identity = decode_native_identity(native_bearer, require_session=True)
    with transaction.atomic(using=ALIAS, durable=True):
        with conn.cursor() as cur:
            cur.execute("""SELECT current_database(), session_user, current_user,
                current_setting('transaction_isolation'),
                NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb),
                NOT pg_has_role(current_user,'fixture_owner','MEMBER')
                FROM pg_catalog.pg_roles WHERE rolname=current_user""")
            if cur.fetchone() != (DATABASE, "fixture_runtime", "fixture_runtime",
                                  "read committed", True, True):
                raise ScopeRefused("lab_authority_refused")
            cur.execute("""SELECT pg_current_xact_id()::text, pg_backend_pid(),
                floor(extract(epoch from clock_timestamp()))::bigint""")
            xid, pid, now = cur.fetchone()
            sid = hashlib.sha256(identity.session_id.encode("ascii")).hexdigest()
            payload = "|".join(map(str, ("IAMINA-E15-V1", identity.user_id,
                                identity.version, sid, DATABASE, xid, pid, now + 20)))
            signature = hmac.new(signer_key, payload.encode("ascii"), "sha256").hexdigest()
            cur.execute("SELECT set_config('iamina.fixture_assertion',%s,true)",
                        (payload + "|" + signature,))
            cur.execute("SELECT fixture_private.uid()")
            if cur.fetchone() != (identity.user_id,):
                raise ScopeRefused("identity_refused")
        yield ALIAS
