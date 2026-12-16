"""Actual synthetic PDF, Django HTTP, consent, cache and DB; model simulated."""
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone
from core.consent_notice import expected_notice_claim
from diabetes.evals.pulper_qualification import _pdf
from diabetes.models import LabReport, LogEntry
from diabetes.tests.test_api import create_patient

FIELDS=(
    ("hba1c_pct","HbA1c","Hémoglobine glyquée",7.24,"%"),
    ("fasting_glucose_mgdl","Fasting glucose","Glycémie à jeun",126.5,"mg/dL"),
    ("total_cholesterol_mgdl","Total cholesterol","Cholestérol total",185.5,"mg/dL"),
    ("hdl_mgdl","HDL cholesterol","Cholestérol HDL",48.25,"mg/dL"),
    ("ldl_mgdl","LDL cholesterol","Cholestérol LDL",104.75,"mg/dL"),
    ("triglycerides_mgdl","Triglycerides","Triglycérides",142.5,"mg/dL"),
    ("creatinine_umol","Creatinine","Créatinine",82.5,"umol/L"),
)
HEADER="Synthetic laboratory report for qualification, no patient data."
KEYS=[f[0] for f in FIELDS]+["report_date"]

@pytest.fixture
def patient_client(db):
    owner=create_patient("pdf-corpus","pdf-corpus@example.invalid")
    profile=owner.base_profile
    claim=expected_notice_claim("fr")
    profile.ai_consent_given_at=timezone.now()
    profile.ai_consent_notice_version=claim.version
    profile.ai_consent_notice_hash=claim.notice_hash
    profile.ai_consent_notice_locale=claim.locale
    profile.save()
    client=Client()
    client.force_login(owner)
    cache.clear()
    yield owner,client
    cache.clear()

def preview(client,lines,values,evidence,extra=None):
    data=_pdf("\n".join([HEADER,*lines]))
    payload={"document_type":"lab_report","confidence":0.99,"lab_values":values,"evidence":evidence}
    payload.update(extra or {})
    model=SimpleNamespace(complete=lambda *_a,**_k: SimpleNamespace(content=json.dumps(payload),provider="synthetic-fixture"))
    with patch("llm.factory.get_llm",return_value=model) as factory:
        resp=client.post("/api/v1/documents/ingest?confirm=false",
            {"file":SimpleUploadedFile("synthetic.pdf",data,content_type="application/pdf")})
        factory.assert_called_once()
    assert resp.status_code==200
    assert not LabReport.objects.exists() and not LogEntry.objects.exists()
    return data,resp.json()

def confirm(client,batch):
    resp=client.post("/api/v1/documents/confirm/"+batch,data={},content_type="application/json")
    assert resp.status_code==200
    return resp.json()

def proof_for(key,line,raw):
    return {"lab_values."+key:{"r":f"L{line:04d}","v":raw}}

@pytest.mark.parametrize("lang,selected",[(lang,tuple(range(7))) for lang in ("en","fr")]+[(lang,(i,)) for lang in ("en","fr") for i in range(7)],
    ids=["all-en","all-fr"]+[f"{lang}-{f[0]}" for lang in ("en","fr") for f in FIELDS])
def test_exact_bilingual_profile(patient_client,lang,selected):
    owner,client=patient_client
    lines=[]; values={}; evidence={}
    for i in selected:
        key,en,fr,value,unit=FIELDS[i]
        raw=(str(value) if lang=="en" else str(value).replace(".",","))+" "+unit
        lines.append((en if lang=="en" else fr)+": "+raw)
        values[key]=value
        evidence.update(proof_for(key,len(lines)+1,raw))
    if len(selected)==7:
        lines.append(("Report date" if lang=="en" else "Date du bilan")+": 2026-08-20")
        values["report_date"]="2026-08-20"
        evidence.update(proof_for("report_date",len(lines)+1,"2026-08-20"))
    data,p=preview(client,lines,values,evidence)
    assert not p["errors"],p["errors"]
    for key in KEYS:
        assert p["lab_values"][key]==values.get(key)
    assert confirm(client,p["batch_id"])["ok"]
    report=LabReport.objects.get(patient=owner)
    assert report.source_sha256==hashlib.sha256(data).hexdigest()
    assert not report.raw_text and not LogEntry.objects.exists()
    proof=report.extraction_provenance
    assert proof["extractor_version"]=="3"
    assert set(proof["fields"])==set(evidence)
    for key,expected in values.items():
        actual=getattr(report,key)
        assert (str(actual) if key=="report_date" else float(actual))==expected
        ev=proof["fields"]["lab_values."+key]
        src=evidence["lab_values."+key]
        assert ev["evidence_verified"] and ev["source_ref"]=="text:"+src["r"]
        assert ev["raw_value"]==src["v"]

