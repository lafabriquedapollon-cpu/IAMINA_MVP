"""Conservative origin protection, no eligibility backfill for existing data."""
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("diabetes", "0037_document_reading_link")]
    operations = [
        migrations.AddField(
            model_name="logentry",
            name="document_undo_protected",
            field=models.BooleanField(default=True, editable=False),
        ),
    ]
