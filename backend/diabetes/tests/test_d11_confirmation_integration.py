"""D11 confirmation contracts on real Django/PostgreSQL and Redis in CI."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import close_old_connections, connection, connections, IntegrityError
from django.test import TestCase, TransactionTestCase, override_settings

from diabetes.api.v1.documents import confirm_import, _pending_key
from diabetes.models import DocumentReadingLink, LabReport, LogEntry
from diabetes.services.documents.pulper import ingest
from diabetes.services.documents.store import persist

from django.conf import settings
_TEST_CACHE = settings.CACHES
_CSV = (b"timestamp,glucose,unit\n"
        b"2026-08-20T08:15:00+01:00,126,mg/dL\n"
        b"2026-08-20T08:20:00+01:00,127,mg/dL\n")

@override_settings(CACHES=_TEST_CACHE)
class D11ConfirmationDBTest(TestCase):
    def setUp(self):
        self.patient = User.objects.create_user(username="d11-synthetic-a")
        self.other = User.objects.create_user(username="d11-synthetic-b")
        cache.clear()
        self.addCleanup(cache.clear)

    def stage(self, batch="test-batch", data=_CSV):
        output = ingest(data, "synthetic.csv", "text/csv")
        cache.set(_pending_key(self.patient.pk, batch), output, timeout=60)
        return output

    def test_real_pulper_store_replay_and_owner(self):
        output = self.stage()
        self.assertFalse(output.errors, output.errors)
        self.assertEqual(len(output.glucose_readings), 2)
        self.assertFalse(confirm_import(SimpleNamespace(auth=self.other), "test-batch").ok)
        self.assertFalse(LabReport.objects.filter(patient=self.other).exists())
        first = confirm_import(SimpleNamespace(auth=self.patient), "test-batch")
        self.assertTrue(first.ok, first.errors)
        self.assertFalse(confirm_import(SimpleNamespace(auth=self.patient), "test-batch").ok)
        self.assertEqual(LogEntry.objects.filter(patient=self.patient).count(), 2)
        self.assertEqual(LabReport.objects.filter(patient=self.patient).count(), 1)

    def test_rejected_clock_never_writes(self):
        self.stage(data=b"timestamp,glucose,unit\n2026-08-20 08:15:00,126,mg/dL\n")
        self.assertFalse(confirm_import(SimpleNamespace(auth=self.patient), "test-batch").ok)
        self.assertFalse(LogEntry.objects.filter(patient=self.patient).exists())
        self.assertFalse(LabReport.objects.filter(patient=self.patient).exists())

    def test_second_insert_failure_rolls_back_report_and_first_reading(self):
        output = self.stage()
        self.assertFalse(output.errors, output.errors)
        original = LogEntry.objects.create
        calls = 0
        def create(**kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise IntegrityError("synthetic failure unrelated to identity")
            return original(**kwargs)
        with patch.object(LogEntry.objects, "create", side_effect=create):
            result = confirm_import(SimpleNamespace(auth=self.patient), "test-batch")
        self.assertEqual(calls, 2)
        self.assertFalse(DocumentReadingLink.objects.exists())
        self.assertFalse(result.ok)
        self.assertIsNone(result.lab_report_id)
        self.assertEqual(result.glucose_readings_saved, 0)
        self.assertFalse(LogEntry.objects.filter(patient=self.patient).exists())
        self.assertFalse(LabReport.objects.filter(patient=self.patient).exists())

    def test_same_file_twice_reuses_existing_report_and_readings(self):
        first = persist(self.stage("one"), self.patient, "one")
        second = persist(self.stage("two"), self.patient, "two")
        self.assertTrue(first.ok, first.errors)
        self.assertTrue(second.ok, second.errors)
        self.assertEqual(first.lab_report_id, second.lab_report_id)
        self.assertEqual(second.glucose_readings_saved, 0)
        self.assertEqual(second.glucose_duplicates, 2)

@override_settings(CACHES=_TEST_CACHE)
class D11ConfirmationPostgresRaceTest(TransactionTestCase):
    @skipUnless(connection.vendor == "postgresql", "requires PostgreSQL row locks")
    def test_same_patient_concurrent_confirm(self):
        patient = User.objects.create_user(username="d11-synthetic-race")
        output = ingest(_CSV, "synthetic.csv", "text/csv")
        self.assertFalse(output.errors, output.errors)
        batch = "d11-race"
        cache.set(_pending_key(patient.pk, batch), output, timeout=60)
        self.addCleanup(cache.clear)
        barrier = Barrier(2)
        def run():
            close_old_connections()
            try:
                actor = User.objects.get(pk=patient.pk)
                barrier.wait(timeout=10)
                return confirm_import(SimpleNamespace(auth=actor), batch).ok
            finally:
                # CONN_MAX_AGE keeps healthy connections alive; close this worker explicitly.
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.submit(run), pool.submit(run)
            self.assertEqual(sum([a.result(timeout=20), b.result(timeout=20)]), 1)
        self.assertEqual(LogEntry.objects.filter(patient=patient).count(), 2)
        self.assertEqual(LabReport.objects.filter(patient=patient).count(), 1)


    @skipUnless(connection.vendor == "postgresql", "requires PostgreSQL row locks")
    def test_distinct_concurrent_overlapping_documents_link_once(self):
        patient = User.objects.create_user(username="d11-link-race")
        a = ingest(_CSV, "a.csv", "text/csv")
        b = ingest(b"timestamp,glucose,unit\n2026-08-20T08:20:00+01:00,127,mg/dL\n2026-08-20T08:25:00+01:00,128,mg/dL\n", "b.csv", "text/csv")
        self.assertFalse(a.errors, a.errors)
        self.assertFalse(b.errors, b.errors)
        barrier = Barrier(2)

        def run(output, batch):
            close_old_connections()
            try:
                actor = User.objects.get(pk=patient.pk)
                barrier.wait(timeout=10)
                return persist(output, actor, batch)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run, a, "a"), pool.submit(run, b, "b")]
            results = [future.result(timeout=20) for future in futures]
        self.assertTrue(all(result.ok for result in results), [r.errors for r in results])
        self.assertEqual(LogEntry.objects.filter(patient=patient).count(), 3)
        self.assertEqual(LabReport.objects.filter(patient=patient).count(), 2)
        self.assertEqual(DocumentReadingLink.objects.filter(report__patient=patient).count(), 4)
        shared = LogEntry.objects.get(patient=patient, blood_sugar=127)
        self.assertEqual(shared.document_links.count(), 2)
        self.assertEqual(shared.document_links.filter(created_by_report=True).count(), 1)
