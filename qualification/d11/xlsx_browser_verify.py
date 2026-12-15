"""Independent ORM witness after the browser has completed."""
from datetime import datetime, timezone
from django.db import connection
from django.contrib.auth.models import User
from diabetes.models import LabReport, LogEntry
assert connection.settings_dict["HOST"]=="127.0.0.1"
assert connection.settings_dict["NAME"]=="iamina_d11_ci"
users=User.objects.filter(username__startswith="d11-")
assert users.count()==12
assert LabReport.objects.count()==12
assert LogEntry.objects.count()==12
for user in users:
    report=LabReport.objects.get(patient=user)
    row=LogEntry.objects.get(patient=user)
    assert report.glucose_readings_imported==1
    assert float(row.blood_sugar)==126
    assert row.logged_at==datetime(2026,8,20,7,15,tzinfo=timezone.utc)
    assert row.source=="import"
    assert report.source_format=="excel"
    evidence=report.extraction_provenance
    assert evidence["source_sha256"]==report.source_sha256
    assert evidence["extractor_version"]=="4"
    assert len(evidence["records"])==1
    for key in ("value_mgdl","timestamp"):
        field=evidence["records"][0]["fields"][key]
        assert field["evidence_verified"] and field["source_ref"].startswith("sheet:1;row:2;column:")
    assert not report.raw_text
print("D11_XLSX_BROWSER_DB_WITNESS_PASS 12/12")
