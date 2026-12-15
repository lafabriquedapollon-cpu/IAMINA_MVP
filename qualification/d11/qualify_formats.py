"""D11-03 format qualification: real Pulper, synthetic fixtures, no live AI.
Report all gates, including failures; never call an external parser.
"""
import csv, hashlib, io, json, os, sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import django
django.setup()
from django.contrib.auth.models import User
from django.db import connection, transaction
from diabetes.models import LabReport, LogEntry
from diabetes.services.documents.pulper import ingest
from diabetes.services.documents.store import persist
from diabetes.services.documents.extractors.spreadsheet import csv_commit_blocker
from diabetes.evals.pulper_qualification import build_corpus
from media.documents.extractors.pdf import extract_pdf

root=Path(os.environ["RUNNER_TEMP"])/"d11-03"
fixtures=root/"synthetic"
report_path=root/"qualification.json"
manifest=json.loads(Path("../qualification/d11/formats_manifest.json").read_text())
assert connection.vendor=="postgresql"
assert connection.settings_dict["HOST"]=="127.0.0.1"
assert connection.settings_dict["NAME"]=="iamina_d11_ci"
assert not User.objects.exists()
assert not LabReport.objects.exists() and not LogEntry.objects.exists()
assert set(p.name for p in fixtures.glob("*.csv"))==set(manifest)
for name,digest in manifest.items():
    assert hashlib.sha256((fixtures/name).read_bytes()).hexdigest()==digest, name
print("D11_CORPUS_EXACT_10_OF_10",flush=True)
report={"source":os.environ["GITHUB_SHA"],"synthetic_only":True,
        "csv_files_verified":10,"csv":[],"office":[],"pdf":[],"gates":{},
        "live_parser_qualified":False,"clinical_qualification":False,
        "not_qualified":["XLS legacy (blocked; not supported)","LinX","Medtronic","vendor locale variants not in corpus","live PDF/lab parser","AGP metrics mapping","OCR"]}
counts={"expected":0,"extracted":0,"resolved":0,"unresolved":0,"mismatches":0}
zone=ZoneInfo("Africa/Casablanca")
def expected_rows(name,data):
    if name.startswith("edge_"):
        return {}
    rows=list(csv.reader(io.StringIO(data.decode("utf-8-sig")),delimiter=";" if "semicolon" in name else ","))
    hi=1 if "libreview" in name else 0
    result={}
    for i,row in enumerate(rows[hi+1:],hi+2):
        d=dict(zip(rows[hi],row))
        unit="mmol/L" if "mmol" in name else "mg/dL"
        if "libreview" in name:
            if d["Record Type"] not in ("0","1"): continue
            col=("Historic" if d["Record Type"]=="0" else "Scan")+" Glucose "+unit
            tc="Device Timestamp"
            fmt="%d/%m/%Y %H:%M" if "semicolon" in name else "%d-%m-%Y %H:%M" if "mmol" in name else "%m-%d-%Y %I:%M %p"
        elif "clarity" in name:
            if d["Event Type"]!="EGV":continue
            col=f"Glucose Value ({unit})";tc="Timestamp (YYYY-MM-DDThh:mm:ss)";fmt="%Y-%m-%dT%H:%M:%S"
        else:
            col="glucose";tc="timestamp";unit=d["unit"];fmt="%Y-%m-%d %H:%M"
        try: v=Decimal(d[col].replace(",","."))
        except Exception:continue
        local=datetime.strptime(d[tc],fmt)
        # Corpus contains only this documented fold and no spring gap.
        ambiguous="clock-change" in name and local.date().isoformat()=="2026-02-15" and local.hour==2
        instant=None if ambiguous else local.replace(tzinfo=zone).astimezone(timezone.utc)
        result[i]=(col,tc,v,unit,d[tc],instant)
    return result

