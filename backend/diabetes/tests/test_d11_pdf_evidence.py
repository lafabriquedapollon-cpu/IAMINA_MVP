"""D11 PDF evidence challenge: actual digital PDF, mocked model, isolated DB.
No production credentials or network provider; consent seam mocked only to test
the downstream parser against deliberately adversarial synthetic responses.
"""
import json
from types import SimpleNamespace
from unittest.mock import patch
from django.contrib.auth.models import User
from django.test import TestCase
from diabetes.evals.pulper_qualification import _pdf
from diabetes.models import LabReport, LogEntry
from diabetes.services.documents.pulper import ingest
from diabetes.services.documents.store import persist

class PdfEvidenceAdmissionTest(TestCase):
    def setUp(self):
        self.patient=User.objects.create_user(username="d11-pdf-synthetic")
        self.pdf=_pdf("Synthetic laboratory report for qualification, no patient data.\nHbA1c: 7.2 %\nOther value: 8.1 %")

    def evaluate(self, value, evidence):
        payload={"document_type":"lab_report","confidence":0.99,
                 "lab_values":{"hba1c_pct":value}}
        if evidence is not None:
            payload["evidence"]={"lab_values.hba1c_pct":evidence}
        llm=SimpleNamespace(complete=lambda *_a,**_k: SimpleNamespace(
            content=json.dumps(payload),provider="synthetic-fixture"))
        with patch("diabetes.services.documents.pulper.assert_ai_egress_allowed"), \
             patch("llm.factory.get_llm",return_value=llm) as factory:
            output=ingest(self.pdf,"synthetic.pdf","application/pdf")
            factory.assert_called_once()
        self.assertEqual(output.source_format,"pdf")
        return output,persist(output,self.patient,"pdf-fixture")

    def test_exact_source_positive_control(self):
        output,result=self.evaluate(7.2,{"r":"L0002","v":"7.2 %"})
        self.assertFalse(output.errors)
        self.assertTrue(result.ok)
        report=LabReport.objects.get(patient=self.patient)
        self.assertEqual(float(report.hba1c_pct),7.2)
        self.assertFalse(report.raw_text)

    def reject(self,value,evidence):
        output,result=self.evaluate(value,evidence)
        self.assertFalse(result.ok,"Unsupported medical value was admitted")
        self.assertFalse(LabReport.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_cited_text_does_not_match_structured_value(self):
        self.reject(8.1,{"r":"L0002","v":"7.2 %"})

    def test_same_number_on_wrong_analyte_line(self):
        self.reject(8.1,{"r":"L0003","v":"8.1 %"})

    def test_missing_evidence(self):
        self.reject(8.1,None)

    def test_wrong_unit_refused(self):
        self.pdf=_pdf("Synthetic laboratory report for qualification, no patient data.\nHbA1c: 7.2 mmol/mol")
        self.reject(7.2,{"r":"L0002","v":"7.2"})

    def test_conflicting_repeated_analyte_refused(self):
        self.pdf=_pdf("Synthetic laboratory report for qualification, no patient data.\nHbA1c: 7.2 %\nHbA1c: 8.1 %")
        self.reject(7.2,{"r":"L0002","v":"7.2 %"})

    def test_partial_numeric_evidence_refused(self):
        self.reject(7.2,{"r":"L0002","v":"2"})

    def test_legacy_batch_and_tampered_staged_value_refused(self):
        output,result=self.evaluate(7.2,{"r":"L0002","v":"7.2 %"})
        self.assertTrue(result.ok)
        LabReport.objects.all().delete()
        output.extractor_version="2"
        self.assertFalse(persist(output,self.patient,"legacy").ok)
        output.extractor_version="3"
        output.lab_values.hba1c_pct=8.1
        self.assertFalse(persist(output,self.patient,"tampered").ok)
        self.assertFalse(LabReport.objects.exists())
