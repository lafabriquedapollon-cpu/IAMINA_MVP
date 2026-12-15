"""Real HTTP confirmation scope tests; all users and data are synthetic."""
from datetime import datetime, timezone

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase

from diabetes.api.v1.documents import _pending_key
from diabetes.models import LabReport, LogEntry
from diabetes.tests.test_api import create_patient


CSV = b"timestamp,glucose,unit\n2026-08-20T08:15:00+01:00,126,mg/dL\n"


class DocumentConfirmationScopeTest(TestCase):
    def setUp(self):
        self.owner = create_patient("d11-http-a", "d11-http-a@example.invalid")
        self.other = create_patient("d11-http-b", "d11-http-b@example.invalid")
        self.client = Client()
        self.client.force_login(self.owner)
        cache.clear()
        self.addCleanup(cache.clear)

    def upload(self, data=CSV, query="confirm=false"):
        return self.client.post(
            "/api/v1/documents/ingest?" + query,
            {"file": SimpleUploadedFile("synthetic.csv", data, content_type="text/csv")},
        )

    def preview(self, data=CSV, query="confirm=false"):
        response = self.upload(data, query)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return response.json()

    def confirm(self, batch):
        response = self.client.post("/api/v1/documents/confirm/" + batch,
                                    data={}, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content[:300])
        return response.json()

    def assert_no_writes(self):
        self.assertFalse(LabReport.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_pending_keys_are_patient_scoped(self):
        self.assertNotEqual(_pending_key(self.owner.pk, "batch"), _pending_key(self.other.pk, "batch"))

    def test_preview_does_not_persist_before_confirmation(self):
        preview = self.preview()
        self.assertFalse(preview["errors"], preview["errors"])
        self.assertEqual(len(preview["glucose_readings"]), 1)
        self.assert_no_writes()
        self.assertIsNotNone(cache.get(_pending_key(self.owner.pk, preview["batch_id"])))

    def test_other_patient_cannot_confirm_staged_batch(self):
        batch = self.preview()["batch_id"]
        self.client.force_login(self.other)
        self.assertFalse(self.confirm(batch)["ok"])
        self.assert_no_writes()
        self.assertIsNotNone(cache.get(_pending_key(self.owner.pk, batch)))
        self.client.force_login(self.owner)
        self.assertTrue(self.confirm(batch)["ok"])
        self.assertEqual(LogEntry.objects.filter(patient=self.owner).count(), 1)
        self.assertFalse(LogEntry.objects.filter(patient=self.other).exists())

    def test_owner_confirmation_consumes_batch_once(self):
        batch = self.preview()["batch_id"]
        first = self.confirm(batch)
        self.assertTrue(first["ok"], first["errors"])
        self.assertIsNone(cache.get(_pending_key(self.owner.pk, batch)))
        self.assertFalse(self.confirm(batch)["ok"])
        self.assertEqual(LogEntry.objects.filter(patient=self.owner).count(), 1)
        self.assertEqual(LabReport.objects.filter(patient=self.owner).count(), 1)

    def test_immediate_confirmation_is_rejected_without_staging_or_writes(self):
        response = self.upload(query="confirm=true")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], "preview_confirmation_required")
        self.assert_no_writes()
        self.assertFalse(cache.keys("pulper:pending:" + str(self.owner.pk) + ":*"))

    def test_explicit_source_clock_through_http(self):
        preview = self.preview(
            b"timestamp,glucose,unit\n14-08-2026 08:15,126,mg/dL\n",
            "confirm=false&source_timezone=Africa%2FCasablanca&source_date_order=DMY",
        )
        self.assertFalse(preview["errors"], preview["errors"])
        timestamp = preview["glucose_readings"][0]["timestamp"]
        expected = datetime(2026, 8, 14, 7, 15, tzinfo=timezone.utc)
        self.assertEqual(datetime.fromisoformat(timestamp), expected)
        self.assert_no_writes()
        self.assertTrue(self.confirm(preview["batch_id"])["ok"])
        self.assertEqual(LogEntry.objects.get(patient=self.owner).logged_at, expected)

    def test_unresolved_clock_cannot_be_confirmed(self):
        preview = self.preview(b"timestamp,glucose,unit\n2026-08-20 08:15:00,126,mg/dL\n")
        self.assertIn("csv_review_required", preview["errors"])
        self.assertTrue(preview["needs_review"])
        self.assertFalse(self.confirm(preview["batch_id"])["ok"])
        self.assert_no_writes()

    def test_ambiguous_dst_cannot_be_confirmed(self):
        preview = self.preview(
            b"timestamp,glucose,unit\n2026-02-15 02:15:00,126,mg/dL\n",
            "confirm=false&source_timezone=Africa%2FCasablanca",
        )
        self.assertIn("csv_review_required", preview["errors"])
        self.assertFalse(self.confirm(preview["batch_id"])["ok"])
        self.assert_no_writes()

    def test_unauthenticated_upload_and_confirmation_are_rejected(self):
        batch = self.preview()["batch_id"]
        self.client.logout()
        self.assertEqual(self.upload().status_code, 401)
        self.assertEqual(self.client.post("/api/v1/documents/confirm/" + batch).status_code, 401)
        self.assert_no_writes()
