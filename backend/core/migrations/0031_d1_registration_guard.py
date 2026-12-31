"""D1 registrar guard candidate; unbound source must never be applied."""
import re

from django.db import migrations


# Bind only after explicit review of the actual dedicated role and canonical
# origin. The source published for review is intentionally non-runnable.
REGISTRAR_ROLE = "iamina_d1_registrar_v1"
REGISTRAR_ROLE_OID = 212992
CANONICAL_ORIGIN = "https://iamina-review.vercel.app"
BOUND_REVISION_APPROVED = True

USER_GUARD = "core_d1_registrar_user_guard_v1"
PROFILE_GUARD = "core_d1_registrar_profile_guard_v1"
COMPLETE_GUARD = "core_d1_registrar_complete_guard_v1"


def _pins():
    if (
        BOUND_REVISION_APPROVED is not True
        or type(REGISTRAR_ROLE) is not str
        or re.fullmatch(r"[a-z][a-z0-9_]{2,62}", REGISTRAR_ROLE) is None
        or type(REGISTRAR_ROLE_OID) is not int
        or not 0 < REGISTRAR_ROLE_OID < 2**32
        or type(CANONICAL_ORIGIN) is not str
        or re.fullmatch(r"https://[a-z0-9][a-z0-9.-]{0,251}[a-z0-9]", CANONICAL_ORIGIN) is None
    ):
        raise RuntimeError("D1_REGISTRAR_PINS_UNBOUND")
    return REGISTRAR_ROLE, REGISTRAR_ROLE_OID, CANONICAL_ORIGIN


