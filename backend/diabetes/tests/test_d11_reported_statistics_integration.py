"""Native PDF -> Pulper -> reviewed document -> existing PostgreSQL storage."""
import hashlib
import json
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
from diabetes.services.documents.extractors.reported_statistics import statistics_snapshot
from diabetes.services.documents.portability import build_document_portability_export
from diabetes.services.documents.pulper import ingest
from diabetes.services.documents.store import persist
from diabetes.tests.test_api import create_patient
from diabetes.tests.test_d11_reported_statistics import EN, FR

TYPE="reported_glucose_statistics"
BLOCKED="reported_statistics_review_required"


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
    assert output.document_type==TYPE
    assert not output.glucose_readings and not output.medications and not output.clinical_notes
    assert output.lab_values.hba1c_pct is None and output.lab_values.fasting_glucose_mgdl is None
    return output


def confirm(client,batch,review=None):
    suffix="" if review is None else "?reported_statistics_review_sha256="+review
    response=client.post("/api/v1/documents/confirm/"+batch+suffix,data={},content_type="application/json")
    assert response.status_code==200
    return response.json()


def preview(client,data,query="confirm=false"):
    with patch("llm.factory.get_llm",side_effect=AssertionError("No model allowed")) as factory:
        resp=client.post("/api/v1/documents/ingest?"+query,
            {"file":SimpleUploadedFile("synthetic.pdf",data,content_type="application/pdf")})
        factory.assert_not_called()
    return resp


def no_writes():
    assert not LabReport.objects.exists() and not LogEntry.objects.exists()


@pytest.mark.parametrize("lines",[EN,FR],ids=["en","fr"])
def test_native_roundtrip_exact_record_and_review_gate(owner_client,lines):
    owner,_,_=owner_client
    out=parse(lines)
    assert not out.errors and out.is_usable and out.needs_review
    assert out.reported_statistics is not None
    neutral=to_neutral(out)
    assert not neutral.fields
    assert neutral.records==(out.reported_statistics,)
    restored=from_neutral(neutral)
    assert restored.reported_statistics==out.reported_statistics
    assert restored.source_sha256==out.source_sha256
    assert not restored.errors
    assert to_neutral(restored).records==neutral.records
    for candidate in (out,restored):
        assert persist(candidate,owner,"aggregate-stage").errors==[BLOCKED]
    digest=statistics_snapshot(out.reported_statistics)["review_sha256"]
    out.source_format="docx"
    out.document_type="medical_report"
    assert not persist(out,owner,"aggregate-stage",reported_statistics_review_sha256=digest).ok
    no_writes()


@pytest.mark.parametrize("lines",[
    [EN[0],*EN[4:]],
    [*EN[:4],"GMI: 7.24 %","HbA1c: 7.24 %"],
    [*EN,"GMI: 8.1 %"],
],ids=["missing-period","mixed-lab","duplicate"])
def test_recognized_invalid_profile_never_falls_back_to_model(lines):
    out=parse(lines)
    assert out.errors==["reported_statistics_profile_invalid"]
    assert out.reported_statistics is None and not out.is_usable