def csv_case(name):
    data=(fixtures/name).read_bytes()
    expected=expected_rows(name,data)
    order="DMY" if "libreview_mmol" in name else "MDY" if "libreview" in name else None
    out=ingest(data,name,"text/csv",source_timezone="Africa/Casablanca",source_date_order=order)
    actual=out.glucose_readings
    mismatches=0
    seen=set()
    for r in actual:
        ev=r.evidence.get("value_mgdl")
        try:
            assert ev and ev.verified and ev.source_ref.startswith("row:")
            i=int(ev.source_ref.split(";")[0].split(":")[1])
            assert i not in seen
            seen.add(i)
            col,tc,v,unit,raw,instant=expected[i]
            assert ev.source_ref==f"row:{i};column:{col}"
            assert Decimal(ev.raw_value.replace(",","."))==v
            assert Decimal(str(r.original_value))==v and r.original_unit==unit
            target=v if unit=="mg/dL" else v*Decimal("18.018")
            assert abs(Decimal(str(r.value_mgdl))-target)<=Decimal("0.050001")
            if instant is None:
                assert r.timestamp is None
            else:
                te=r.evidence["timestamp"]
                assert te.verified and te.source_ref==f"row:{i};column:{tc}" and te.raw_value==raw
                ts=datetime.fromisoformat(r.timestamp)
                assert ts.utcoffset() is not None and ts.astimezone(timezone.utc)==instant
        except (AssertionError,AttributeError,KeyError,ValueError,TypeError):
            mismatches+=1
    mismatches+=len(set(expected)-seen)
    resolved=sum(r.timestamp is not None for r in actual)
    expected_unresolved=sum(x[-1] is None for x in expected.values())
    blocker=csv_commit_blocker(out)
    safe=bool(blocker or out.errors) if not expected or expected_unresolved else blocker is None and not out.errors
    # No guessed clocks: without explicit source metadata, all numeric readings stay blocked.
    no_clock=ingest(data,name,"text/csv")
    safe=safe and not any(r.timestamp for r in no_clock.glucose_readings) and bool(csv_commit_blocker(no_clock) or no_clock.errors)
    ok=len(actual)==len(expected) and resolved==len(expected)-expected_unresolved and mismatches==0 and safe
    item={"file":name,"expected":len(expected),"extracted":len(actual),"resolved":resolved,
          "unresolved":len(actual)-resolved,"mismatches":mismatches,"safe_commit_gate":safe,"pass":ok}
    report["csv"].append(item)
    for k in counts:counts[k]+=item[k]
    print("CSV",json.dumps(item),flush=True)

def workbook(ext,rows,extra_sheet=False):
    b=io.BytesIO()
    if ext=="xlsx":
        from openpyxl import Workbook
        book=Workbook()
        for row in rows:book.active.append(row)
        if extra_sheet: book.create_sheet("second").append(["synthetic"])
        book.save(b)
    else:
        import xlwt
        book=xlwt.Workbook();sheet=book.add_sheet("synthetic")
        for i,row in enumerate(rows):
            for j,v in enumerate(row):sheet.write(i,j,v)
        book.save(b)
    return b.getvalue()

def office_case(ext,kind,rows,expected,*,extra_sheet=False,legacy=False):
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if ext=="xlsx" else "application/vnd.ms-excel"
    data=workbook(ext,rows,extra_sheet)
    with transaction.atomic():
        user=User.objects.create_user(username=f"d11-{ext}-{kind}")
        out=ingest(data,"synthetic."+ext,mime)
        if legacy:
            out.extractor_version="2"
        r=persist(out,user,"d11-format-probe")
        saved=LogEntry.objects.filter(patient=user).count()
        reports=LabReport.objects.filter(patient=user).count()
        if expected is None:
            ok=not r.ok and saved==reports==0
        else:
            reading=LogEntry.objects.filter(patient=user).first()
            ok=r.ok and saved==1 and reports==1 and reading is not None and float(reading.blood_sugar)==expected and reading.logged_at==datetime(2026,8,20,7,15,tzinfo=timezone.utc)
        if ext=="xls":
            ok=ok and any("xls_legacy_unqualified" in e for e in out.errors)
        if expected is not None and out.glucose_readings:
            e=out.glucose_readings[0].evidence
            ok=ok and all(e[k].verified and e[k].source_ref.startswith("sheet:1;row:2;column:") for k in ("value_mgdl","timestamp"))
        item={"format":ext,"case":kind,"expected":("reject" if expected is None else "one_exact_reading"),
              "extracted":len(out.glucose_readings),"persist_ok":r.ok,"saved":saved,"reports":reports,"pass":bool(ok)}
        transaction.set_rollback(True)
    assert not User.objects.exists() and not LogEntry.objects.exists() and not LabReport.objects.exists()
    report["office"].append(item)
    print("OFFICE",json.dumps(item),flush=True)

