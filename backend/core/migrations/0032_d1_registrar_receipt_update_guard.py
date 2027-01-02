"""Dormant direct 0032 registrar receipt-update guard; source approval only."""
from __future__ import annotations

import hashlib
from django.db import migrations


# Explicit owner approval and an independently reviewed final maintenance
# candidate are required before changing this pin or applying any DDL.
BOUND_REVISION_APPROVED = True
REGISTRAR_NAME = "iamina_d1_registrar_v1"
REGISTRAR_OID = 212992
NEW_GUARD = "core_d1_registrar_receipt_update_guard_v1"

TRIGGER_OWNER_OID = 16390
TRIGGER_EXPECTATIONS = {
    "core_d1_birth_user_insert": ("auth_user", 5, False, [],
        "search_path=\"$user\", public", 994, "8fb7743d1ae55aa565a1217fa83655a5065bfeebcda6ac7ef025ca6bbad0f5ed"),
    "core_d1_birth_user_update": ("auth_user", 17, False, ["email","id","is_active","is_staff","is_superuser","password","username"],
        "search_path=\"$user\", public", 449, "f3e978a217a2cd2c756f0f7290b50383565e6a12d4371733f72ac20696265c11"),
    "core_d1_birth_profile_change": ("core_basepatientprofile", 29, False, ["firebase_uid","id","patient_id"],
        "search_path=\"$user\", public", 1249, "b676165667840fa835cc2d58159a2411d40a56cb28e8061ee25a706680b040a1"),
    "core_d1_birth_inventory_change": ("core_d1vaultinventory", 29, False, [],
        "search_path=\"$user\", public", 485, "bc0cf52cd8706243e990390bb3926f522bdf9c5891ec5f05179a4a09a6d87f09"),
    "core_d1_birth_receipt_guard": ("core_d1accountbirth", 23, False, [],
        "search_path=\"$user\", public", 1617, "f4ffb3b678d62ea43d84772f88af2ab29bcfdae738991d65ea647c4e1887a9cb"),
    "core_d1_registrar_user_guard_v1": ("auth_user", 7, False, [],
        "search_path=pg_catalog", 2025, "af2979e7a884ca9fddedbd7ca3dab74a74f2183e7c179c40b9a7baa3c7e49c51"),
    "core_d1_registrar_profile_guard_v1": ("core_basepatientprofile", 7, False, [],
        "search_path=pg_catalog", 2665, "f5116b7fd51c11f200d40691729a9e43e6121fccfc7038b147d715fe7997ae50"),
    "core_d1_registrar_complete_guard_v1": ("auth_user", 5, True, [],
        "search_path=pg_catalog", 1437, "d5c351cdfabaafd954641dcff3432663c8a5b00af700497c9657003d4d6b62a6"),
    "core_d1_registrar_receipt_update_guard_v1": ("core_d1accountbirth", 19, False, [],
        "search_path=pg_catalog", 2068, "cb0490657606f7ecbb6dc3c04df8616cb362ca64666d116b596db90f446e96c6"),
}