@pytest.mark.parametrize("lines,raw,unit",[(EN,"154.50","mg/dL"),(FR,"8,50","mmol/L")],ids=["en","fr"])
def test_http_review_exact_storage_isolation_and_replay(owner_client,lines,raw,unit):
    owner,other,client=owner_client
    data=_pdf("\n".join(lines))
    response=preview(client,data)
    assert response.status_code==200
    p=response.json()
    assert not p["errors"] and p["needs_review"] and p["document_type"]==TYPE
    assert not p["glucose_readings"] and not p["medications"] and not p["clinical_notes"]
    assert all(value is None for value in p["lab_values"].values())
    stats=p["reported_statistics"]
    assert stats["status"]=="reported_by_document"
    assert stats["source_sha256"]==hashlib.sha256(data).hexdigest()
    assert stats["schema_version"]=="reported-statistics-v2"
    assert stats["fields"]["mean_glucose"]=={"value":raw.replace(",","."),
        "raw_value":raw,"unit":unit,"source_ref":"text:L0005","evidence_verified":True}
    assert stats["fields"]["gmi"]["value"]=="7.24"
    assert stats["fields"]["period_start"]["value"]=="2026-08-01"
    assert stats["fields"]["period_end"]["value"]=="2026-08-14"
    # Independent fixture oracle: exact field identities, values, units and
    # source literals (including locale-specific decimal separators).
    french=unit=="mmol/L"
    low,high=("3.9","10") if french else ("70","180")
    expected={
        "period_start":("2026-08-01",None,2),
        "period_end":("2026-08-14",None,3),
        "method":("AGP",None,4),
        "mean_glucose":(raw.replace(",","."),unit,5),
        "coverage":("92.50","%",6),
        "gmi":("7.24","%",7),
        "cv":("34.5","%",8),
        "tir":("72.50","%",9),
        "tir_lower":(low,unit,9),
        "tir_upper":(high,unit,9),
        "tbr":("2.25","%",10),
        "tbr_threshold":(low,unit,10),
        "tbr_comparator":("<",None,10),
        "tar":("25.25","%",11),
        "tar_threshold":(high,unit,11),
        "tar_comparator":(">",None,11),
    }
    assert stats["fields"]=={
        code: {"value":value, "raw_value":value.replace(".",",") if french else value,
               "unit":expected_unit,"source_ref":f"text:L{line:04d}",
               "evidence_verified":True}
        for code,(value,expected_unit,line) in expected.items()
    }
    review=stats["review_sha256"]
    payload={key:value for key,value in stats.items() if key!="review_sha256"}
    assert review==hashlib.sha256(json.dumps(
        payload,sort_keys=True,ensure_ascii=False,separators=(",",":")
    ).encode("utf-8")).hexdigest()
    no_writes()
    client.force_login(other)
    assert not confirm(client,p["batch_id"],review)["ok"]
    no_writes()
    client.force_login(owner)
    result=confirm(client,p["batch_id"],review)
    assert result["ok"] and result["glucose_readings_saved"]==0
    assert not confirm(client,p["batch_id"],review)["ok"]
    report=LabReport.objects.get(patient=owner)
    assert report.document_type==TYPE and report.source_sha256==stats["source_sha256"]
    assert report.hba1c_pct is None and report.fasting_glucose_mgdl is None
    assert report.report_date is None and not report.raw_text and not LogEntry.objects.exists()
    assert report.extraction_provenance["reported_statistics"]==stats
    assert client.get("/api/v1/documents/").json()[0]["reported_statistics"]==stats
    assert build_document_portability_export(owner)["reports"][0]["reported_statistics"]==stats
    client.force_login(other)
    assert client.get("/api/v1/documents/").json()==[]
    assert build_document_portability_export(other)["reports"]==[]
    client.force_login(owner)
    again=preview(client,data).json()
    assert confirm(client,again["batch_id"],again["reported_statistics"]["review_sha256"])["ok"]
    assert LabReport.objects.count()==1


@pytest.mark.parametrize("mutation",["missing-review","wrong-review","legacy","changed-value","changed-source","mixed-facts"],ids=str)
def test_http_rejects_unreviewed_legacy_or_altered_aggregate(owner_client,mutation):
    owner,_,client=owner_client
    p=preview(client,_pdf("\n".join(EN))).json()
    review=p["reported_statistics"]["review_sha256"]
    key=_pending_key(owner.pk,p["batch_id"])
    staged=cache.get(key)
    assert staged is not None
    if mutation=="missing-review": review=None
    if mutation=="wrong-review": review="0"*64
    if mutation=="legacy": staged.extractor_version="1"
    if mutation=="changed-value":
        record=staged.reported_statistics
        staged.reported_statistics=replace(record,fields=tuple(
            replace(f,value="8.1") if f.code=="gmi" else f for f in record.fields))
    if mutation=="changed-source": staged.raw_text=staged.raw_text.replace("7.24","8.1")
    if mutation=="mixed-facts": staged.lab_values.hba1c_pct=7.24
    cache.set(key,staged,timeout=60)
    assert not confirm(client,p["batch_id"],review)["ok"]
    assert not confirm(client,p["batch_id"],review)["ok"]
    no_writes()


def test_invalid_http_and_direct_confirmation_fail_closed(owner_client):
    owner,other,client=owner_client
    data=_pdf("\n".join([EN[0],*EN[4:]]))
    p=preview(client,data).json()
    assert p["errors"] and p["needs_review"] and p["document_type"]==TYPE
    assert p["reported_statistics"] is None
    key=_pending_key(owner.pk,p["batch_id"])
    staged=cache.get(key)
    assert staged is not None and staged.reported_statistics is None
    client.force_login(other)
    assert not confirm(client,p["batch_id"],"0"*64)["ok"]
    client.force_login(owner)
    staged.errors.clear()
    cache.set(key,staged,timeout=60)
    assert not confirm(client,p["batch_id"],"0"*64)["ok"]
    assert preview(client,data,"confirm=true").status_code==422
    no_writes()


def test_short_pdf_remains_rejected_before_profile_routing(owner_client):
    owner,_,client=owner_client
    data=_pdf(EN[0])
    with patch("llm.factory.get_llm",side_effect=AssertionError("No model allowed")) as factory:
        out=ingest(data,"short.pdf","application/pdf")
        assert out.document_type=="unknown"
        assert any("pdf_scanned_ocr_unqualified" in error for error in out.errors)
        assert out.reported_statistics is None and not out.is_usable
        assert not persist(out,owner,"short-pdf").ok
        factory.assert_not_called()
    p=preview(client,data).json()
    assert p["document_type"]=="unknown" and p["reported_statistics"] is None
    assert any("pdf_scanned_ocr_unqualified" in error for error in p["errors"])
    assert p["needs_review"]
    assert not confirm(client,p["batch_id"])["ok"]
    no_writes()


