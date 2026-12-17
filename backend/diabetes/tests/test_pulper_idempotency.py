import uuid
from datetime import datetime

from django.contrib.auth.models import User
from django.test import TestCase

from diabetes.api.v1.imports import _make_client_uuid
from diabetes.models import DocumentReadingLink, LabReport, LogEntry
from diabetes.services.documents.schema import GlucoseReading, PulperOutput
from diabetes.services.documents.store import _make_uuid, persist
from diabetes.services.documents.pulper import ingest
from diabetes.services.import_identity import make_import_client_uuid


class PulperIdempotencyTest(TestCase):
    def setUp(self):
        self.patient = User.objects.create_user(username="pulper-idem-patient")

    def _output(self, source_sha256: str = "a" * 64) -> PulperOutput:
        output = ingest(
            b"timestamp,glucose,unit\n2026-08-20T08:15:00+02:00,126,mg/dL\n",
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
        output = ingest(b"timestamp,glucose\n2026-08-20T08:15:00+02:00,126\n",
                        "readings.csv", "text/csv")
        self.assertFalse(output.glucose_readings)
        result = persist(output, self.patient, "missing-unit")
        self.assertFalse(result.ok)
        self.assertFalse(LabReport.objects.filter(patient=self.patient).exists())
        self.assertFalse(LogEntry.objects.filter(patient=self.patient).exists())

    def test_same_document_different_batches_reuses_report_and_reading(self):
        first = persist(self._output(), self.patient, "batch-a")
        second = persist(self._output(), self.patient, "batch-b")

        self.assertTrue(first.ok, first.errors)
        self.assertTrue(second.ok, second.errors)
        self.assertEqual(first.lab_report_id, second.lab_report_id)
        self.assertEqual(first.glucose_readings_saved, 1)
        self.assertEqual(second.glucose_readings_saved, 0)
        self.assertEqual(second.glucose_duplicates, 1)
        self.assertEqual(LabReport.objects.filter(patient=self.patient).count(), 1)
        self.assertEqual(LogEntry.objects.filter(patient=self.patient).count(), 1)

        report = LabReport.objects.get(pk=first.lab_report_id)
        self.assertEqual(report.source_sha256, "a" * 64)
        self.assertEqual(report.glucose_readings_imported, 1)
        self.assertEqual(DocumentReadingLink.objects.count(), 1)
        self.assertTrue(DocumentReadingLink.objects.get(report=report).created_by_report)

    def test_same_source_hash_is_scoped_to_patient(self):
        other_patient = User.objects.create_user(username="pulper-idem-other")
        first = persist(self._output(), self.patient, "batch-a")
        second = persist(self._output(), other_patient, "batch-b")

        self.assertTrue(first.ok, first.errors)
        self.assertTrue(second.ok, second.errors)
        self.assertNotEqual(first.lab_report_id, second.lab_report_id)
        self.assertEqual(LabReport.objects.filter(source_sha256="a" * 64).count(), 2)
        self.assertEqual(LogEntry.objects.filter(source="import").count(), 2)

    def test_legacy_import_uuid_is_detected_by_clinical_identity(self):
        timestamp = datetime.fromisoformat("2026-08-20T08:15:00+02:00")
        LogEntry.objects.create(
            patient=self.patient,
            logged_at=timestamp,
            blood_sugar=126.0,
            client_uuid=uuid.uuid4(),
            source="import",
            meal_type="",
        )

        result = persist(self._output("b" * 64), self.patient, "batch-new")

        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.glucose_readings_saved, 0)
        self.assertEqual(result.glucose_duplicates, 1)
        self.assertEqual(LogEntry.objects.filter(patient=self.patient).count(), 1)
        link = DocumentReadingLink.objects.get(report_id=result.lab_report_id)
        self.assertFalse(link.created_by_report)
        self.assertEqual(link.reading.patient_id, self.patient.pk)

    def test_pulper_and_librelink_helpers_share_one_canonical_identity(self):
        local_time = datetime.fromisoformat("2026-08-20T08:15:00+02:00")
        utc_time = datetime.fromisoformat("2026-08-20T06:15:00+00:00")

        canonical = make_import_client_uuid(self.patient.pk, local_time, 126.0)
        self.assertEqual(
            canonical,
            _make_client_uuid(self.patient.pk, utc_time, 126.00),
        )
        self.assertEqual(
            canonical,
            _make_uuid(self.patient.pk, local_time, 126.0, "ignored-batch"),
        )

    def test_invalid_source_hash_fails_closed(self):
        result = persist(self._output("not-a-sha256"), self.patient, "batch-bad")

        self.assertFalse(result.ok)
        self.assertIsNone(result.lab_report_id)
        self.assertTrue(any("source_sha256" in error for error in result.errors))
        self.assertFalse(LabReport.objects.filter(patient=self.patient).exists())

    def test_same_source_different_timezone_refused_atomically(self):
        data = b"timestamp,glucose,unit\n2026-08-20 08:15:00,126,mg/dL\n"
        first_output = ingest(data, "synthetic.csv", "text/csv", source_timezone="UTC")
        second_output = ingest(data, "synthetic.csv", "text/csv", source_timezone="Africa/Casablanca")
        self.assertFalse(first_output.errors, first_output.errors)
        self.assertFalse(second_output.errors, second_output.errors)
        self.assertEqual(first_output.source_sha256, second_output.source_sha256)
        self.assertNotEqual(first_output.glucose_readings[0].timestamp, second_output.glucose_readings[0].timestamp)
        first = persist(first_output, self.patient, "first")
        self.assertTrue(first.ok, first.errors)
        report = LabReport.objects.get(pk=first.lab_report_id)
        proof = report.extraction_provenance
        before = list(LogEntry.objects.filter(patient=self.patient).values())
        result = persist(second_output, self.patient, "changed-zone")
        self.assertFalse(result.ok)
        self.assertEqual(result.errors, ["spreadsheet_existing_interpretation_conflict"])
        self.assertIsNone(result.lab_report_id)
        self.assertEqual(result.glucose_readings_saved, 0)
        self.assertEqual(list(LogEntry.objects.filter(patient=self.patient).values()), before)
        report.refresh_from_db()
        self.assertEqual(report.extraction_provenance, proof)
        self.assertEqual(report.glucose_readings_imported, 1)
        self.assertEqual(LabReport.objects.filter(patient=self.patient).count(), 1)
        equivalent = ingest(data, "synthetic.csv", "text/csv", source_timezone="Etc/UTC")
        replay = persist(equivalent, self.patient, "equivalent-zone")
        self.assertTrue(replay.ok, replay.errors)
        self.assertEqual(replay.glucose_duplicates, 1)
        self.assertEqual(replay.lab_report_id, first.lab_report_id)

    def test_same_source_different_date_order_refused(self):
        data = b"timestamp,glucose,unit\n08/09/2026 08:15:00,126,mg/dL\n"
        a = ingest(data, "synthetic.csv", "text/csv", source_timezone="UTC", source_date_order="DMY")
        b = ingest(data, "synthetic.csv", "text/csv", source_timezone="UTC", source_date_order="MDY")
        self.assertFalse(a.errors, a.errors)
        self.assertFalse(b.errors, b.errors)
        self.assertEqual(a.source_sha256, b.source_sha256)
        self.assertNotEqual(a.glucose_readings[0].timestamp, b.glucose_readings[0].timestamp)
        self.assertTrue(persist(a, self.patient, "dmy").ok)
        result = persist(b, self.patient, "mdy")
        self.assertEqual(result.errors, ["spreadsheet_existing_interpretation_conflict"])
        self.assertEqual(LogEntry.objects.filter(patient=self.patient).count(), 1)
        self.assertEqual(LabReport.objects.filter(patient=self.patient).count(), 1)
        other = User.objects.create_user(username="pulper-idem-clock-other")
        independent = persist(b, other, "mdy-other")
        self.assertTrue(independent.ok, independent.errors)
        self.assertEqual(LogEntry.objects.filter(patient=other).count(), 1)

    def test_existing_unproven_spreadsheet_is_not_reinterpreted(self):
        output = self._output()
        report = LabReport.objects.create(patient=self.patient, source_sha256=output.source_sha256,
            document_type=output.document_type, source_format=output.source_format)
        result = persist(output, self.patient, "legacy-unproven")
        self.assertEqual(result.errors, ["spreadsheet_existing_interpretation_conflict"])
        self.assertFalse(LogEntry.objects.filter(patient=self.patient).exists())
        report.refresh_from_db()
        self.assertEqual(report.extraction_provenance, {})

    def test_distinct_overlapping_files_preserve_shared_reading(self):
        a = ingest(b"timestamp,glucose,unit\n2026-08-20T08:15:00Z,126,mg/dL\n2026-08-20T08:20:00Z,127,mg/dL\n",
                   "a.csv", "text/csv")
        b = ingest(b"timestamp,glucose,unit\n2026-08-20T08:20:00Z,127,mg/dL\n2026-08-20T08:25:00Z,128,mg/dL\n",
                   "b.csv", "text/csv")
        self.assertFalse(a.errors, a.errors)
        self.assertFalse(b.errors, b.errors)
        first = persist(a, self.patient, "overlap-a")
        second = persist(b, self.patient, "overlap-b")
        self.assertTrue(first.ok, first.errors)
        self.assertTrue(second.ok, second.errors)
        self.assertNotEqual(first.lab_report_id, second.lab_report_id)
        self.assertEqual((first.glucose_readings_saved, second.glucose_readings_saved, second.glucose_duplicates), (2,1,1))
        self.assertEqual(LogEntry.objects.filter(patient=self.patient).count(), 3)
        self.assertEqual(LabReport.objects.filter(patient=self.patient).count(), 2)
        for result in (first, second):
            self.assertEqual(len(LabReport.objects.get(pk=result.lab_report_id).extraction_provenance["records"]), 2)


    def test_overlap_links_and_creation_origin(self):
        a = ingest(b"timestamp,glucose,unit\n2026-08-20T08:15:00Z,126,mg/dL\n2026-08-20T08:20:00Z,127,mg/dL\n",
                   "a.csv", "text/csv")
        b = ingest(b"timestamp,glucose,unit\n2026-08-20T08:20:00Z,127,mg/dL\n2026-08-20T08:25:00Z,128,mg/dL\n",
                   "b.csv", "text/csv")
        first = persist(a, self.patient, "a")
        second = persist(b, self.patient, "b")
        self.assertTrue(first.ok, first.errors)
        self.assertTrue(second.ok, second.errors)
        self.assertEqual(DocumentReadingLink.objects.count(), 4)
        shared = LogEntry.objects.get(patient=self.patient, blood_sugar=127)
        self.assertEqual(set(shared.document_links.values_list("report_id", "created_by_report")),
                         {(first.lab_report_id, True), (second.lab_report_id, False)})
        self.assertEqual(DocumentReadingLink.objects.filter(created_by_report=True).count(), 3)
        self.assertTrue(persist(a, self.patient, "replay").ok)
        self.assertEqual(DocumentReadingLink.objects.count(), 4)

    def test_manual_and_other_patient_never_linked(self):
        ts = datetime.fromisoformat("2026-08-20T08:15:00+02:00")
        manual = LogEntry.objects.create(patient=self.patient, logged_at=ts, blood_sugar=126, source="manual")
        other = User.objects.create_user(username="link-other")
        foreign = LogEntry.objects.create(patient=other, logged_at=ts, blood_sugar=126, source="import")
        result = persist(self._output(), self.patient, "isolated")
        self.assertTrue(result.ok, result.errors)
        link = DocumentReadingLink.objects.get()
        self.assertTrue(link.created_by_report)
        self.assertEqual(link.report.patient_id, self.patient.pk)
        self.assertEqual(link.reading.patient_id, self.patient.pk)
        self.assertNotIn(link.reading_id, (manual.pk, foreign.pk))
        self.assertEqual(LogEntry.objects.count(), 3)

    def test_ambiguous_legacy_identity_rolls_back_without_guess(self):
        ts = datetime.fromisoformat("2026-08-20T08:15:00+02:00")
        for _ in range(2):
            LogEntry.objects.create(patient=self.patient, logged_at=ts, blood_sugar=126,
                                    source="import", client_uuid=uuid.uuid4())
        result = persist(self._output(), self.patient, "ambiguous")
        self.assertEqual(result.errors, ["document_reading_identity_ambiguous"])
        self.assertEqual(LogEntry.objects.count(), 2)
        self.assertFalse(LabReport.objects.exists())
        self.assertFalse(DocumentReadingLink.objects.exists())

    def test_historical_report_not_backfilled_by_assumption(self):
        LabReport.objects.create(patient=self.patient, source_sha256="f"*64, source_format="csv")
        LogEntry.objects.create(patient=self.patient, blood_sugar=126, source="import")
        self.assertFalse(DocumentReadingLink.objects.exists())
