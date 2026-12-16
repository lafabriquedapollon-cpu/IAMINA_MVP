"""Staging only: native PDF -> Pulper -> neutral record, no admission yet."""
import hashlib
from dataclasses import replace
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from diabetes.api.v1.documents import _pending_key
from diabetes.evals.pulper_qualification import _pdf
from diabetes.models import LabReport, LogEntry
from diabetes.services.documents.neutral_adapter import from_neutral, to_neutral
from diabetes.services.documents.pulper import ingest
from diabetes.services.documents.store import persist
from diabetes.tests.test_api import create_patient
from diabetes.tests.test_d11_reported_statistics import EN, FR

BLOCKED="reported_statistics_pending_qualification"


@pytest.fixture
def owner_client(db):
    owner=create_patient("aggregate-stage-a","aggregate-stage-a@example.invalid")
    other=create_patient("aggregate-stage-b","aggregate-stage-b@example.invalid")
    client=Client()
    client.force_login(owner)
    cache.clear()
    yield owner,other,client
    cache.clear()


def parse(lines):
    data=_pdf("\n".join(lines))
    with patch("llm.factory.get_llm",side_effect=AssertionError("No model allowed")) as factory:
        output=ingest(data,"synthetic.pdf","application/pdf")
        factory.assert_not_called()
    assert output.source_sha256==hashlib.sha256(data).hexdigest()
    assert output.document_type=="reported_glucose_statistics"
    assert not output.glucose_readings and not output.medications and not output.clinical_notes
    assert output.lab_values.hba1c_pct is None and output.lab_values.fasting_glucose_mgdl is None
    assert not output.is_usable
    return output


@pytest.mark.parametrize("lines",[EN,FR],ids=["en","fr"])
def test_native_profile_neutral_roundtrip_and_independent_store_blocker(owner_client,lines):
    owner,_,_=owner_client
    out=parse(lines)
    assert out.errors==[BLOCKED]
    assert out.reported_statistics is not None
    neutral=to_neutral(out)
    assert not neutral.fields
    assert neutral.records==(out.reported_statistics,)
    restored=from_neutral(replace(neutral,errors=()))
    assert restored.reported_statistics==out.reported_statistics
    assert restored.source_sha256==out.source_sha256
    assert BLOCKED in restored.errors
    assert to_neutral(restored).records==neutral.records
    for candidate in (out,restored):
        candidate.errors.clear()
        assert persist(candidate,owner,"aggregate-stage").errors==[BLOCKED]
    # Source format and classification alone must not bypass the record guard.
    out.source_format="docx"
    out.document_type="medical_report"
    assert persist(out,owner,"aggregate-stage").errors==[BLOCKED]
    assert not LabReport.objects.exists() and not LogEntry.objects.exists()


@pytest.mark.parametrize("lines",[
    [EN[0],*EN[4:]],
    [*EN[:4],"GMI: 7.24 %","HbA1c: 7.24 %"],
    [*EN,"GMI: 8.1 %"],
],ids=["missing-period","mixed-lab","duplicate"])
def test_recognized_invalid_profile_never_falls_back_to_model(lines):
    out=parse(lines)
    assert out.errors==["reported_statistics_profile_invalid"]
    assert out.reported_statistics is None


def confirm(client,batch):
    response=client.post("/api/v1/documents/confirm/"+batch,data={},content_type="application/json")
    assert response.status_code==200
    return response.json()


@pytest.mark.parametrize("lines,valid",[(EN,True),(FR,True),([EN[0],*EN[4:]],False)],ids=["en","fr","invalid"])
def test_http_staging_and_confirmation_remain_blocked(owner_client,lines,valid):
    owner,other,client=owner_client
    data=_pdf("\n".join(lines))
    with patch("llm.factory.get_llm",side_effect=AssertionError("No model allowed")) as factory:
        resp=client.post("/api/v1/documents/ingest?confirm=false",
            {"file":SimpleUploadedFile("synthetic.pdf",data,content_type="application/pdf")})
        factory.assert_not_called()
    assert resp.status_code==200
    p=resp.json()
    assert p["errors"] and p["needs_review"]
    assert p["document_type"]=="reported_glucose_statistics"
    assert not p["glucose_readings"] and not p["medications"] and not p["clinical_notes"]
    assert all(value is None for value in p["lab_values"].values())
    key=_pending_key(owner.pk,p["batch_id"])
    staged=cache.get(key)
    assert staged is not None
    assert (staged.reported_statistics is not None)==valid
    client.force_login(other)
    assert not confirm(client,p["batch_id"])["ok"]
    client.force_login(owner)
    # Deliberate alteration of cached error flags must not admit this profile.
    staged.errors.clear()
    cache.set(key,staged,timeout=60)
    assert not confirm(client,p["batch_id"])["ok"]
    assert not confirm(client,p["batch_id"])["ok"]
    assert not LabReport.objects.exists() and not LogEntry.objects.exists()


def test_short_pdf_remains_rejected_before_profile_routing(owner_client):
    owner,_,client=owner_client
    data=_pdf(EN[0])
    with patch("llm.factory.get_llm",side_effect=AssertionError("No model allowed")) as factory:
        out=ingest(data,"short.pdf","application/pdf")
        assert out.document_type=="unknown"
        assert any("pdf_scanned_ocr_unqualified" in error for error in out.errors)
        assert out.reported_statistics is None and not out.is_usable
        assert not persist(out,owner,"short-pdf").ok
        response=client.post("/api/v1/documents/ingest?confirm=false",
            {"file":SimpleUploadedFile("short.pdf",data,content_type="application/pdf")})
        factory.assert_not_called()
    assert response.status_code==200
    p=response.json()
    assert p["document_type"]=="unknown"
    assert any("pdf_scanned_ocr_unqualified" in error for error in p["errors"])
    assert p["needs_review"]
    assert not confirm(client,p["batch_id"])["ok"]
    assert not LabReport.objects.exists() and not LogEntry.objects.exists()