@pytest.mark.parametrize("lines",[
    ["LibreView AGP Report", "Glucose Statistics and Targets", "HbA1c: 7.2 %"],
    ["Dexcom Clarity", "AGP", "Glucose Metrics", "HbA1c: 7.2 %"],
    ["LinX", "AGP Report", "Synthetic unsupported report", "HbA1c: 7.2 %"],
    ["Pancares", "Ambulatory Glucose Profile", "Synthetic report", "HbA1c: 7.2 %"],
    ["Rapport AGP", "Statistiques glycémiques", "Document fictif", "HbA1c: 7.2 %"],
],ids=["libreview","dexcom","linx","pancares","generic-fr"])
def test_unqualified_aggregate_signatures_refuse_without_model_or_storage(owner_client,lines):
    # Constructed test documents, NOT native vendor exports or compatibility proof.
    lines=[*lines,"Synthetic fixture for qualification, no patient data."]
    owner,_,client=owner_client
    out=parse(lines)
    assert out.errors==["reported_statistics_profile_invalid"]
    assert out.reported_statistics is None and not out.is_usable
    assert not persist(out,owner,"unsupported-profile").ok
    data=_pdf("\n".join(lines))
    response=preview(client,data)
    assert response.status_code==200
    p=response.json()
    assert p["document_type"]==TYPE and p["errors"] and p["needs_review"]
    assert p["reported_statistics"] is None and not p["glucose_readings"]
    assert all(value is None for value in p["lab_values"].values())
    assert not confirm(client,p["batch_id"],"0"*64)["ok"]
    assert preview(client,data,"confirm=true").status_code==422
    no_writes()


@pytest.mark.parametrize("mutation", [
    "value", "unit", "source-ref", "review", "status", "source-hash",
    "proof-version", "proof-shape", "missing-period", "unknown-field",
    "extra-property", "false-evidence", "invalid-unit-shape",
], ids=str)
def test_stored_aggregate_integrity_at_list_and_export(owner_client, mutation):
    owner, other, client = owner_client
    p = preview(client, _pdf("\n".join(EN))).json()
    stats = p["reported_statistics"]
    assert confirm(client, p["batch_id"], stats["review_sha256"])["ok"]
    report = LabReport.objects.get(patient=owner)
    assert client.get("/api/v1/documents/").json()[0]["reported_statistics"] == stats
    assert build_document_portability_export(owner)["reports"][0]["reported_statistics"] == stats
    proof = report.extraction_provenance
    data = proof["reported_statistics"]
    fields = data["fields"]
    if mutation == "value": fields["gmi"]["value"] = "8.1"
    if mutation == "unit": fields["mean_glucose"]["unit"] = "mmol/L"
    if mutation == "source-ref": fields["gmi"]["source_ref"] = "text:L0008"
    if mutation == "review": data["review_sha256"] = "0"*64
    if mutation == "status": data["status"] = "clinical_authority"
    if mutation == "source-hash": data["source_sha256"] = "0"*64
    if mutation == "proof-version": proof["extractor_version"] = "1"
    if mutation == "proof-shape": proof = ["invalid"]
    if mutation == "missing-period": fields.pop("period_start")
    if mutation == "unknown-field": fields["hba1c_pct"] = dict(fields["gmi"])
    if mutation == "extra-property": data["raw_text"] = "synthetic extra data"
    if mutation == "false-evidence": fields["gmi"]["evidence_verified"] = False
    if mutation == "invalid-unit-shape": fields["gmi"]["unit"] = []
    # These schema violations must also fail with a recomputed checksum.
    if mutation in {"status", "source-hash", "missing-period", "unknown-field",
                    "extra-property", "false-evidence", "invalid-unit-shape"}:
        payload = {k:v for k,v in data.items() if k != "review_sha256"}
        data["review_sha256"] = hashlib.sha256(json.dumps(
            payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    LabReport.objects.filter(pk=report.pk).update(extraction_provenance=proof)
    listed = client.get("/api/v1/documents/")
    assert listed.status_code == 200
    assert listed.json()[0]["reported_statistics"] is None
    assert "reported_statistics" not in build_document_portability_export(owner)["reports"][0]
    assert LabReport.objects.get(pk=report.pk).extraction_provenance == proof
    client.force_login(other)
    assert client.get("/api/v1/documents/").json() == []
    assert build_document_portability_export(other)["reports"] == []
    assert LabReport.objects.count() == 1 and not LogEntry.objects.exists()


def test_stored_partial_aggregate_remains_exact(owner_client):
    owner, _, client = owner_client
    p = preview(client, _pdf("\n".join([*EN[:3], EN[6]]))).json()
    stats = p["reported_statistics"]
    assert set(stats["fields"]) == {"period_start", "period_end", "gmi"}
    assert confirm(client, p["batch_id"], stats["review_sha256"])["ok"]
    assert client.get("/api/v1/documents/").json()[0]["reported_statistics"] == stats
    assert build_document_portability_export(owner)["reports"][0]["reported_statistics"] == stats
    assert not LogEntry.objects.exists()
