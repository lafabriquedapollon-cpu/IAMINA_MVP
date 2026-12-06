"""Scope challenges; discard all experimental proofs on upgrade and rollback."""
from django.db import migrations, models


def purge(apps, schema_editor):
    challenge = apps.get_model("core", "D1SessionChallenge")
    # Use the exact migration connection; no identity or clinical writes.
    challenge.objects.using(schema_editor.connection.alias).all().delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0024_d1_session_identity_invalidation")]
    operations = [
        migrations.AddField(
            model_name="d1sessionchallenge",
            name="scope",
            field=models.CharField(max_length=16, default="probe"),
        ),
        migrations.AddConstraint(
            model_name="d1sessionchallenge",
            constraint=models.CheckConstraint(
                condition=models.Q(scope__in=("probe", "vault_hold")),
                name="core_d1_session_scope_valid",
            ),
        ),
        migrations.RunPython(purge, purge),
    ]
