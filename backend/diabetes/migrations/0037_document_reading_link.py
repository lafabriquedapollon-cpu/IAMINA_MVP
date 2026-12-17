"""Explicit document-reading provenance; no historical backfill."""
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("diabetes", "0036_labreport_reported_statistics_choice")]
    operations = [
        migrations.CreateModel(
            name="DocumentReadingLink",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_by_report", models.BooleanField(default=False)),
                ("report", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="reading_links", to="diabetes.labreport")),
                ("reading", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="document_links", to="diabetes.logentry")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("report", "reading"), name="uniq_document_reading_link")]},
        ),
    ]
