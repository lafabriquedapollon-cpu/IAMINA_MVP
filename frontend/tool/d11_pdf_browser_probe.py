"""Real browser -> Flutter -> Django HTTP -> ephemeral PostgreSQL/Redis.
Credentials are synthetic, supplied from a private temporary file; never logged
or archived. All browser egress except two loopback origins is blocked.
"""
import hashlib
import io
from reportlab.pdfgen import canvas
import http.server
import json
import os
from pathlib import Path
import threading
import traceback
from functools import partial
from contextlib import contextmanager

from playwright.sync_api import sync_playwright

proof = Path(os.environ["RUNNER_TEMP"]) / "d11-browser-proof"
proof.mkdir(parents=True, exist_ok=True)
webroot = Path(os.environ["RUNNER_TEMP"]) / "d11-web"
tokens = json.loads(Path(os.environ["D11_TOKEN_FILE"]).read_text())
backend = "http://127.0.0.1:8000"
def pdf(value):
    stream=io.BytesIO()
    doc=canvas.Canvas(stream)
    for y,line in zip((790,766,742),("Synthetic laboratory report for qualification, no patient data.",
            f"HbA1c: {value} %","Fasting glucose: 126.5 mg/dL")):
        doc.drawString(72,y,line)
    doc.save()
    return stream.getvalue()

valid=pdf("7.24")
invalid=pdf("8.1")

def aggregate_pdf(lang, invalid=False):
    lines = (["Statistiques glycémiques rapportées","Début de période: 2026-08-01",
        "Fin de période: 2026-08-14","Méthode: AGP","Glucose moyen: 8,50 mmol/L",
        "Couverture: 92,50 %","GMI: 7,24 %","CV: 34,5 %",
        "TIR [3,9;10] mmol/L: 72,50 %","TBR <3,9 mmol/L: 2,25 %","TAR >10 mmol/L: 25,25 %"]
        if lang=="fr" else ["Reported glucose statistics","Period start: 2026-08-01",
        "Period end: 2026-08-14","Method: AGP","Mean glucose: 154.50 mg/dL",
        "Coverage: 92.50 %","GMI: 7.24 %","CV: 34.5 %",
        "TIR [70;180] mg/dL: 72.50 %","TBR <70 mg/dL: 2.25 %","TAR >180 mg/dL: 25.25 %"])
    if invalid: del lines[1]
    stream=io.BytesIO()
    doc=canvas.Canvas(stream)
    for index,line in enumerate(lines):
        doc.drawString(72,790-index*24,line)
    doc.save()
    return stream.getvalue()
def unsupported_vendor_pdf(vendor):
    # Constructed signatures, NOT native manufacturer exports.
    stream=io.BytesIO()
    doc=canvas.Canvas(stream)
    for index,line in enumerate((vendor+" AGP Report", "Glucose Statistics and Targets",
            "Synthetic qualification fixture, no patient data.", "HbA1c: 7.81 %")):
        doc.drawString(72,790-index*24,line)
    doc.save()
    return stream.getvalue()

cases = [(engine, lang, w, h) for engine in ("chromium", "webkit")
         for lang in ("fr", "ar") for w, h in ((390, 844), (768, 1024), (1280, 900))]

class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()
    def log_message(self, *args):
        pass

@contextmanager
def serve():
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0),
        partial(Handler, directory=str(webroot))) as server:
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            t.join()

