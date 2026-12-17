"""D11-05 independent support protection; entirely synthetic data."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connection, connections
from django.test import Client, TestCase, TransactionTestCase
from django.utils import timezone

from diabetes.models import DocumentReadingLink, LabReport, LogEntry
from diabetes.models.lab_report import DocumentUndoReceipt, DocumentUndoReading
from diabetes.services.documents.undo import undo_document
from diabetes.services.documents.pulper import ingest
from diabetes.services.documents.store import persist
from diabetes.tests.test_api import create_patient

DATA = b"timestamp,glucose,unit\n2026-08-20T08:15:00Z,126,mg/dL\n"
EQUIVALENT = b"timestamp,glucose,unit\n2026-08-20T09:15:00+01:00,126,mg/dL\n"
LEGACY = b"Device Timestamp,Glucose Value,Glucose Unit\n20-08-2026 08:15,126,mg/dL\n"


class UndoProtectionTest(TestCase):
    def setUp(self):
        self.patient = create_patient("d11-undo-a", "d11-undo-a@example.invalid")
        self.other = create_patient("d11-undo-b", "d11-undo-b@example.invalid")
        self.client = Client()
        self.client.force_login(self.patient)

    def document(self):
        out = ingest(DATA, "synthetic.csv", "text/csv")
        self.assertFalse(out.errors, out.errors)
        result = persist(out, self.patient, "synthetic-batch")
        self.assertTrue(result.ok, result.errors)
        return LogEntry.objects.get(patient=self.patient, source="import")

    def legacy(self):
        with timezone.override("UTC"):
            response = self.client.post("/api/v1/import/librelink", {
                "csv_file": SimpleUploadedFile("synthetic.csv", LEGACY, content_type="text/csv"),
            })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"], response.json())
        return response.json()

    def test_new_reviewed_document_only_and_replay(self):
        row = self.document()
        self.assertFalse(row.document_undo_protected)
        self.assertFalse(self.document().document_undo_protected)
        self.assertTrue(DocumentReadingLink.objects.get(reading=row).created_by_report)
        manual = LogEntry.objects.create(patient=self.patient, blood_sugar=126, source="manual")
        historical = LogEntry.objects.create(patient=self.other, blood_sugar=126, source="import")
        self.assertTrue(manual.document_undo_protected)
        self.assertTrue(historical.document_undo_protected)

    def test_legacy_duplicate_protects_same_patient_without_new_row(self):
        row = self.document()
        other = LogEntry.objects.create(patient=self.other, blood_sugar=126,
            source="import", logged_at=row.logged_at, document_undo_protected=False)
        result = self.legacy()
        self.assertEqual((result["imported"], result["duplicates"]), (0, 1))
        row.refresh_from_db()
        other.refresh_from_db()
        self.assertTrue(row.document_undo_protected)
        self.assertFalse(other.document_undo_protected)
        self.assertTrue(self.document().document_undo_protected)
        self.assertEqual(LogEntry.objects.count(), 2)

    def test_legacy_first_remains_protected_after_document_link(self):
        self.assertEqual(self.legacy()["imported"], 1)
        row = self.document()
        self.assertTrue(row.document_undo_protected)
        self.assertFalse(DocumentReadingLink.objects.get(reading=row).created_by_report)
        self.assertEqual(LogEntry.objects.count(), 1)

    def test_journal_edit_protects_row_and_cross_patient_does_not(self):
        row = self.document()
        self.client.force_login(self.other)
        response = self.client.patch(f"/api/v1/logs/{row.pk}", data={"meal_description": "synthetic"},
                                     content_type="application/json")
        self.assertEqual(response.status_code, 404)
        row.refresh_from_db()
        self.assertFalse(row.document_undo_protected)
        self.client.force_login(self.patient)
        response = self.client.patch(f"/api/v1/logs/{row.pk}", data={"meal_description": "synthetic"},
                                     content_type="application/json")
        self.assertEqual(response.status_code, 200)
        row.refresh_from_db()
        self.assertTrue(row.document_undo_protected)
        self.assertEqual(row.meal_description, "synthetic")
        self.assertTrue(self.document().document_undo_protected)

    def test_offline_batch_snapshot_protects_row(self):
        row = self.document()
        data = [{"client_uuid": str(row.client_uuid), "logged_at": row.logged_at.isoformat(),
                 "blood_sugar": 126, "source": "manual"}]
        self.client.force_login(self.other)
        response = self.client.post("/api/v1/logs/batch", data=data, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["synced_ids"])
        row.refresh_from_db()
        self.assertFalse(row.document_undo_protected)
        self.client.force_login(self.patient)
        response = self.client.post("/api/v1/logs/batch", data=data, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["synced_ids"], [str(row.client_uuid)])
        row.refresh_from_db()
        self.assertTrue(row.document_undo_protected)
        self.assertEqual(row.source, "manual")
        self.assertEqual(LogEntry.objects.count(), 1)


    def test_undo_idempotent_and_rejects_old_replays(self):
        row = self.document()
        report = DocumentReadingLink.objects.get(reading=row).report
        url = f"/api/v1/documents/{report.pk}/undo"
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.client.force_login(self.patient)
        with patch("diabetes.services.documents.undo._invalidate_after_commit") as invalidator:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(url)
                self.assertEqual(response.status_code, 200, response.content)
            invalidator.assert_called_once_with(self.patient.pk)
        self.assertEqual(response.json()["removed_readings"], 1)
        self.assertFalse(LogEntry.objects.filter(pk=row.pk).exists())
        self.assertFalse(LabReport.objects.filter(pk=report.pk).exists())
        self.assertEqual(self.client.post(url).json(), response.json())
        self.assertEqual(DocumentUndoReceipt.objects.filter(patient=self.patient).count(), 1)
        self.assertEqual(DocumentUndoReading.objects.filter(patient=self.patient).count(), 1)
        data = {"client_uuid": str(row.client_uuid), "logged_at": row.logged_at.isoformat(),
                "blood_sugar": 126, "source": "manual"}
        self.assertEqual(self.client.post("/api/v1/logs", data=data,
                         content_type="application/json").status_code, 409)
        batch = self.client.post("/api/v1/logs/batch", data=[data], content_type="application/json")
        self.assertEqual(batch.status_code, 200)
        self.assertFalse(batch.json()["synced_ids"])
        self.assertIn("document_reading_undone", batch.json()["errors"][0])
        output = ingest(DATA, "synthetic.csv", "text/csv")
        self.assertEqual(persist(output, self.patient, "old").errors, ["document_source_undone"])
        other_output = ingest(EQUIVALENT, "other.csv", "text/csv")
        self.assertFalse(other_output.errors, other_output.errors)
        self.assertTrue(other_output.is_usable)
        self.assertEqual(persist(other_output, self.patient, "old-other").errors,
                         ["document_reading_undone"])
        with timezone.override("UTC"):
            legacy = self.client.post("/api/v1/import/librelink", {
                "csv_file": SimpleUploadedFile("synthetic.csv", LEGACY, content_type="text/csv"),
            })
        self.assertFalse(legacy.json()["ok"])
        self.assertFalse(LogEntry.objects.filter(patient=self.patient).exists())
        self.assertFalse(LabReport.objects.filter(patient=self.patient).exists())
        self.assertTrue(persist(output, self.other, "other-patient").ok)

    def test_typed_undo_status_checks_only_exact_owned_uuids(self):
        import uuid
        row = self.document()
        report = DocumentReadingLink.objects.get(reading=row).report
        retained = LogEntry.objects.create(patient=self.patient, source="manual",
            blood_sugar=129, client_uuid=uuid.uuid4())
        unknown = str(uuid.uuid4())
        undo_document(patient_id=self.patient.pk, report_id=report.pk)
        url = "/api/v1/logs/document-undo-status"
        ids = [str(retained.client_uuid), str(row.client_uuid), unknown]
        response = self.client.post(url, data={"client_uuids": ids},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {
            "patient_id": self.patient.pk, "checked_ids": ids,
            "undone_ids": [str(row.client_uuid)],
        })
        self.client.force_login(self.other)
        response = self.client.post(url, data={"client_uuids": ids},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "patient_id": self.other.pk, "checked_ids": ids, "undone_ids": [],
        })
        self.client.logout()
        response = self.client.post(url, data={"client_uuids": ids},
                                    content_type="application/json")
        self.assertIn(response.status_code, (401, 403))

    def test_typed_undo_status_rejects_unbounded_or_ambiguous_requests(self):
        import uuid
        url = "/api/v1/logs/document-undo-status"
        value = str(uuid.uuid4())
        for ids in ([], [value, value], ["invalid"], [str(uuid.uuid4()) for _ in range(201)]):
            with self.subTest(size=len(ids)):
                response = self.client.post(url, data={"client_uuids": ids},
                                            content_type="application/json")
                self.assertEqual(response.status_code, 422)

    def test_undo_shared_then_last_source(self):
        row = self.document()
        original = DocumentReadingLink.objects.get(reading=row).report
        output = ingest(EQUIVALENT, "overlap.csv", "text/csv")
        self.assertFalse(output.errors, output.errors)
        self.assertTrue(output.is_usable)
        second = persist(output, self.patient, "overlap")
        self.assertTrue(second.ok, second.errors)
        first_receipt = undo_document(patient_id=self.patient.pk, report_id=original.pk)
        self.assertEqual((first_receipt.removed_readings, first_receipt.retained_readings), (0, 1))
        self.assertTrue(LogEntry.objects.filter(pk=row.pk).exists())
        last_receipt = undo_document(patient_id=self.patient.pk, report_id=second.lab_report_id)
        self.assertEqual((last_receipt.removed_readings, last_receipt.retained_readings), (1, 0))
        self.assertFalse(LogEntry.objects.filter(pk=row.pk).exists())

    def test_undo_independent_source_retained(self):
        row = self.document()
        report = DocumentReadingLink.objects.get(reading=row).report
        self.legacy()
        receipt = undo_document(patient_id=self.patient.pk, report_id=report.pk)
        self.assertEqual((receipt.removed_readings, receipt.retained_readings), (0, 1))
        self.assertTrue(LogEntry.objects.filter(pk=row.pk).exists())
        self.assertFalse(DocumentUndoReading.objects.filter(patient=self.patient).exists())

    def test_undo_rolls_back_if_reconciliation_fails(self):
        row = self.document()
        report = DocumentReadingLink.objects.get(reading=row).report
        with patch("diabetes.services.documents.undo._reconcile", side_effect=RuntimeError("synthetic")):
            with self.assertRaises(RuntimeError):
                undo_document(patient_id=self.patient.pk, report_id=report.pk)
        self.assertTrue(LogEntry.objects.filter(pk=row.pk).exists())
        self.assertTrue(LabReport.objects.filter(pk=report.pk).exists())
        self.assertTrue(DocumentReadingLink.objects.filter(reading=row, report=report).exists())
        self.assertFalse(DocumentUndoReceipt.objects.filter(patient=self.patient).exists())
        self.assertFalse(DocumentUndoReading.objects.filter(patient=self.patient).exists())

    def test_undo_rejects_cross_patient_link(self):
        row = self.document()
        report = DocumentReadingLink.objects.get(reading=row).report
        foreign = LogEntry.objects.create(patient=self.other, source="import", blood_sugar=126)
        DocumentReadingLink.objects.create(report=report, reading=foreign)
        response = self.client.post(f"/api/v1/documents/{report.pk}/undo")
        self.assertEqual(response.status_code, 409)
        self.assertTrue(LogEntry.objects.filter(pk=row.pk).exists())
        self.assertTrue(LogEntry.objects.filter(pk=foreign.pk).exists())
        self.assertFalse(DocumentUndoReceipt.objects.filter(patient=self.patient).exists())


@skipUnless(connection.vendor == "postgresql", "requires PostgreSQL row locks")
class UndoPostgresRaceTest(TransactionTestCase):
    def setUp(self):
        self.patient = create_patient("d11-undo-race", "d11-undo-race@example.invalid")
        self.output = ingest(DATA, "race.csv", "text/csv")
        result = persist(self.output, self.patient, "race")
        self.assertTrue(result.ok, result.errors)
        self.report_id = result.lab_report_id
        self.uuid = LogEntry.objects.get(patient=self.patient).client_uuid

    def parallel(self, a, b):
        barrier = Barrier(2)

        def worker(operation):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return operation()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker, operation) for operation in (a, b)]
            return [future.result(timeout=20) for future in futures]

    def undo(self):
        return undo_document(patient_id=self.patient.pk, report_id=self.report_id)

    def assert_erased_once(self):
        self.assertFalse(LogEntry.objects.filter(patient=self.patient).exists())
        self.assertFalse(LabReport.objects.filter(patient=self.patient).exists())
        self.assertEqual(DocumentUndoReceipt.objects.filter(patient=self.patient).count(), 1)
        self.assertEqual(DocumentUndoReading.objects.filter(patient=self.patient, client_uuid=self.uuid).count(), 1)

    def test_concurrent_undo_is_idempotent(self):
        a, b = self.parallel(self.undo, self.undo)
        self.assertEqual(a.pk, b.pk)
        self.assertEqual(a.removed_readings, 1)
        self.assert_erased_once()

    def test_concurrent_same_document_replay_cannot_resurrect(self):
        def replay():
            actor = User.objects.get(pk=self.patient.pk)
            return persist(self.output, actor, "replay")

        receipt, replay_result = self.parallel(self.undo, replay)
        self.assertEqual(receipt.removed_readings, 1)
        if replay_result.ok:
            self.assertEqual(replay_result.lab_report_id, self.report_id)
            self.assertEqual(replay_result.glucose_readings_saved, 0)
        else:
            self.assertEqual(replay_result.errors, ["document_source_undone"])
        self.assert_erased_once()
