"""Invalidate only unexposed D1 session challenges on identity changes.

PostgreSQL only: the proof service is PostgreSQL-only. Do not change existing
credentials, bearer versions, patient facts or clinical rows. Existing
experimental challenges must be discarded on upgrade and rollback.
"""
from django.db import migrations

USER_TRIGGER = "core_d1_session_user_changed"
PROFILE_TRIGGER = "core_d1_session_profile_changed"
USER_FUNCTION = "core_d1_invalidate_session_user"
PROFILE_FUNCTION = "core_d1_invalidate_session_profile"


def tables(apps, schema_editor):
    quote = schema_editor.quote_name
    challenge = apps.get_model("core", "D1SessionChallenge")
    user = challenge._meta.get_field("owner").remote_field.model
    profile = apps.get_model("core", "BasePatientProfile")
    return tuple(quote(model._meta.db_table) for model in (user, profile, challenge))


def install(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    user, profile, challenge = tables(apps, schema_editor)
    # Serialize migration with writes to the identity anchors. The migration
    # transaction owns the DDL locks through commit. Only experiment rows
    # are discarded; no identity or vault data is modified.
    schema_editor.execute(f"LOCK TABLE {user}, {profile} IN SHARE ROW EXCLUSIVE MODE")
    schema_editor.execute(f"DELETE FROM {challenge}")
    schema_editor.execute(f"""
        CREATE FUNCTION {USER_FUNCTION}() RETURNS trigger
        LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
        BEGIN
            IF (OLD.id, OLD.password, OLD.is_active, OLD.email, OLD.username,
                OLD.is_staff, OLD.is_superuser)
                IS DISTINCT FROM
               (NEW.id, NEW.password, NEW.is_active, NEW.email, NEW.username,
                NEW.is_staff, NEW.is_superuser) THEN
                DELETE FROM {challenge} WHERE owner_id IN (OLD.id, NEW.id);
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    schema_editor.execute(f"""
        CREATE TRIGGER {USER_TRIGGER}
        AFTER UPDATE OF id, password, is_active, email, username, is_staff, is_superuser
        ON {user} FOR EACH ROW EXECUTE FUNCTION {USER_FUNCTION}()
    """)
    schema_editor.execute(f"""
        CREATE FUNCTION {PROFILE_FUNCTION}() RETURNS trigger
        LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                DELETE FROM {challenge} WHERE owner_id = OLD.patient_id;
                RETURN OLD;
            END IF;
            IF (OLD.id, OLD.patient_id, OLD.firebase_uid, OLD.auth_token_version)
                IS DISTINCT FROM
               (NEW.id, NEW.patient_id, NEW.firebase_uid, NEW.auth_token_version) THEN
                DELETE FROM {challenge}
                  WHERE owner_id IN (OLD.patient_id, NEW.patient_id);
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    schema_editor.execute(f"""
        CREATE TRIGGER {PROFILE_TRIGGER}
        AFTER DELETE OR UPDATE OF id, patient_id, firebase_uid, auth_token_version
        ON {profile} FOR EACH ROW EXECUTE FUNCTION {PROFILE_FUNCTION}()
    """)


def uninstall(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    user, profile, challenge = tables(apps, schema_editor)
    schema_editor.execute(f"LOCK TABLE {user}, {profile} IN SHARE ROW EXCLUSIVE MODE")
    schema_editor.execute(f"DROP TRIGGER {PROFILE_TRIGGER} ON {profile}")
    schema_editor.execute(f"DROP TRIGGER {USER_TRIGGER} ON {user}")
    schema_editor.execute(f"DROP FUNCTION {PROFILE_FUNCTION}()")
    schema_editor.execute(f"DROP FUNCTION {USER_FUNCTION}()")
    schema_editor.execute(f"DELETE FROM {challenge}")


class Migration(migrations.Migration):
    dependencies = [("core", "0023_d1_session_challenge")]
    operations = [migrations.RunPython(install, uninstall)]