def exercise(browser, origin, engine, lang, w, h):
    label = f"{engine}-{lang}-{w}x{h}"
    token = tokens[label]
    ctx = browser.new_context(viewport={"width":w, "height":h},
        device_scale_factor=1, has_touch=w<1000, locale=lang, service_workers="block")
    blocked, errors, frames, network, bad_fonts = [], [], [], [], []
    def guard(route):
        url = route.request.url
        if ((url.startswith(origin+"/") and route.request.method == "GET")
            or (url.startswith(backend+"/api/v1/documents/") and
                route.request.method in ("GET","POST","OPTIONS"))
            or url.startswith(("blob:", "data:"))):
            route.continue_()
        else:
            blocked.append(url.split("?",1)[0])
            route.abort()
    ctx.route("**/*", guard)
    page = ctx.new_page()
    attempts, request_events = [], []
    crashed = []
    page.on("crash", lambda _: crashed.append(True))
    # Only event types/coordinates and route names; no field values or headers.
    page.add_init_script("""window.d11PointerEvents = [];
      for (const name of ['pointerdown','pointerup','pointercancel','touchstart','touchend','touchcancel','click']) {
        document.addEventListener(name, e => {
          const t = e.changedTouches && e.changedTouches[0] || e;
          window.d11PointerEvents.push({type:name,x:t.clientX,y:t.clientY,
            target:e.target && e.target.tagName, pointer:e.pointerType || null});
          if(window.d11PointerEvents.length>200) window.d11PointerEvents.shift();
        }, true);
      }""")
    def record_request(req, event):
        if req.url.startswith(backend+"/api/v1/documents/"):
            path = req.url.split("?",1)[0]
            route = "confirm" if "/confirm/" in path else ("ingest" if path.endswith("/ingest") else "list")
            request_events.append({"event":event,"method":req.method,"route":route})
    page.on("request", lambda r: record_request(r,"request"))
    page.on("requestfailed", lambda r: record_request(r,"failed"))
    page.on("requestfinished", lambda r: record_request(r,"finished"))
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: network.append((r.request.method,r.status))
            if r.url.startswith(backend+"/api/v1/documents/") else None)
    page.on("response", lambda r: bad_fonts.append((r.status, r.url.split("?",1)[0]))
            if r.url.startswith(origin+"/qa-font-fallback/") and r.status >= 400 else None)
    def ui():
        return page.evaluate("JSON.parse(d11Ui())")
    def control(key, enabled=None):
        page.wait_for_function("""([k,e])=>{const v=JSON.parse(d11Ui())[k];
          return v&&v.w>0&&v.h>0&&(e===null||v.enabled===e)}""",arg=[key,enabled],timeout=20000)
        return ui()[key]
    def visible_control(key, enabled=None):
        rect=control(key,enabled)
        assert rect["x"]>=0 and rect["y"]>=0, (key,rect)
        assert rect["x"]+rect["w"]<=w+1 and rect["y"]+rect["h"]<=h+1, (key,rect)
        return rect
    def tap(key, enabled=None):
        rect=control(key,enabled)
        for _ in range(5):
            x,y=rect["x"]+rect["w"]/2,rect["y"]+rect["h"]/2
            # The AGP review is inside a clipped scroll region above a fixed footer.
            # Its render box may be inside the window but outside the hit-test region.
            bottom=h
            if key=="d11-aggregate-review":
                bottom=control("d11-confirm-import")["y"]-8
            if 0<=x<w and 0<=y<bottom and (key!="d11-aggregate-review" or rect["y"]+rect["h"]<=bottom):
                before=page.evaluate("window.d11PointerEvents.length")
                attempt={"key":key,"x":x,"y":y,"input":"touch" if w<1000 else "mouse","event_index":before}
                attempts.append(attempt)
                if w<1000: page.touchscreen.tap(x,y)
                else: page.mouse.click(x,y)
                # Allow the actual Flutter gesture and route animation to settle.
                # No fallback click or direct invocation of a widget callback.
                page.wait_for_timeout(350)
                attempt["events"]=page.evaluate("i=>window.d11PointerEvents.slice(i)",before)
                return
            page.mouse.move(w/2,h/2)
            page.mouse.wheel(0, min(450,max(-450,y-bottom/2)))
            page.wait_for_timeout(200)
            rect=control(key,enabled)
        raise AssertionError(("not reachable",key,rect))
    def shot(stage):
        path=proof/f"{label}-{stage}.png"
        page.screenshot(path=str(path),animations="disabled")
        frames.append({"file":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest()})
        assert not ui()["errors"], ui()["errors"]
    def reports():
        r=ctx.request.get(backend+"/api/v1/documents/",headers={"Authorization":"Bearer "+token})
        assert r.status==200, r.status
        return r.json()
    def choose(payload):
        with page.expect_response(lambda r: r.url.startswith(backend+"/api/v1/documents/ingest")
                and r.request.method=="POST",timeout=30000) as response:
            with page.expect_file_chooser(timeout=15000) as chooser:
                tap("choose-document-button",True)
            chooser.value.set_files({"name":"synthetic.pdf",
                "mimeType":"application/pdf","buffer":payload})
        r=response.value
        assert r.status==200, r.status
        assert "d11-source-clock-analyze" not in ui()
        return r.json()
    try:
        page.goto(origin+"/",wait_until="load",timeout=60000)
        page.wait_for_function("typeof d11Mount==='function'",timeout=60000)
        page.evaluate("([lang,token,backend])=>d11Mount(lang,token,backend)",[lang,token,backend])
        control("choose-document-button",True)
        assert ui()["direction"]==("rtl" if lang=="ar" else "ltr")
        shot("pick")
        assert reports()==[]
        preview=choose(valid)
        assert preview['source_format']=='pdf'
        assert not preview["errors"] and not preview["glucose_readings"], preview["errors"]
        assert preview["lab_values"]["hba1c_pct"]==7.24
        assert preview["lab_values"]["fasting_glucose_mgdl"]==126.5
        control("d11-confirm-import",True)
        assert reports()==[]
        control("d11-review-ready")
        assert "7.24 %" in ui()["texts"] and "126.5 mg/dL" in ui()["texts"]
        assert not any("extracted=" in x or "Confiance :" in x or "الثقة:" in x for x in ui()["texts"])
        shot("preview")
        with page.expect_response(lambda r: "/api/v1/documents/confirm/" in r.url
                and r.request.method=="POST",timeout=30000) as response:
            tap("d11-confirm-import",True)
        confirmed=response.value.json()
        assert response.value.status==200 and confirmed["ok"] and confirmed["glucose_readings_saved"]==0 and confirmed["lab_report_id"] is not None
        control("d11-import-result")
        expected="تم استيراد المستند!" if lang=="ar" else "Document importé !"
        assert ui()["d11-import-result"]["text"]==expected
        shot("saved")
        assert len(reports())==1
        assert reports()[0]["hba1c_pct"]==7.24 and reports()[0]["fasting_glucose_mgdl"]==126.5
        tap("d11-import-another",True)
        preview=choose(invalid)
        assert preview['errors'] and preview['needs_review']
        control("d11-review-blocked")
        button=ui().get('d11-confirm-import')
        assert button is None or button['enabled'] is False
        control("d11-review-blocked")
        assert "d11-review-ready" not in ui()
        assert not any(x in ui()["texts"] for x in ("HbA1c", "7.24 %", "126.5 mg/dL"))
        assert "d11-confirm-import" not in ui()
        assert not any("csv_review_required" in x or "timestamp_requires_review=" in x or "Confiance :" in x or "الثقة:" in x for x in ui()["texts"])
        shot("blocked")
        assert len(reports())==1
        tap("d11-cancel-preview",True)
        preview=choose(aggregate_pdf(lang))
        stats=preview["reported_statistics"]
        assert not preview["errors"] and stats["status"]=="reported_by_document"
        assert preview["document_type"]=="reported_glucose_statistics"
        unit="mmol/L" if lang=="fr" else "mg/dL"
        low,high=("3,9","10") if lang=="fr" else ("70","180")
        mean="8,50" if lang=="fr" else "154.50"
        def decimal(value):
            return value.replace(".",",") if lang=="fr" else value
        expected={
            "period_start":("2026-08-01",None,2),"period_end":("2026-08-14",None,3),
            "method":("AGP",None,4),"mean_glucose":(mean,unit,5),
            "coverage":(decimal("92.50"),"%",6),"gmi":(decimal("7.24"),"%",7),
            "cv":(decimal("34.5"),"%",8),"tir":(decimal("72.50"),"%",9),
            "tir_lower":(low,unit,9),"tir_upper":(high,unit,9),
            "tbr":(decimal("2.25"),"%",10),"tbr_threshold":(low,unit,10),
            "tbr_comparator":("<",None,10),"tar":(decimal("25.25"),"%",11),
            "tar_threshold":(high,unit,11),"tar_comparator":(">",None,11),
        }
        assert set(stats["fields"])==set(expected)
        assert stats["fields"]["mean_glucose"]["raw_value"]==("8,50" if lang=="fr" else "154.50")
        assert stats["fields"]["gmi"]["raw_value"]==("7,24" if lang=="fr" else "7.24")
        assert len(reports())==1
        visible_control("d11-confirm-import",False)
        title=visible_control("d11-aggregate-title")
        assert title["text"]==("Statistiques glycémiques rapportées par le document" if lang=="fr" else "إحصاءات الغلوكوز الواردة في المستند")
        if lang=="fr" and w==390:
            assert title["h"]>=30, title
        assert ui()["d11-aggregate-review"]["checked"] is False
        for code,(raw,field_unit,line) in expected.items():
            field=stats["fields"][code]
            ref=f"text:L{line:04d}"
            assert field=={"raw_value":raw,"value":raw.replace(",","."),
                "unit":field_unit,"source_ref":ref,"evidence_verified":True}
            display=raw+(" "+field_unit if field_unit else "")
            assert ui()["d11-aggregate-field-"+code]["text"]==display
            assert ui()["d11-aggregate-source-"+code]["text"].endswith(ref)
            assert ui()["d11-aggregate-label-"+code]["text"]
        assert len([n for n in network if n[0]=="POST"])==4
        shot("aggregate-preview")
        tap("d11-aggregate-review",True)
        assert ui()["d11-aggregate-review"]["checked"] is True
        visible_control("d11-confirm-import",True)
        tap("d11-aggregate-review",True)
        visible_control("d11-confirm-import",False)
        assert len([n for n in network if n[0]=="POST"])==4
        tap("d11-aggregate-review",True)
        visible_control("d11-confirm-import",True)
        shot("aggregate-reviewed")
        with page.expect_response(lambda r: "/api/v1/documents/confirm/" in r.url
                and r.request.method=="POST",timeout=30000) as response:
            tap("d11-confirm-import",True)
        assert response.value.request.url.endswith("reported_statistics_review_sha256="+stats["review_sha256"])
        confirmed=response.value.json()
        assert response.value.status==200 and confirmed["ok"] and confirmed["glucose_readings_saved"]==0
        control("d11-import-result")
        shot("aggregate-saved")
        saved=[r for r in reports() if r["document_type"]=="reported_glucose_statistics"]
        assert len(saved)==1 and saved[0]["reported_statistics"]==stats
        assert saved[0]["hba1c_pct"] is None and len(reports())==2
        tap("d11-import-another",True)
        preview=choose(aggregate_pdf(lang,invalid=True))
        assert preview["errors"] and preview["reported_statistics"] is None
        control("d11-review-blocked")
        assert "d11-confirm-import" not in ui() and "d11-aggregate-review" not in ui()
        assert len(reports())==2
        shot("aggregate-blocked")
        assert len([n for n in network if n[0]=="POST"])==6,network
        # Four synthetic refusal cases per manufacturer, across all viewports.
        vendor=("LibreView","Dexcom Clarity","LinX")[((engine=="webkit")+(lang=="ar")+(390,768,1280).index(w))%3]
        before_vendor=reports()
        tap("d11-cancel-preview",True)
        preview=choose(unsupported_vendor_pdf(vendor))
        assert preview["document_type"]=="reported_glucose_statistics"
        assert preview["errors"] and preview["needs_review"]
        assert preview["reported_statistics"] is None and not preview["glucose_readings"]
        assert all(value is None for value in preview["lab_values"].values())
        control("d11-review-blocked")
        assert not any(key in ui() for key in ("d11-confirm-import","d11-aggregate-review","d11-review-ready"))
        assert not any("7.81" in text or text=="HbA1c" for text in ui()["texts"])
        assert len(before_vendor)==2 and reports()==before_vendor
        shot("vendor-blocked")
        assert len([n for n in network if n[0]=="POST"])==7,network
        assert not errors and not blocked and not bad_fonts, (errors,blocked,bad_fonts)
        result={"case":label,"source":os.environ["GITHUB_SHA"],"status":"PASS",
                "real_http":True,"unsupported_vendor":vendor,"frames":frames,"network":network,
                "attempts":attempts,"requests":request_events}
        print("PASS",label,flush=True)
    except Exception as exc:
        # Preserve the original failure even if the page or browser has died.
        # Do not log exception messages, URLs, payloads or bearer tokens.
        trace=[{"function":f.name,"line":f.lineno} for f in traceback.extract_tb(exc.__traceback__)
               if Path(f.filename).name==Path(__file__).name]
        capture_error=None
        dialog_open=None
        try:
            page.screenshot(path=str(proof/f"{label}-failure.png"),timeout=5000)
        except Exception as capture_exc:
            capture_error=type(capture_exc).__name__
        try:
            if not crashed and not page.is_closed():
                dialog_open="d11-source-clock-analyze" in ui()
        except Exception:
            pass
        # No browser payloads, tokens or raw document bytes in reports.
        result={"case":label,"status":"FAIL","source":os.environ["GITHUB_SHA"],
                "frames":frames,"network":network,"blocked_count":len(blocked),
                "browser_error_count":len(errors),"failure_type":type(exc).__name__,
                "attempts":attempts,"requests":request_events,
                "dialog_open":dialog_open,"page_crashed":bool(crashed),
                "failure_trace":trace,"failure_capture_error":capture_error,
                "last_frame":frames[-1]["file"] if frames else None}
        print("FAIL",label,type(exc).__name__,json.dumps({"requests":request_events,"last_attempt":attempts[-1] if attempts else None,"dialog_open":dialog_open,"blocked_count":len(blocked),"page_crashed":bool(crashed),"failure_trace":trace,"failure_capture_error":capture_error,"last_frame":result["last_frame"]}),flush=True)
        raise
    finally:
        if "result" in locals():
            (proof/f"{label}.json").write_text(json.dumps(result,indent=2))
        ctx.close()

failures = []
with serve() as origin, sync_playwright() as pw:
    # Isolate browser processes, not just contexts. Run the unexplained failure
    # first; every case still runs once, with its own synthetic fixture.
    ordered=sorted(cases,key=lambda case:case!=("webkit","ar",390,844))
    for engine,lang,w,h in ordered:
        browser=None
        try:
            browser=getattr(pw,engine).launch()
            exercise(browser,origin,engine,lang,w,h)
        except Exception as exc:
            failures.append((engine,lang,w,h,type(exc).__name__))
            print("CASE_ERROR",engine,lang,w,h,type(exc).__name__,flush=True)
        finally:
            if browser is not None:
                browser.close()
assert not failures, failures
print("D11_PDF_BROWSER_REAL_HTTP_PASS 12/12",flush=True)
