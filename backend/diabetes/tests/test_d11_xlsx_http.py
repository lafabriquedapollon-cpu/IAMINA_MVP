"""Synthetic XLSX HTTP admission on the existing document contract."""
import hashlib
import io
from datetime import datetime, timezone
from unittest.mock import patch
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from openpyxl import Workbook
from diabetes.api.v1.documents import _pending_key
from diabetes.models import LabReport, LogEntry
from diabetes.tests.test_api import create_patient

MIME="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
VALID=[["timestamp","mg/dL"],["2026-08-20T08:15:00+01:00",126]]

def workbook(rows, extra=False):
    f=io.BytesIO()
    w=Workbook()
    for row in rows:
        w.active.append(row)
    if extra:
        w.create_sheet("extra").append(["fixture"])
    w.save(f)
    return f.getvalue()

class XlsxHttpTest(TestCase):
    def setUp(self):
        self.owner=create_patient("xlsx-http-a","xlsx-http-a@example.invalid")
        self.other=create_patient("xlsx-http-b","xlsx-http-b@example.invalid")
        self.client=Client()
        self.client.force_login(self.owner)
        cache.clear()
        self.addCleanup(cache.clear)
        llm=patch("llm.factory.get_llm",side_effect=AssertionError("external model forbidden"))
        self.llm=llm.start()
        self.addCleanup(llm.stop)
        self.addCleanup(lambda: self.assertEqual(self.llm.call_count,0))

    def preview(self,data):
        r=self.client.post("/api/v1/documents/ingest?confirm=false",
            {"file":SimpleUploadedFile("synthetic.xlsx",data,content_type=MIME)})
        self.assertEqual(r.status_code,200)
        return r.json()

    def confirm(self,batch):
        r=self.client.post("/api/v1/documents/confirm/"+batch,data={},content_type="application/json")
        self.assertEqual(r.status_code,200)
        return r.json()

    def no_writes(self):
        self.assertFalse(LogEntry.objects.exists())
        self.assertFalse(LabReport.objects.exists())

    def test_exact_owner_replay_provenance(self):
        data=workbook(VALID)
        p=self.preview(data)
        self.assertFalse(p["errors"])
        self.assertEqual(p["source_format"],"excel")
        self.assertEqual(len(p["glucose_readings"]),1)
        self.assertEqual(p["glucose_readings"][0]["value_mgdl"],126)
        self.no_writes()
        self.client.force_login(self.other)
        self.assertFalse(self.confirm(p["batch_id"])["ok"])
        self.no_writes()
        self.client.force_login(self.owner)
        self.assertTrue(self.confirm(p["batch_id"])["ok"])
        self.assertFalse(self.confirm(p["batch_id"])["ok"])
        row=LogEntry.objects.get()
        report=LabReport.objects.get()
        self.assertEqual(row.patient_id,self.owner.pk)
        self.assertEqual(report.patient_id,self.owner.pk)
        self.assertEqual(float(row.blood_sugar),126)
        self.assertEqual(row.logged_at,datetime(2026,8,20,7,15,tzinfo=timezone.utc))
        self.assertEqual(report.source_sha256,hashlib.sha256(data).hexdigest())
        proof=report.extraction_provenance
        self.assertEqual(proof["extractor_version"],"4")
        for k in ("value_mgdl","timestamp"):
            evidence=proof["records"][0]["fields"][k]
            self.assertTrue(evidence["evidence_verified"])
            self.assertTrue(evidence["source_ref"].startswith("sheet:1;row:2;column:"))
        self.assertFalse(report.raw_text)
        second=self.preview(data)
        self.assertTrue(self.confirm(second["batch_id"])["ok"])
        self.assertEqual(LogEntry.objects.count(),1)
        self.assertEqual(LabReport.objects.count(),1)

    def test_invalid_workbooks_never_write(self):
        cases=[
            ([["timestamp","glucose"],VALID[1]],False),
            ([["timestamp","mg/dL","unit"],[*VALID[1],"mmol/L"]],False),
            ([VALID[0],["2026-08-20 08:15:00",126]],False),
            ([VALID[0],["2026-02-15 02:15:00",126]],False),
            ([*VALID,["2026-08-20T08:20:00+01:00","=120+6"]],False),
            ([*VALID,["2026-08-20T08:20:00+01:00","not-numeric"]],False),
            (VALID,True),
        ]
        for i,(rows,extra) in enumerate(cases):
            with self.subTest(case=i):
                p=self.preview(workbook(rows,extra))
                self.assertTrue(p["errors"])
                self.assertTrue(p["needs_review"])
                self.assertFalse(self.confirm(p["batch_id"])["ok"])
                self.no_writes()

    def test_legacy_staged_xlsx_refused(self):
        p=self.preview(workbook(VALID))
        self.assertFalse(p["errors"])
        key=_pending_key(self.owner.pk,p["batch_id"])
        staged=cache.get(key)
        self.assertIsNotNone(staged)
        staged.extractor_version="2"
        cache.set(key,staged,timeout=60)
        self.assertFalse(self.confirm(p["batch_id"])["ok"])
        self.no_writes()
