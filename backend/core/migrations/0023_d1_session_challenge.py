"""Empty challenge storage only; no account backfill or authority."""
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0022_d1_vault_inventory"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="D1SessionChallenge",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nonce", models.CharField(max_length=64, unique=True)),
                ("public_key", models.BinaryField(max_length=256)),
                ("auth_version", models.PositiveIntegerField()),
                ("expires_at", models.DateTimeField()),
                ("consumed", models.BooleanField(default=False)),
                ("owner", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="d1_session_challenge", to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