def install(apps, schema_editor):
    role, oid, origin = _pins()
    connection = schema_editor.connection
    if connection.vendor != "postgresql" or not connection.in_atomic_block:
        raise RuntimeError("D1_REGISTRAR_MIGRATION_CONTEXT_REFUSED")
    models = (
        apps.get_model("auth", "User"),
        apps.get_model("core", "BasePatientProfile"),
        apps.get_model("core", "D1AccountBirth"),
    )
    if tuple(model._meta.db_table for model in models) != (
        "auth_user", "core_basepatientprofile", "core_d1accountbirth"
    ):
        raise RuntimeError("D1_REGISTRAR_RELATION_MISMATCH")
    # The reviewed role and origin alphabets are restricted before composing
    # literals. All relation/function identifiers are fixed, fully qualified.
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT count(*) FROM pg_catalog.pg_roles
            WHERE oid = %s AND rolname = %s AND NOT rolcanlogin
              AND NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb
              AND NOT rolinherit AND NOT rolreplication AND NOT rolbypassrls
        """, [oid, role])
        if cursor.fetchone()[0] != 1:
            raise RuntimeError("D1_REGISTRAR_ROLE_REFUSED")
        cursor.execute("""
            SELECT count(*), count(*) FILTER (
                WHERE a.roleid = %s AND a.member = 16390::oid
                  AND a.grantor = 10::oid AND a.admin_option IS TRUE
                  AND a.inherit_option IS FALSE AND a.set_option IS FALSE
                  AND EXISTS (SELECT 1 FROM pg_catalog.pg_roles m
                              WHERE m.oid = a.member AND m.rolname = 'neondb_owner')
                  AND EXISTS (SELECT 1 FROM pg_catalog.pg_roles g
                              WHERE g.oid = a.grantor AND g.rolname = 'cloud_admin'
                                AND g.rolsuper IS TRUE)
            ) FROM pg_catalog.pg_auth_members a
            WHERE a.roleid = %s OR a.member = %s
        """, [oid, oid, oid])
        if cursor.fetchone() != (1, 1):
            raise RuntimeError("D1_REGISTRAR_MEMBERSHIP_REFUSED")
        cursor.execute("""
            SELECT count(*) FROM pg_catalog.pg_class
            WHERE oid IN (pg_catalog.to_regclass('public.auth_user'),
                         pg_catalog.to_regclass('public.core_basepatientprofile'),
                         pg_catalog.to_regclass('public.core_d1accountbirth'))
              AND relowner <> %s
        """, [oid])
        if cursor.fetchone()[0] != 3:
            raise RuntimeError("D1_REGISTRAR_OWNER_REFUSED")
    # Effective ACL, PUBLIC, trigger integrity and actual role admission remain
    # separate required maintainer qualification before execution of a bound
    # revision. This migration creates no role, grant, new account or data.
    role_matches = f"""
        CURRENT_USER = '{role}'
        OR SESSION_USER = '{role}'
        OR pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid = {oid}::oid
        OR pg_catalog.to_regrole(pg_catalog.quote_ident(SESSION_USER))::oid = {oid}::oid
    """
    role_assertion = f"""
        IF CURRENT_USER <> '{role}' OR SESSION_USER <> '{role}'
           OR pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid IS DISTINCT FROM {oid}::oid
           OR pg_catalog.to_regrole(pg_catalog.quote_ident(SESSION_USER))::oid IS DISTINCT FROM {oid}::oid
           OR pg_catalog.current_setting('session_replication_role') IS DISTINCT FROM 'origin'
        THEN
            RAISE EXCEPTION 'D1 registrar role refused' USING ERRCODE='23514';
        END IF;
    """
    context_assertion = f"""
        IF pg_catalog.current_setting('iamina.d1_birth_nonce', true) IS NULL
           OR pg_catalog.current_setting('iamina.d1_birth_nonce', true) !~ '^[0-9a-f]{{64}}$'
           OR pg_catalog.current_setting('iamina.d1_birth_origin', true) IS DISTINCT FROM '{origin}'
        THEN
            RAISE EXCEPTION 'D1 registrar birth context refused' USING ERRCODE='23514';
        END IF;
    """
    schema_editor.execute(f"""
        CREATE FUNCTION public.{USER_GUARD}() RETURNS trigger
        LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
        BEGIN
            IF NOT ({role_matches}) THEN RETURN NEW; END IF;
            {role_assertion}
            {context_assertion}
            IF NEW.is_active IS DISTINCT FROM TRUE
               OR NEW.is_staff IS DISTINCT FROM FALSE
               OR NEW.is_superuser IS DISTINCT FROM FALSE
               OR NEW.last_login IS NOT NULL
               OR NEW.date_joined IS NULL
               OR NEW.username IS DISTINCT FROM NEW.email
               OR NEW.email IS DISTINCT FROM pg_catalog.lower(NEW.email)
               OR NEW.email IS NULL OR NEW.email = ''
               OR NEW.password IS NULL OR NEW.password = ''
               OR pg_catalog.left(NEW.password, 1) = '!'
            THEN
                RAISE EXCEPTION 'D1 registrar user refused' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    schema_editor.execute(f"""
        CREATE TRIGGER {USER_GUARD} BEFORE INSERT ON public.auth_user
        FOR EACH ROW EXECUTE FUNCTION public.{USER_GUARD}()
    """)
    schema_editor.execute(f"""
        CREATE FUNCTION public.{PROFILE_GUARD}() RETURNS trigger
        LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
        BEGIN
            IF NOT ({role_matches}) THEN RETURN NEW; END IF;
            {role_assertion}
            {context_assertion}
            IF NEW.auth_token_version IS DISTINCT FROM 0
               OR NEW.preferred_language IS DISTINCT FROM 'ar-MA'
               OR NEW.created_at IS NULL OR NEW.updated_at IS NULL
               OR NEW.firebase_uid IS NOT NULL OR NEW.premium_valid_until IS NOT NULL
               OR NEW.ai_consent_given_at IS NOT NULL
               OR NEW.ai_consent_notice_version IS NOT NULL
               OR NEW.ai_consent_notice_hash IS NOT NULL
               OR NEW.ai_consent_notice_locale IS NOT NULL
               OR NEW.gender IS NOT NULL OR NEW.date_of_birth IS NOT NULL
               OR NEW.weight IS NOT NULL OR NEW.height IS NOT NULL
               OR EXISTS (SELECT 1 FROM public.core_basepatientprofile
                          WHERE patient_id = NEW.patient_id)
               OR (SELECT count(*) FROM public.core_d1accountbirth
                   WHERE owner_id = NEW.patient_id AND profile_anchor IS NULL
                     AND birth_xid = pg_catalog.pg_current_xact_id()::text
                     AND birth_nonce = pg_catalog.current_setting('iamina.d1_birth_nonce', true)
                     AND origin = '{origin}' AND held IS FALSE) <> 1
            THEN
                RAISE EXCEPTION 'D1 registrar profile refused' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    schema_editor.execute(f"""
        CREATE TRIGGER {PROFILE_GUARD} BEFORE INSERT ON public.core_basepatientprofile
        FOR EACH ROW EXECUTE FUNCTION public.{PROFILE_GUARD}()
    """)
    schema_editor.execute(f"""
        CREATE FUNCTION public.{COMPLETE_GUARD}() RETURNS trigger
        LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
        BEGIN
            -- The event-time WHEN schedules only a registrar insertion. Do not
            -- silently return if the session role changes before evaluation.
            {role_assertion}
            -- confirm_native_birth has already cleared the context in the
            -- normal service. Only stored same-transaction receipt is checked.
            IF (SELECT count(*) FROM public.core_basepatientprofile AS p
                JOIN public.core_d1accountbirth AS b
                  ON b.owner_id = p.patient_id AND b.profile_anchor = p.id
                WHERE p.patient_id = NEW.id
                  AND b.birth_xid = pg_catalog.pg_current_xact_id()::text
                  AND b.origin = '{origin}' AND b.held IS FALSE) <> 1
            THEN
                RAISE EXCEPTION 'D1 registrar incomplete' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    schema_editor.execute(f"""
        CREATE CONSTRAINT TRIGGER {COMPLETE_GUARD} AFTER INSERT ON public.auth_user
        DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
        WHEN ({role_matches}) EXECUTE FUNCTION public.{COMPLETE_GUARD}()
    """)


class Migration(migrations.Migration):
    atomic = True
    dependencies = [("core", "0030_d1_product_initial_consumption")]
    operations = [migrations.RunPython(install)]
