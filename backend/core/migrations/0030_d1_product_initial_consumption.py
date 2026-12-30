"""Separate product lifecycle event. Existing qualification records remain untouched."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models.functions import Length
from django.db.models.lookups import Exact


GUARD = "core_d1_product_initial_guard"


def tables(apps, schema_editor):
    q = schema_editor.quote_name
    return tuple(q(apps.get_model("core", name)._meta.db_table) for name in (
        "D1AccountBirth", "D1ProvisionOperation", "D1WebAuthnCredential",
        "D1VaultInventory", "D1ProductInitialConsumption", "D1WebAuthnCeremony",
    ))


def install(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    birth, qualification, credential, inventory, product, ceremony = tables(apps, schema_editor)
    schema_editor.execute(
        f"LOCK TABLE {birth}, {qualification}, {credential}, {inventory}, {product}, {ceremony} "
        "IN SHARE ROW EXCLUSIVE MODE"
    )
    # This is a consistency guard under the existing restricted application
    # principal, not an independent WebAuthn verifier or trust root.
    # Shared monotone birth flag makes qualification and product initialization
    # mutually exclusive without modifying either qualification trigger.
    schema_editor.execute(f"""
        CREATE FUNCTION {GUARD}() RETURNS trigger
        LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                RAISE EXCEPTION 'D1 product lifecycle mutation refused' USING ERRCODE='23514';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM {credential}
                 WHERE owner_id=NEW.owner_id AND profile_anchor=NEW.profile_anchor
                   AND origin=NEW.origin AND NOT held)
               OR EXISTS (SELECT 1 FROM {inventory} WHERE owner_id=NEW.owner_id)
               OR EXISTS (SELECT 1 FROM {qualification} WHERE owner_id=NEW.owner_id)
               OR NEW.consumed_at > clock_timestamp() THEN
                RAISE EXCEPTION 'D1 product lifecycle context refused' USING ERRCODE='23514';
            END IF;
            UPDATE {birth} SET provision_started=TRUE
             WHERE owner_id=NEW.owner_id AND birth_nonce=NEW.birth_nonce
               AND profile_anchor=NEW.profile_anchor AND origin=NEW.origin
               AND NOT held AND NOT provision_started;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'D1 product lifecycle birth refused' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    schema_editor.execute(f"""
        CREATE TRIGGER {GUARD} BEFORE INSERT OR UPDATE ON {product}
        FOR EACH ROW EXECUTE FUNCTION {GUARD}()
    """)


def uninstall(apps, schema_editor):
    alias = schema_editor.connection.alias
    if schema_editor.connection.vendor == "postgresql":
        birth, qualification, credential, inventory, product, ceremony = tables(apps, schema_editor)
        schema_editor.execute(
            f"LOCK TABLE {birth}, {qualification}, {credential}, {inventory}, {product}, {ceremony} "
            "IN ACCESS EXCLUSIVE MODE"
        )
    # Irreversible product consumption cannot be reset by rollback. Refuse if
    # any shared birth flag is consumed, even if an event row was removed.
    if (apps.get_model("core", "D1AccountBirth").objects.using(alias)
            .filter(provision_started=True).exists()
        or apps.get_model("core", "D1ProductInitialConsumption").objects.using(alias).exists()
        or apps.get_model("core", "D1WebAuthnCeremony").objects.using(alias)
            .filter(purpose__in=("initial", "open")).exists()):
        raise RuntimeError("D1 product lifecycle rollback refused: nonempty state")
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(f"DROP TRIGGER {GUARD} ON {product}")
        schema_editor.execute(f"DROP FUNCTION {GUARD}()")


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0029_d1_provision_operation"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.RemoveConstraint(
            model_name="d1webauthnceremony", name="d1_wa_ceremony_purpose_valid",
        ),
        migrations.AddConstraint(
            model_name="d1webauthnceremony",
            constraint=models.CheckConstraint(
                condition=(models.Q(purpose="enroll", create_challenge__isnull=False)
                           & Exact(Length("create_challenge"), 32))
                | models.Q(purpose__in=("assert", "reserve", "redeem", "initial", "open"),
                           create_challenge__isnull=True),
                name="d1_wa_ceremony_purpose_valid",
            ),
        ),
        migrations.CreateModel(
            name="D1ProductInitialConsumption",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                          serialize=False, verbose_name="ID")),
                ("operation_id", models.CharField(max_length=64, unique=True)),
                ("ceremony_id", models.CharField(max_length=64, unique=True)),
                ("session_digest", models.CharField(max_length=64)),
                ("credential_digest", models.CharField(max_length=64)),
                ("birth_nonce", models.CharField(max_length=64)),
                ("profile_anchor", models.PositiveBigIntegerField()),
                ("origin", models.CharField(max_length=255)),
                ("consumed_at", models.DateTimeField()),
                ("owner", models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="d1_product_initial_consumption",
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(condition=models.Q(profile_anchor__gt=0),
                                           name="d1_product_initial_profile_positive"),
                    *[
                        models.CheckConstraint(
                            condition=models.Q(**{field + "__regex": r"^[0-9a-f]{64}$"}),
                            name="d1_product_initial_" + field + "_valid",
                        )
                        for field in ("operation_id", "ceremony_id", "session_digest",
                                      "credential_digest", "birth_nonce")
                    ],
                ],
            },
        ),
        migrations.RunPython(install, uninstall),
    ]
