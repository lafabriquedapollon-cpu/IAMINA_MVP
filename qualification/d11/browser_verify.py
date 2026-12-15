"""Independent ORM witness after the browser has completed."""
from datetime import datetime, timezone
from django.db import connection
from django.contrib.auth.models import User
from diabetes.models import LabReport, LogEntry
assert connection.settings_dict["HOST"]=="127.0.0.1"
assert connection.settings_dict["NAME"]=="iamina_d11_ci"
users=User.objects.filter(username__startswith="d11-")
assert users.count()==8
assert LabReport.objects.count()==8
assert LogEntry.objects.count()==8
for user in users:
    report=LabReport.objects.get(patient=user)
    row=LogEntry.objects.get(patient=user)
    assert report.glucose_readings_imported==1
    assert float(row.blood_sugar)==126
    assert row.logged_at==datetime(2026,8,14,7,15,tzinfo=timezone.utc)
    assert row.source=="import"
print("D11_BROWSER_DB_WITNESS_PASS 8/8")
