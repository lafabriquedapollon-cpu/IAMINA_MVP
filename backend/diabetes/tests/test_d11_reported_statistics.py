"""Synthetic generic layouts only; native PDF extraction, no model or storage."""
import hashlib
from unittest.mock import patch
import pytest
from diabetes.evals.pulper_qualification import _pdf
from media.documents.extractors.pdf import extract_pdf
from diabetes.services.documents.extractors.reported_statistics import extract_reported_statistics

EN = [
    "Reported glucose statistics", "Period start: 2026-08-01", "Period end: 2026-08-14",
    "Method: AGP", "Mean glucose: 154.50 mg/dL", "Coverage: 92.50 %",
    "GMI: 7.24 %", "CV: 34.5 %", "TIR [70;180] mg/dL: 72.50 %",
    "TBR <70 mg/dL: 2.25 %", "TAR >180 mg/dL: 25.25 %",
]
FR = [
    "Statistiques glycémiques rapportées", "Début de période: 2026-08-01", "Fin de période: 2026-08-14",
    "Méthode: AGP", "Glucose moyen: 8,50 mmol/L", "Couverture: 92,50 %",
    "GMI: 7,24 %", "CV: 34,5 %", "TIR [3,9;10] mmol/L: 72,50 %",
    "TBR <3,9 mmol/L: 2,25 %", "TAR >10 mmol/L: 25,25 %",
]

def extract(lines):
    payload = _pdf("\n".join(lines))
    digest = hashlib.sha256(payload).hexdigest()
    with patch("llm.factory.get_llm", side_effect=AssertionError("No model allowed")) as llm:
        text, scanned = extract_pdf(payload)
        assert not scanned
        try:
            result = extract_reported_statistics(text, digest)
        finally:
            llm.assert_not_called()
    return digest, result

@pytest.mark.parametrize("lines,unit,mean,low,high",[
    (EN,"mg/dL","154.50","70","180"),(FR,"mmol/L","8.50","3.9","10"),
], ids=["en-mgdl","fr-mmoll"])
def test_exact_documentary_facts(lines,unit,mean,low,high):
    digest,record=extract(lines)
    assert record.record_type=="reported_glucose_statistics"
    assert record.source_ref=="text:L0001"
    fields={f.code:f for f in record.fields}
    expected={
        "period_start":("2026-08-01",None,2),"period_end":("2026-08-14",None,3),
        "method":("AGP",None,4),"mean_glucose":(mean,unit,5),"coverage":("92.50","%",6),
        "gmi":("7.24","%",7),"cv":("34.5","%",8),"tir":("72.50","%",9),
        "tir_lower":(low,unit,9),"tir_upper":(high,unit,9),"tbr":("2.25","%",10),
        "tbr_threshold":(low,unit,10),"tbr_comparator":("<",None,10),
        "tar":("25.25","%",11),"tar_threshold":(high,unit,11),"tar_comparator":(">",None,11),
    }
    assert set(fields)==set(expected)
    for key,(value,u,line) in expected.items():
        f=fields[key]
        assert (f.value,f.unit,f.source_ref)==(value,u,f"text:L{line:04d}")
        assert f.verified and f.provenance.evidence_verified and f.provenance.source_sha256==digest
        assert f.raw_value in lines[line-1]
    assert fields["coverage"].raw_value==("92.50" if unit=="mg/dL" else "92,50")
    assert fields["mean_glucose"].raw_value==("154.50" if unit=="mg/dL" else "8,50")

def test_partial_explicit_report_no_invention():
    _,record=extract([*EN[:3],EN[6]])
    assert {f.code for f in record.fields}=={"period_start","period_end","gmi"}

def changed(index,line):
    return [*EN[:index],line,*EN[index+1:]]

@pytest.mark.parametrize("lines,code",[
    (changed(0,"Vendor-specific unqualified report"),"reported_statistics_profile_unqualified"),
    ([EN[0],*EN[2:]],"reported_statistics_period_missing"),
    (changed(1,"Period start: 2026-08-20"),"reported_statistics_period_invalid"),
    (changed(1,"Period start: 2026-02-30"),"reported_statistics_period_invalid"),
    (changed(1,"Period start: 01/08/2026"),"reported_statistics_line_unqualified"),
    (changed(4,"Mean glucose: 154.50"),"reported_statistics_line_unqualified"),
    (changed(5,"Coverage: 101 %"),"reported_statistics_percentage_invalid"),
    (changed(6,"HbA1c: 7.24 %"),"reported_statistics_line_unqualified"),
    (changed(8,"TIR: 72.50 %"),"reported_statistics_line_unqualified"),
    (changed(8,"TIR [180;70] mg/dL: 72.50 %"),"reported_statistics_threshold_invalid"),
    (changed(9,"TBR >70 mg/dL: 2.25 %"),"reported_statistics_comparator_invalid"),
    (changed(9,"TBR <60 mg/dL: 2.25 %"),"reported_statistics_threshold_conflict"),
    (changed(10,"TAR >180 mmol/L: 25.25 %"),"reported_statistics_threshold_conflict"),
    ([*EN,EN[6]],"reported_statistics_duplicate"),
    ([*EN[:3],"2026-08-01 12:00 154 mg/dL"],"reported_statistics_line_unqualified"),
    (EN[:4],"reported_statistics_metrics_missing"),
],ids=["header","missing-period","reversed-period","invalid-date","ambiguous-date","missing-unit",
       "invalid-percentage","lab-confusion","missing-threshold","reversed-range","comparator",
       "threshold-conflict","unit-conflict","duplicate","no-series","missing-metrics"])
def test_refusal(lines,code):
    with pytest.raises(ValueError,match=code):
        extract(lines)
