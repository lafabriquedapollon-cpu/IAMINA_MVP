"""D11-05 independent support protection; entirely synthetic data."""
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.utils import timezone

from diabetes.models import DocumentReadingLink, LogEntry
from diabetes.services.documents.pulper import ingest
from diabetes.services.documents.store import persist
from diabetes.tests.test_api import create_patient

DATA = b"timestamp,glucose,unit\n2026-08-20T08:15:00Z,126,mg/dL\n"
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
