"""Migrate the historical Pulper tests to the stricter v3 CSV contract.
Only applied in the disposable CI worktree, after the candidate.
No skipped tests or relaxed clinical/security assertions.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
tests=root/"backend/diabetes/tests"
def one(s,old,new):
    assert s.count(old)==1, repr(old[:100])
    return s.replace(old,new,1)
def save(p,s):
    compile(s,str(p),"exec")
    p.write_text(s,encoding="utf-8")
p=tests/"test_pulper_idempotency.py"
s=p.read_text()
s=one(s,"from diabetes.services.documents.store import _make_uuid, persist","from diabetes.services.documents.store import _make_uuid, persist\nfrom diabetes.services.documents.pulper import ingest")
a=s.index("        return PulperOutput(",s.index("    def _output("))
b=s.index("    def test_same_document",a)
s=s[:a]+'''        output = ingest(
            b"timestamp,glucose,unit\\n2026-08-20T08:15:00+02:00,126,mg/dL\\n",
            "readings.csv", "text/csv",
        )
        self.assertFalse(output.errors, output.errors)
        self.assertEqual(len(output.glucose_readings), 1)
        self.assertEqual(output.extractor_version, "3")
        # Preserve the original controlled hash scenarios, including malformed hashes.
        output.source_sha256 = source_sha256
        return output

    def test_legacy_csv_batch_requires_reimport(self):
        output = self._output()
        output.extractor_version = "2"
        result = persist(output, self.patient, "legacy")
        self.assertFalse(result.ok)
        self.assertIn("csv_reimport_required", result.errors)
        self.assertFalse(LabReport.objects.filter(patient=self.patient).exists())
        self.assertFalse(LogEntry.objects.filter(patient=self.patient).exists())

    def test_missing_unit_is_rejected_without_writes(self):
        output = ingest(b"timestamp,glucose\\n2026-08-20T08:15:00+02:00,126\\n",
                        "readings.csv", "text/csv")
        self.assertFalse(output.glucose_readings)
        result = persist(output, self.patient, "missing-unit")
        self.assertFalse(result.ok)
        self.assertFalse(LabReport.objects.filter(patient=self.patient).exists())
        self.assertFalse(LogEntry.objects.filter(patient=self.patient).exists())

'''+s[b:]
save(p,s)
p=tests/"test_pulper_provenance.py"
s=p.read_text()
assert s.count('"timestamp,glucose\\n"')==2
assert s.count('"2026-08-20T08:15:00+01:00,126\\n"')==2
s=s.replace('"timestamp,glucose\\n"','"timestamp,glucose,unit\\n"').replace('"2026-08-20T08:15:00+01:00,126\\n"','"2026-08-20T08:15:00+01:00,126,mg/dL\\n"')
a=s.index("class PulperSpreadsheetProvenanceTest")
s=s[:a]+one(s[a:],'self.assertEqual(output.extractor_version, "2")','self.assertEqual(output.extractor_version, "3")')
save(p,s)
p=tests/"test_pulper_security.py"
s=p.read_text()
a=s.index("    def test_spreadsheet_row_limit_is_enforced_before_mapping")
b=s.index("class PulperRawRetentionSecurityTest",a)
s=s[:a]+'''    def test_spreadsheet_row_limit_is_enforced_before_mapping(self):
        # Exercise the real CSV reader, not the removed pandas.read_csv path.
        payload = b"timestamp,glucose,unit\\n" + (
            b"2026-08-20T08:15:00+01:00,126,mg/dL\\n" * 100_001
        )
        with self.assertRaisesRegex(DocumentSecurityError, "spreadsheet_row_limit"):
            extract_spreadsheet(payload, "readings.csv")

    def test_spreadsheet_row_limit_accepts_exact_boundary(self):
        payload = b"timestamp,glucose,unit\\n" + (
            b"2026-08-20T08:15:00+01:00,126,mg/dL\\n" * 2
        )
        with patch("diabetes.services.documents.extractors.spreadsheet._MAX_ROWS", 2):
            readings, _, _ = extract_spreadsheet(payload, "readings.csv")
        self.assertEqual(len(readings), 2)


'''+s[b:]
save(p,s)
p=tests/"test_pulper_shield_timestamp.py"
s=p.read_text()
s=one(s,"from types import SimpleNamespace\nfrom unittest.mock import MagicMock, patch\n\nfrom django.test import SimpleTestCase","from django.contrib.auth.models import User\nfrom django.test import SimpleTestCase, TestCase\nfrom diabetes.models import LabReport, LogEntry")
a=s.index("    def test_persist_does_not_replace_missing_timestamp_with_now")
assert "filter_report.return_value.update.assert_called_once()" in s[a:]
s=s[:a]+'''class PulperTimestampPersistenceTest(TestCase):
    def setUp(self):
        self.patient = User.objects.create_user(username="pulper-clock-fixture")

    def test_persist_does_not_replace_missing_timestamp_with_now(self):
        output = PulperOutput(
            glucose_readings=[GlucoseReading(value_mgdl=123, timestamp=None)],
            confidence=1.0,
        )
        result = persist(output, self.patient, "batch-1")
        self.assertFalse(result.ok)
        self.assertIsNone(result.lab_report_id)
        self.assertEqual(result.glucose_readings_saved, 0)
        self.assertTrue(any("sans timestamp explicite" in error for error in result.errors))
        self.assertFalse(LogEntry.objects.filter(patient=self.patient).exists())
        self.assertFalse(LabReport.objects.filter(patient=self.patient).exists())

    def test_persist_keeps_aware_timestamp_instant_when_canonicalized_to_utc(self):
        timestamp = "2026-01-15T10:20:30+01:00"
        output = PulperOutput(
            glucose_readings=[GlucoseReading(value_mgdl=123, timestamp=timestamp)],
            confidence=1.0,
        )
        result = persist(output, self.patient, "batch-1")
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.glucose_readings_saved, 1)
        logged_at = LogEntry.objects.get(patient=self.patient).logged_at
        source_instant = datetime.fromisoformat(timestamp).astimezone(timezone.utc)
        self.assertEqual(logged_at, source_instant)
        self.assertEqual(logged_at.utcoffset(), timedelta(0))
        self.assertEqual(LabReport.objects.get(pk=result.lab_report_id).glucose_readings_imported, 1)
'''
save(p,s)
print("D11 regression fixtures migrated: 4 files, 3 added tests, no skips")