FUNCTION_SQL = r"""-- Source-only proposed additional registrar receipt guard.
-- Not a migration or execution authorization.
CREATE FUNCTION public.core_d1_registrar_receipt_update_guard_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
BEGIN
    IF NOT (
        CURRENT_USER = 'iamina_d1_registrar_v1'
        OR SESSION_USER = 'iamina_d1_registrar_v1'
        OR pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid = 212992::oid
        OR pg_catalog.to_regrole(pg_catalog.quote_ident(SESSION_USER))::oid = 212992::oid
    ) THEN
        RETURN NEW;
    END IF;
    IF TG_OP <> 'UPDATE' OR TG_RELID <> 'public.core_d1accountbirth'::regclass
       OR CURRENT_USER <> 'iamina_d1_registrar_v1'
       OR SESSION_USER <> 'iamina_d1_registrar_v1'
       OR pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid IS DISTINCT FROM 212992::oid
       OR pg_catalog.to_regrole(pg_catalog.quote_ident(SESSION_USER))::oid IS DISTINCT FROM 212992::oid
       OR pg_catalog.current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR pg_catalog.pg_trigger_depth() <> 2
       OR OLD.birth_xid IS DISTINCT FROM pg_catalog.pg_current_xact_id()::text
       OR OLD.birth_nonce IS NULL OR OLD.birth_nonce !~ '^[0-9a-f]{64}$'
       OR OLD.birth_nonce IS DISTINCT FROM pg_catalog.current_setting('iamina.d1_birth_nonce', true)
       OR OLD.origin IS DISTINCT FROM 'https://iamina-review.vercel.app'
       OR OLD.origin IS DISTINCT FROM pg_catalog.current_setting('iamina.d1_birth_origin', true)
       OR OLD.held IS DISTINCT FROM FALSE OR NEW.held IS DISTINCT FROM FALSE
       OR OLD.provision_started IS DISTINCT FROM FALSE OR NEW.provision_started IS DISTINCT FROM FALSE
       OR OLD.profile_anchor IS NOT NULL OR NEW.profile_anchor IS NULL
       OR NEW.profile_anchor <= 0
       OR (OLD.id, OLD.owner_id, OLD.origin, OLD.birth_nonce, OLD.birth_xid, OLD.born_at)
          IS DISTINCT FROM
          (NEW.id, NEW.owner_id, NEW.origin, NEW.birth_nonce, NEW.birth_xid, NEW.born_at)
       OR NOT EXISTS (
           SELECT 1 FROM public.core_basepatientprofile
           WHERE id = NEW.profile_anchor AND patient_id = NEW.owner_id
       )
    THEN
        RAISE EXCEPTION 'D1 registrar receipt update refused' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
"""
TRIGGER_SQL = r"""CREATE TRIGGER core_d1_registrar_receipt_update_guard_v1
BEFORE UPDATE ON public.core_d1accountbirth
FOR EACH ROW EXECUTE FUNCTION public.core_d1_registrar_receipt_update_guard_v1();
"""


def _require(ok):
    if not ok:
        raise RuntimeError("D1_REGISTRAR_RECEIPT_GUARD_REFUSED")


def _complete_condition_exact(condition):
    # Exact PostgreSQL 16 canonical deparser value independently observed
    # after the committed 0031 guard. Do not normalize quoted role identity.
    expected = ("((CURRENT_USER = 'iamina_d1_registrar_v1'::name) OR "
                "(SESSION_USER = 'iamina_d1_registrar_v1'::name) OR "
                "((to_regrole(quote_ident((CURRENT_USER)::text)))::oid = (212992)::oid) OR "
                "((to_regrole(quote_ident((SESSION_USER)::text)))::oid = (212992)::oid))")
    return type(condition) is str and condition == expected


def _verify_trigger_catalog(cursor, installed):
    names = set(TRIGGER_EXPECTATIONS)
    if not installed:
        names.remove(NEW_GUARD)
    cursor.execute("""
        SELECT c.relname::text,t.tgname::text,p.proname::text,pn.nspname::text,
               t.tgtype,t.tgenabled,t.tgisinternal,t.tgdeferrable,t.tginitdeferred,
               t.tgconstraint<>0,t.tgnargs,
               ARRAY(SELECT a.attname::text FROM pg_catalog.pg_attribute a
                     WHERE a.attrelid=t.tgrelid AND a.attnum=ANY(t.tgattr::smallint[])
                     ORDER BY a.attname::text),
               pg_catalog.pg_get_expr(t.tgqual,t.tgrelid),
               p.proowner,p.pronargs,p.prorettype='pg_catalog.trigger'::regtype,
               p.prosecdef,l.lanname::text,p.proconfig,p.prosrc
          FROM pg_catalog.pg_trigger t
          JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
          JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
          JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
          JOIN pg_catalog.pg_namespace pn ON pn.oid=p.pronamespace
          JOIN pg_catalog.pg_language l ON l.oid=p.prolang
         WHERE n.nspname='public' AND t.tgname::text=ANY(%s)
    """, [sorted(names)])
    rows = cursor.fetchall()
    _require(len(rows) == len(names)
             and {row[1] for row in rows} == names)
    for (table, name, proc, schema, kind, enabled, internal, deferred, initially,
         constraint, nargs, attrs, condition, owner, pronargs, rettrigger,
         secdef, language, config, body) in rows:
        expected = TRIGGER_EXPECTATIONS[name]
        _require((table, proc, schema, kind, enabled, internal, deferred, initially,
                  constraint, nargs, attrs, owner, pronargs, rettrigger, secdef, language, config)
                 == (expected[0], name, "public", expected[1], "O", False,
                     expected[2], expected[2], expected[2], 0, expected[3],
                     TRIGGER_OWNER_OID, 0, True, False, "plpgsql", [expected[4]])
                 and isinstance(body, str) and len(body.encode("utf-8")) == expected[5]
                 and hashlib.sha256(body.encode("utf-8")).hexdigest() == expected[6])
        _require(_complete_condition_exact(condition) if expected[2] else condition is None)


