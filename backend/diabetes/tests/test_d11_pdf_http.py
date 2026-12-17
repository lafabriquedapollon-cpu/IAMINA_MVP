"""Real Django HTTP/cache/DB, actual digital PDF, synthetic model only.
No mock of authentication, consent, extraction, evidence, staging or storage.
"""
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import patch
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.utils import timezone
from core.consent_notice import expected_notice_claim
from diabetes.api.v1.documents import _pending_key
from diabetes.evals.pulper_qualification import _pdf, _scan_pdf
from diabetes.models import LabReport, LogEntry
from diabetes.tests.test_api import create_patient

class PdfHttpTest(TestCase):
    def setUp(self):
        self.owner=create_patient("pdf-http-a","pdf-http-a@example.invalid")
        self.other=create_patient("pdf-http-b","pdf-http-b@example.invalid")
        self.client=Client()
        self.client.force_login(self.owner)
        cache.clear()
        self.addCleanup(cache.clear)
        self.grant()
        self.data=_pdf("Synthetic laboratory report for qualification, no patient data.\nHbA1c: 7.2 %\nFasting glucose: 126 mg/dL")
        self.payload={"document_type":"lab_report","confidence":0.99,
            "lab_values":{"hba1c_pct":7.2,"fasting_glucose_mgdl":126},
            "evidence":{"lab_values.hba1c_pct":{"r":"L0002","v":"7.2 %"},
                        "lab_values.fasting_glucose_mgdl":{"r":"L0003","v":"126 mg/dL"}}}
        self.factory=patch("llm.factory.get_llm",return_value=SimpleNamespace(
            complete=lambda *_a,**_k: SimpleNamespace(content=json.dumps(self.payload),provider="synthetic-fixture")))
        self.model=self.factory.start()
        self.addCleanup(self.factory.stop)

    def grant(self):
        p=self.owner.base_profile
        claim=expected_notice_claim("fr")
        p.ai_consent_given_at=timezone.now()
        p.ai_consent_notice_version=claim.version
        p.ai_consent_notice_hash=claim.notice_hash
        p.ai_consent_notice_locale=claim.locale
        p.save()

    def preview(self,data=None):
        r=self.client.post("/api/v1/documents/ingest?confirm=false",
            {"file":SimpleUploadedFile("synthetic.pdf",self.data if data is None else data,content_type="application/pdf")})
        self.assertEqual(r.status_code,200)
        return r.json()

    def confirm(self,batch):
        r=self.client.post("/api/v1/documents/confirm/"+batch,data={},content_type="application/json")
        self.assertEqual(r.status_code,200)
        return r.json()

    def no_writes(self):
        self.assertFalse(LabReport.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def reject(self,p):
        self.assertTrue(p["errors"])
        self.assertTrue(p["needs_review"])
        self.assertFalse(self.confirm(p["batch_id"])["ok"])
        self.no_writes()

    def test_owner_confirmation_replay_idempotence_and_exact_provenance(self):
        p=self.preview()
        self.assertFalse(p["errors"],p["errors"])
        self.assertEqual(p["source_format"],"pdf")
        self.assertEqual(p["lab_values"]["hba1c_pct"],7.2)
        self.assertEqual(p["lab_values"]["fasting_glucose_mgdl"],126)
        self.assertEqual(self.model.call_count,1)
        self.no_writes()
        self.client.force_login(self.other)
        self.assertFalse(self.confirm(p["batch_id"])["ok"])
        self.no_writes()
        self.client.force_login(self.owner)
        self.assertTrue(self.confirm(p["batch_id"])["ok"])
        self.assertFalse(self.confirm(p["batch_id"])["ok"])
        report=LabReport.objects.get()
        self.assertEqual(report.patient_id,self.owner.pk)
        self.assertEqual(float(report.hba1c_pct),7.2)
        self.assertEqual(float(report.fasting_glucose_mgdl),126)
        self.assertEqual(report.source_sha256,hashlib.sha256(self.data).hexdigest())
        self.assertFalse(report.raw_text)
        proof=report.extraction_provenance
        self.assertEqual(proof["extractor_version"],"3")
        for key,ref in (("hba1c_pct","text:L0002"),("fasting_glucose_mgdl","text:L0003")):
            e=proof["fields"]["lab_values."+key]
            self.assertTrue(e["evidence_verified"])
            self.assertEqual(e["source_ref"],ref)
        self.assertFalse(LogEntry.objects.exists())
        self.assertTrue(self.confirm(self.preview()["batch_id"])["ok"])
        self.assertEqual(LabReport.objects.count(),1)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/api/v1/documents/").json(),[])

    def test_wrong_analyte_value_and_missing_evidence_never_write(self):
        for value,evidence in ((8.1,{"r":"L0002","v":"7.2 %"}),
            (7.2,{"r":"L0003","v":"126 mg/dL"}),(7.2,None)):
            with self.subTest(value=value,evidence=evidence):
                self.payload["lab_values"]["hba1c_pct"]=value
                if evidence is None:
                    self.payload["evidence"].pop("lab_values.hba1c_pct",None)
                else:
                    self.payload["evidence"]["lab_values.hba1c_pct"]=evidence
                self.reject(self.preview())

    def test_legacy_and_tampered_staging_rejected(self):
        for legacy in (True,False):
            p=self.preview()
            self.assertFalse(p["errors"],p["errors"])
            key=_pending_key(self.owner.pk,p["batch_id"])
            staged=cache.get(key)
            self.assertIsNotNone(staged)
            if legacy:
                staged.extractor_version="2"
            else:
                staged.lab_values.hba1c_pct=8.1
            cache.set(key,staged,timeout=60)
            self.assertFalse(self.confirm(p["batch_id"])["ok"])
            self.no_writes()

    def test_absent_consent_and_scanned_pdf_never_call_model(self):
        p=self.owner.base_profile
        p.ai_consent_given_at=None
        p.save()
        self.reject(self.preview())
        self.model.assert_not_called()
        self.grant()
        self.reject(self.preview(_scan_pdf("Synthetic HbA1c 7.2 %")))
        self.model.assert_not_called()


    def test_staged_lab_with_aggregate_signature_is_refused_at_confirmation(self):
        p=self.preview()
        self.assertFalse(p["errors"],p["errors"])
        key=_pending_key(self.owner.pk,p["batch_id"])
        staged=cache.get(key)
        self.assertIsNotNone(staged)
        # Mimic a pre-guard staged lab interpretation with valid lab line references.
        staged.raw_text += "\nLibreView AGP Report\nGlucose Statistics and Targets"
        from diabetes.services.documents.extractors.pdf_evidence import pdf_commit_blocker
        self.assertEqual(pdf_commit_blocker(staged),"pdf_profile_unqualified")
        cache.set(key,staged,timeout=60)
        self.assertFalse(self.confirm(p["batch_id"])["ok"])
        self.no_writes()

    def test_vendor_mention_alone_does_not_block_explicit_lab_report(self):
        data=_pdf("Synthetic laboratory report referencing LibreView only.\nHbA1c: 7.2 %\nFasting glucose: 126 mg/dL")
        p=self.preview(data)
        self.assertFalse(p["errors"],p["errors"])
        self.assertTrue(self.confirm(p["batch_id"])["ok"])
        self.assertEqual(LabReport.objects.count(),1)
