"""Ephemeral synthetic PostgreSQL fixtures for D11 undo browser qualification."""
import json, os, uuid
from pathlib import Path
from django.db import connection
from django.contrib.auth.models import User
from core.native_auth import issue_native_token
from diabetes.tests.test_api import create_patient
from diabetes.models import LogEntry, DocumentReadingLink
from diabetes.models.lab_report import DocumentUndoReading
from diabetes.services.documents.pulper import ingest
from diabetes.services.documents.store import persist

assert os.environ.get("GITHUB_ACTIONS") == "true"
assert connection.vendor == "postgresql"
assert connection.settings_dict["HOST"] == "127.0.0.1"
assert connection.settings_dict["NAME"] == "iamina_d11_ci"
assert not User.objects.exists()
out = {}
for engine in ("chromium", "webkit"):
    a = create_patient("undo-a-" + engine, "undo-a-" + engine + "@example.invalid")
    b = create_patient("undo-b-" + engine, "undo-b-" + engine + "@example.invalid")
    doc = ingest(b"timestamp,glucose,unit\n2026-08-20T08:15:00Z,126,mg/dL\n", "synthetic.csv", "text/csv")
    assert not doc.errors
    result = persist(doc, a, "undo-browser-" + engine)
    assert result.ok
    reading = LogEntry.objects.get(patient=a, source="import")
    report = DocumentReadingLink.objects.get(reading=reading).report
    out[engine] = dict(patient=a.pk, other=b.pk, token=issue_native_token(a),
        otherToken=issue_native_token(b), report=report.pk, undone=str(reading.client_uuid),
        survivor=str(uuid.uuid4()))
path = Path(os.environ["D11_TOKEN_FILE"])
path.write_text(json.dumps(out))
path.chmod(0o600)
print("D11_UNDO_SEED_PASS 2/2")
