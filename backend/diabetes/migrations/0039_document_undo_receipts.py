"""Add patient-scoped undo receipts and reading replay barriers."""
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("diabetes", "0038_logentry_document_undo_protected"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="DocumentUndoReceipt",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("report_id", models.PositiveBigIntegerField()),
                ("source_sha256", models.CharField(max_length=64)),
                ("removed_readings", models.PositiveIntegerField(default=0)),
                ("retained_readings", models.PositiveIntegerField(default=0)),
                ("patient", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=("patient", "report_id"), name="uniq_doc_undo_report"),
                models.UniqueConstraint(fields=("patient", "source_sha256"), name="uniq_doc_undo_source"),
            ]},
        ),
        migrations.CreateModel(
            name="DocumentUndoReading",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("client_uuid", models.UUIDField()),
                ("patient", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=("patient", "client_uuid"), name="uniq_doc_undo_reading"),
            ]},
        ),
    ]
