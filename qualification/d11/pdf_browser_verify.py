"""Independent PostgreSQL witness, synthetic browser fixtures only."""
from django.db import connection
from django.contrib.auth.models import User
from diabetes.models import LabReport, LogEntry
assert connection.settings_dict["HOST"]=="127.0.0.1"
assert connection.settings_dict["NAME"]=="iamina_d11_ci"
users=User.objects.filter(username__startswith="d11-")
assert users.count()==12
assert LabReport.objects.count()==24
assert not LogEntry.objects.exists()
for user in users:
    report=LabReport.objects.get(patient=user,document_type='lab_report')
    assert report.glucose_readings_imported==0
    assert float(report.hba1c_pct)==7.24
    assert float(report.fasting_glucose_mgdl)==126.5
    assert report.source_format=="pdf"
    proof=report.extraction_provenance
    assert proof["source_sha256"]==report.source_sha256
    assert proof["extractor_version"]=="3"
    assert proof["parser_model"]=="synthetic-fixture"
    for name,ref,raw in (("hba1c_pct","text:L0002","7.24 %"),("fasting_glucose_mgdl","text:L0003","126.5 mg/dL")):
        field=proof["fields"]["lab_values."+name]
        assert field["evidence_verified"] and field["source_ref"]==ref and field["raw_value"]==raw
    assert not report.raw_text
    aggregate=LabReport.objects.get(patient=user,document_type="reported_glucose_statistics")
    stats=aggregate.extraction_provenance["reported_statistics"]
    assert aggregate.hba1c_pct is None and aggregate.fasting_glucose_mgdl is None
    assert aggregate.glucose_readings_imported==0 and not aggregate.raw_text
    assert stats["source_sha256"]==aggregate.source_sha256 and len(stats["fields"])==16
    assert stats["fields"]["mean_glucose"]["raw_value"]==("8,50" if "-fr-" in user.username else "154.50")
    assert stats["fields"]["gmi"]["value"]=="7.24"
print("D11_PDF_BROWSER_DB_WITNESS_PASS 12/12")