def _verify_dormant_registrar(cursor):
    cursor.execute("""
        SELECT CURRENT_USER, SESSION_USER, pg_catalog.current_database(),
               NOT pg_catalog.pg_is_in_recovery(),
               pg_catalog.to_regrole(pg_catalog.quote_ident(CURRENT_USER))::oid,
               pg_catalog.current_setting('session_replication_role')
    """)
    _require(cursor.fetchone() ==
             ("neondb_owner", "neondb_owner", "neondb", True, TRIGGER_OWNER_OID, "origin"))
    cursor.execute("""
        SELECT oid,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,
               rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil,rolconfig IS NULL
          FROM pg_catalog.pg_roles WHERE rolname=%s
    """, [REGISTRAR_NAME])
    _require(cursor.fetchall() ==
             [(REGISTRAR_OID,False,False,False,False,False,False,False,-1,None,True)])
    cursor.execute("""
        SELECT a.roleid,a.member,a.grantor,a.admin_option,a.inherit_option,a.set_option,
               m.rolname,g.rolname,g.rolsuper
          FROM pg_catalog.pg_auth_members a
          JOIN pg_catalog.pg_roles m ON m.oid=a.member
          JOIN pg_catalog.pg_roles g ON g.oid=a.grantor
         WHERE a.roleid=%s OR a.member=%s
    """, [REGISTRAR_OID,REGISTRAR_OID])
    _require(cursor.fetchall() ==
             [(REGISTRAR_OID,TRIGGER_OWNER_OID,10,True,False,False,"neondb_owner","cloud_admin",True)])
    cursor.execute("""
        SELECT count(*) FROM pg_catalog.pg_shdepend
         WHERE refclassid='pg_catalog.pg_authid'::regclass AND refobjid=%s
    """, [REGISTRAR_OID])
    _require(cursor.fetchone() == (0,))


def install(apps, schema_editor):
    if BOUND_REVISION_APPROVED is not True:
        raise RuntimeError("D1_REGISTRAR_RECEIPT_GUARD_UNAPPROVED")
    connection = schema_editor.connection
    _require(connection.vendor == "postgresql" and connection.in_atomic_block
             and not connection.get_autocommit() and connection.features.can_rollback_ddl)
    _require(apps.get_model("core", "D1AccountBirth")._meta.db_table == "core_d1accountbirth"
             and apps.get_model("core", "BasePatientProfile")._meta.db_table == "core_basepatientprofile")
    with connection.cursor() as cursor:
        _verify_dormant_registrar(cursor)
        _verify_trigger_catalog(cursor, installed=False)
        cursor.execute("""
            SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_proc p
                           JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                          WHERE n.nspname='public' AND p.proname::text=%s),
                   EXISTS(SELECT 1 FROM pg_catalog.pg_trigger t
                           JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
                           JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                          WHERE n.nspname='public' AND t.tgname::text=%s)
        """, [NEW_GUARD, NEW_GUARD])
        _require(cursor.fetchone() == (False,False))
    _require(hashlib.sha256((FUNCTION_SQL+TRIGGER_SQL).encode("utf-8")).hexdigest() ==
             "439a7b222414b3cd291d3388aea73b60a7ea2fd9a205c7a19836088d9a141970")
    # The reviewed maintenance wrapper must own the exact primary, ledger,
    # backup, locks and full effective ACL pre/post proof before execution.
    schema_editor.execute(FUNCTION_SQL)
    schema_editor.execute(TRIGGER_SQL)
    with connection.cursor() as cursor:
        _verify_trigger_catalog(cursor, installed=True)
        _verify_dormant_registrar(cursor)


class Migration(migrations.Migration):
    atomic = True
    dependencies = [("core", "0031_d1_registration_guard")]
    operations = [migrations.RunPython(install)]
