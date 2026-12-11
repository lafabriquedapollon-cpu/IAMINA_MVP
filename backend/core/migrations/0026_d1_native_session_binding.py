"""Bind D1 proofs to native sessions; purge experimental proofs both ways."""
from django.db import migrations, models


def purge(apps, schema_editor):
    apps.get_model("core", "D1SessionChallenge").objects.using(
        schema_editor.connection.alias).all().delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0025_d1_session_operation_scope")]
    operations = [
        migrations.AddField(
            model_name="d1sessionchallenge",
            name="session_digest",
            field=models.CharField(max_length=64, blank=True, default=""),
        ),
        migrations.AddConstraint(
            model_name="d1sessionchallenge",
            constraint=models.CheckConstraint(
                condition=models.Q(session_digest="") | models.Q(session_digest__regex=r"^[0-9a-f]{64}$"),
                name="core_d1_session_digest_valid",
            ),
        ),
        migrations.RunPython(purge, purge),
    ]