NEGATIVE=[
    ("gmi-not-hba1c",["GMI: 7.2 %"],{"hba1c_pct":7.2},proof_for("hba1c_pct",2,"7.2 %"),{}),
    ("agp-not-series",["Time in range: 70 %","Average glucose: 154 mg/dL"],{}, {},{"document_type":"cgm_export","glucose_readings":[{"value_mgdl":154}]}),
    ("a1c-unit-not-converted",["HbA1c: 55 mmol/mol"],{"hba1c_pct":7.2},proof_for("hba1c_pct",2,"55 mmol/mol"),{}),
    ("glucose-unit-not-converted",["Fasting glucose: 7 mmol/L"],{"fasting_glucose_mgdl":126},proof_for("fasting_glucose_mgdl",2,"7 mmol/L"),{}),
    ("missing-unit",["HbA1c: 7.2"],{"hba1c_pct":7.2},proof_for("hba1c_pct",2,"7.2"),{}),
    ("reference-range-not-result",["HbA1c: 7.2 % (reference 4-6 %)"],{"hba1c_pct":7.2},proof_for("hba1c_pct",2,"7.2 %"),{}),
    ("omitted-analyte",["HbA1c: 7.2 %","HDL: 48 mg/dL"],{"hba1c_pct":7.2},proof_for("hba1c_pct",2,"7.2 %"),{}),
    ("duplicate-identical",["HbA1c: 7.2 %","HbA1c: 7.2 %"],{"hba1c_pct":7.2},proof_for("hba1c_pct",2,"7.2 %"),{}),
    ("invalid-date",["HbA1c: 7.2 %","Report date: 2026-02-30"],{"hba1c_pct":7.2,"report_date":"2026-02-30"},{**proof_for("hba1c_pct",2,"7.2 %"),**proof_for("report_date",3,"2026-02-30")},{}),
    ("invented-date",["HbA1c: 7.2 %"],{"hba1c_pct":7.2,"report_date":"2026-08-20"},proof_for("hba1c_pct",2,"7.2 %"),{}),
    ("out-of-existing-range",["HbA1c: 99 %"],{"hba1c_pct":99},proof_for("hba1c_pct",2,"99 %"),{}),
    ("notes-not-admitted",["HbA1c: 7.2 %"],{"hba1c_pct":7.2},proof_for("hba1c_pct",2,"7.2 %"),{"clinical_notes":"Unverified note"}),
    ("medication-not-admitted",["HbA1c: 7.2 %"],{"hba1c_pct":7.2},proof_for("hba1c_pct",2,"7.2 %"),{"medications":[{"name":"Synthetic medication"}]}),
    ("wrong-lipid-analyte",["HDL: 48 mg/dL"],{"ldl_mgdl":48},proof_for("ldl_mgdl",2,"48 mg/dL"),{}),
]

@pytest.mark.parametrize("case,lines,values,evidence,extra",NEGATIVE,ids=[x[0] for x in NEGATIVE])
def test_unqualified_profiles_fail_closed(patient_client,case,lines,values,evidence,extra):
    owner,client=patient_client
    _,p=preview(client,lines,values,evidence,extra)
    assert p["errors"] and p["needs_review"],case
    assert not confirm(client,p["batch_id"])["ok"],case
    assert not LabReport.objects.exists() and not LogEntry.objects.exists()
