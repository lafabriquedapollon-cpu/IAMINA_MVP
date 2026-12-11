"""Create an empty non-authorizing inventory. No backfill of any kind."""
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0021_d3_feature_intent"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="D1VaultInventory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("state", models.CharField(choices=[("unknown", "Unknown"), ("legacy", "Legacy"), ("held", "Held")], default="unknown", max_length=16)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("owner", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="d1_vault_inventory", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(condition=models.Q(state__in=("unknown", "legacy", "held")), name="core_d1_inventory_negative_only"),
                ],
            },
        ),
    ]