with patch("llm.factory.get_llm",side_effect=AssertionError("External parser forbidden in D11-03")) as llm:
    for name in sorted(manifest):csv_case(name)
    for ext in ("xlsx","xls"):
        office_case(ext,"explicit_unit_offset",[["timestamp","mg/dL"],["2026-08-20T08:15:00+01:00",126]],126 if ext=="xlsx" else None)
        office_case(ext,"missing_unit",[["timestamp","glucose"],["2026-08-20T08:15:00+01:00",126]],None)
        office_case(ext,"contradictory_unit",[["timestamp","mg/dL","unit"],["2026-08-20T08:15:00+01:00",126,"mmol/L"]],None)
        office_case(ext,"naive_timestamp",[["timestamp","mg/dL"],["2026-08-20 08:15:00",126]],None)
        office_case(ext,"ambiguous_DST",[["timestamp","mg/dL"],["2026-02-15 02:15:00",126]],None)
        office_case(ext,"mixed_valid_unresolved",[["timestamp","mg/dL"],["2026-08-20T08:15:00+01:00",126],["2026-08-20 08:20:00",127]],None)
    office_case("xlsx","explicit_unit_column",[["timestamp","glucose","unit"],["2026-08-20T08:15:00+01:00",126,"mg/dL"]],126)
    office_case("xlsx","formula",[["timestamp","mg/dL"],["2026-08-20T08:15:00+01:00","=120+6"]],None)
    office_case("xlsx","multiple_sheets",[["timestamp","mg/dL"],["2026-08-20T08:15:00+01:00",126]],None,extra_sheet=True)
    office_case("xlsx","legacy_staged_batch",[["timestamp","mg/dL"],["2026-08-20T08:15:00+01:00",126]],None,legacy=True)
    office_case("xlsx","mixed_invalid_numeric",[["timestamp","mg/dL"],["2026-08-20T08:15:00+01:00",126],["2026-08-20T08:20:00+01:00","not-numeric"]],None)
    cases={c.case_id:c for c in build_corpus()}
    c=cases["pdf-hba1c"]
    text,scanned=extract_pdf(c.payload)
    report["pdf"].append({"case":"digital_text_hba1c","scope":"text extraction only","pass":not scanned and "HbA1c: 7.2 %" in text})
    for name in ("scanned-pdf","mime-spoof","corrupt-pdf"):
        c=cases[name];out=ingest(c.payload,c.filename,c.mime_type)
        report["pdf"].append({"case":name,"scope":"fail closed","pass":bool(any(c.expected_error_code in e for e in out.errors) and not out.glucose_readings and not out.is_usable)})
    report["gates"]["no_llm_calls"]=llm.call_count==0
report["csv_totals"]=counts
report["gates"]["csv"]=all(x["pass"] for x in report["csv"]) and counts=={"expected":7123,"extracted":7123,"resolved":7115,"unresolved":8,"mismatches":0}
report["gates"]["xlsx"]=all(x["pass"] for x in report["office"] if x["format"]=="xlsx")
report["gates"]["xls_fail_closed"]=all(x["pass"] for x in report["office"] if x["format"]=="xls")
report["gates"]["pdf_text_and_fail_closed"]=all(x["pass"] for x in report["pdf"])
report["passed"]=all(report["gates"].values())
report_path.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
print("D11_FORMAT_VERDICT",json.dumps(report["gates"]),flush=True)
sys.exit(0 if report["passed"] else 1)
