"""Initial D5-14 actual browser slice. Synthetic debug memory only.
No API/network writes or direct widget callbacks. Read-only UI/DB probes.
Not full FUE: fixture routing is not product admission or persistence.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import traceback

from playwright.sync_api import sync_playwright
from PIL import Image

ORIGIN = "http://127.0.0.1:7385"
HEAD = os.environ["GITHUB_SHA"]
SLICE = os.environ.get("D5_WEB_SLICE", "initial")
ENGINE = os.environ.get("D5_WEB_ENGINE", "chromium")
assert SLICE in ("initial","consumers","mixed","gaps","accessibility","editor")
assert ENGINE in ("chromium","webkit")
MMOL_REPORT = ENGINE=="webkit" and SLICE=="consumers"
OUT = Path(os.environ["RUNNER_TEMP"]) / "d5-14-web-proof" / (ENGINE+"-"+SLICE)
OUT.mkdir(parents=True,exist_ok=True)
cases = []

def exercise(browser, locale, width, height):
    case = {"engine":ENGINE,"locale":locale,"viewport":[width,height],"head":HEAD,"checks":[],"frames":[]}
    cases.append(case)
    ctx = browser.new_context(viewport={"width":width,"height":height},
        device_scale_factor=1,has_touch=width<1000,service_workers="block",
        locale={"fr":"fr-FR","ar":"ar-MA"}[locale])
    blocked, errors = [], []
    def guard(route):
        url=route.request.url
        if (url.startswith(ORIGIN+"/") and route.request.method=="GET") or url.startswith(("blob:","data:")):
            route.continue_()
        else:
            blocked.append(url.split("?",1)[0])
            route.abort()
    ctx.route("**/*",guard)
    page=ctx.new_page()
    console_errors = []
    page.on("pageerror",lambda error:errors.append(str(error)))
    case["browser_process_scope"]="per-case" if ENGINE=="webkit" else "per-slice"
    case["page_crashed"]=False
    page.on("crash",lambda _:case.update(page_crashed=True))
    page.on("console",lambda msg:console_errors.append(msg.text[:2000]) if msg.type=="error" else None)
    # Diagnostic only: preserve original behavior and rethrow original errors.
    page.add_init_script("""(() => {
      const failures = [];
      window.d5IntlFailures = failures;
      for (const name of ['DateTimeFormat','NumberFormat','Collator','PluralRules',
        'RelativeTimeFormat','ListFormat','DisplayNames','Segmenter','getCanonicalLocales']) {
        const original = Intl[name];
        if (typeof original !== 'function') continue;
        function capture(args,error) {
          failures.push({api:name,locales:String(args[0]),error:String(error),
            stack:String(error.stack || '').slice(0,6000)});
        }
        Intl[name] = new Proxy(original,{
          apply(target,self,args) {
            try {return Reflect.apply(target,self,args);}
            catch(error) {capture(args,error);throw error;}
          },
          construct(target,args,newTarget) {
            try {return Reflect.construct(target,args,newTarget);}
            catch(error) {capture(args,error);throw error;}
          }
        });
      }
      window.d5LocalePreflight = {
        language:navigator.language,languages:Array.from(navigator.languages),
        canonical:Intl.getCanonicalLocales(navigator.languages),
        date:new Intl.DateTimeFormat(navigator.language).resolvedOptions().locale
      };
    })()""")
    def ui():
        return page.evaluate("JSON.parse(d5Ui())")
    def db():
        return page.evaluate("d5Read().then(JSON.parse)")
    def control(key):
        # Return the same observed rectangle that satisfied the predicate,
        # never query a second potentially disappearing element.
        return page.wait_for_function("key=>{const r=JSON.parse(d5Ui())[key];return r&&r.w>0&&r.h>0?r:null}",arg=key,timeout=30000).json_value()
    def route_ready(name, row_id=None):
        return page.wait_for_function("""([name,id])=>{
          const s=JSON.parse(d5Ui()), r=s[name];
          return r && r.current && r.settled && (id===null || r.id===id) ? r : null;
        }""",arg=[name,row_id],timeout=30000).json_value()
    def reveal(key):
        r=control(key)
        for _ in range(10):
            x,y=r["x"]+r["w"]/2,r["y"]+r["h"]/2
            if 0<=x<width and 0<=y<height: break
            page.mouse.move(width/2,height/2)
            page.mouse.wheel(0, max(-400,min(400,y-height/2)))
            page.wait_for_timeout(180)
            r=control(key)
        x,y=r["x"]+r["w"]/2,r["y"]+r["h"]/2
        assert 0<=x<width and 0<=y<height,(key,r)
        return r
    def tap(key, chart=False):
        r=reveal(key)
        x=r["x"]+r["w"]-12 if chart else r["x"]+r["w"]/2
        y=r["y"]+r["h"]/2
        assert 0<=x<width and 0<=y<height,(key,r)
        if width<1000: page.touchscreen.tap(x,y)
        else: page.mouse.click(x,y)
    def shot(name):
        f=OUT/f"{locale}-{width}x{height}-{len(case['frames']):02d}-{name}.png"
        assert not f.exists(),f
        if SLICE in ("gaps","accessibility","editor"):
            # Let a settled route paint; reject white or wrong-size evidence.
            page.evaluate("() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
            page.wait_for_timeout(400)
            data=page.screenshot(path=str(f),animations="disabled")
            with Image.open(io.BytesIO(data)) as im:
                assert im.size==(width,height) and any(a!=b for a,b in im.convert("RGB").getextrema()),name
        else:
            page.screenshot(path=str(f),animations="disabled")
        case["frames"].append({"file":f.name,"sha256":hashlib.sha256(f.read_bytes()).hexdigest()})
    try:
        page.goto(ORIGIN+"/",wait_until="domcontentloaded",timeout=60000)
        case["locale_preflight"]=page.evaluate("window.d5LocalePreflight")
        assert case["locale_preflight"]["language"]=={"fr":"fr-FR","ar":"ar-MA"}[locale],case["locale_preflight"]
        page.wait_for_function("typeof window.d5Mount==='function' || (window.d5IntlFailures || []).length > 0",timeout=60000)
        assert page.evaluate("typeof window.d5Mount==='function'"),page.evaluate("window.d5IntlFailures")
        case["checks"].append("BROWSER_BOOT_PASS")
        page.evaluate("args=>d5Mount(...args)",[locale=="ar",SLICE=="mixed",MMOL_REPORT,SLICE=="gaps"])
        if SLICE in ("accessibility","editor"):
            route_ready("addRoute")
            control("glucose-input")
            assert ui()["direction"]==("rtl" if locale=="ar" else "ltr")
            assert db()=={"rows":[],"pending":0}
            shot("empty-capture")
            def keyboard_to(key):
                history=[]
                for i in range(80):
                    s=ui()
                    focus=s.get("focusedKeys",[])
                    history.append(focus)
                    if key in focus or (key=="glucose-input" and s.get("capture-editable",{}).get("focused")):
                        case.setdefault("keyboard_paths",{})[key]=history
                        return
                    page.keyboard.press("Tab")
                    page.wait_for_timeout(80)
                raise AssertionError((key,history))
            # Start from the actual browser focus, no focus() or widget callbacks.
            keyboard_to("glucose-input")
            assert ui()["capture-editable"]["focused"]
            page.keyboard.insert_text("100")
            page.wait_for_function("JSON.parse(d5Ui())['glucose-input']?.text==='100'",timeout=15000)
            shot("keyboard-entry")
            keyboard_to("save-log-button")
            shot("keyboard-save-focus")
            page.keyboard.press("Enter")
            control("post-save-receipt")
            saved=db()
            assert saved["pending"]==0 and len(saved["rows"])==1,saved
            assert saved["rows"][0]["envelope"]["original_value"]=="100" and saved["rows"][0]["envelope"]["original_unit"]=="mg/dL",saved
            shot("receipt")
            case["checks"].append("KEYBOARD_CAPTURE_AND_SAVE_PASS")
            tap("post-save-view-journal")
            route_ready("journalRoute")
            control("journal-row-"+str(saved["rows"][0]["id"]))
            shot("journal")
            tap("journal-row-"+str(saved["rows"][0]["id"]))
            route_ready("editRoute",saved["rows"][0]["id"])
            keyboard_to("d5-correction-input")
            shot("correction-focus")
            case["checks"].append("KEYBOARD_EDIT_FOCUS_PASS")
            # Record rendered accessibility-tree metadata for manual audit;
            # do not label this a screen reader certification.
            case["accessibility_nodes"]=page.locator("flt-semantics").evaluate_all("""els=>els.map(e=>({
              role:e.getAttribute('role'),label:e.getAttribute('aria-label'),
              value:e.getAttribute('aria-valuetext'),tabindex:e.getAttribute('tabindex')
            })).filter(x=>x.role||x.label).slice(0,250)""")
            assert db()==saved
            if SLICE=="editor":
                observed=ui()
                field_box=observed["d5-correction-input"]
                save_box=observed["d5-correction-save"]
                delete_box=observed["d5-correction-delete"]
                assert field_box["label"]=={"fr":"Glycémie","ar":"سكر الدم"}[locale],field_box
                assert save_box["label"]=={"fr":"Sauvegarder","ar":"حفظ"}[locale],save_box
                assert field_box["w"]<=480.5 and field_box["x"]>=0 and field_box["x"]+field_box["w"]<=width+0.5,field_box
                assert save_box["h"]>=48 and delete_box["h"]>=48,(save_box,delete_box)
                case["editor_geometry"]={"field":field_box,"save":save_box,"delete":delete_box}
                field=page.locator("input:focus, textarea:focus")
                field.wait_for(state="attached",timeout=10000)
                assert field.count()==1
                field.fill("105")
                page.wait_for_function("JSON.parse(d5Ui())['d5-correction-input']?.text==='105'",timeout=15000)
                shot("editor-changed")
                tap("d5-correction-save")
                route_ready("journalRoute")
                committed=db()
                assert len(committed["rows"])==1 and committed["pending"]==0,committed
                changed=committed["rows"][0]
                assert changed["uuid"]!=saved["rows"][0]["uuid"] and changed["envelope"]["original_value"]=="105" and changed["envelope"]["original_unit"]=="mg/dL",committed
                case["correction_snapshot"]=committed
                shot("editor-saved")
                tap("journal-row-"+str(changed["id"]))
                route_ready("editRoute",changed["id"])
                tap("d5-correction-delete")
                route_ready("dialogRoute")
                shot("editor-delete-confirmation")
                tap("dialog-cancel")
                route_ready("editRoute",changed["id"])
                assert db()==committed
                tap("d5-correction-delete")
                route_ready("dialogRoute")
                tap("dialog-confirm")
                route_ready("journalRoute")
                assert db()=={"rows":[],"pending":0}
                case["checks"].append("EDITOR_LABEL_GEOMETRY_CORRECTION_DELETE_PASS")
            assert not blocked and not errors and not ui()["errors"],(blocked,errors,ui()["errors"])
            case["status"]="PASS"
            return
        if SLICE=="gaps":
            route_ready("addRoute")
            control("glucose-input")
            assert ui()["direction"]==("rtl" if locale=="ar" else "ltr")
            baseline=db()
            assert baseline["pending"]==0 and len(baseline["rows"])==2,baseline
            shot("01-empty-capture")
            def fill_field(key, editable, text):
                tap(key)
                page.wait_for_function("key=>JSON.parse(d5Ui())[key]?.focused===true",arg=editable,timeout=15000)
                field=page.locator("input:focus, textarea:focus")
                field.wait_for(state="attached",timeout=10000)
                assert field.count()==1
                field.fill(text)
                page.wait_for_function("([key,text])=>JSON.parse(d5Ui())[key]?.text===text",arg=[key,text],timeout=15000)
            def save_enabled(expected):
                page.wait_for_function("expected=>JSON.parse(d5Ui())['save-log-button']?.enabled===expected",arg=expected,timeout=15000)
            for value in ("29","601"):
                fill_field("glucose-input","capture-editable",value)
                save_enabled(False)
                assert db()==baseline
            for value,dialog in (("30","level2-low-dialog"),("54","level1-low-dialog")):
                fill_field("glucose-input","capture-editable",value)
                save_enabled(True)
                tap("save-log-button")
                route_ready("dialogRoute")
                control(dialog)
                shot("02-low-"+value)
                tap("dialog-cancel")
                route_ready("addRoute")
                save_enabled(True)
                assert db()==baseline
            fill_field("glucose-input","capture-editable","600")
            save_enabled(True)
            assert db()==baseline
            case["checks"].append("BOUNDARY_DISABLED_AND_LOW_CANCEL_PASS")
            fill_field("glucose-input","capture-editable","100")
            save_enabled(True)
            tap("save-log-button")
            control("post-save-receipt")
            saved=db()
            assert len(saved["rows"])==3 and saved["pending"]==0,saved
            assert all(r in saved["rows"] for r in baseline["rows"]),saved
            fresh=next(r for r in saved["rows"] if r not in baseline["rows"])
            assert fresh["envelope"]["original_value"]=="100" and fresh["envelope"]["original_unit"]=="mg/dL",fresh
            tap("post-save-view-journal")
            route_ready("journalRoute")
            id12=next(r["id"] for r in baseline["rows"] if r["envelope"]["original_value"]=="110")
            id40=next(r["id"] for r in baseline["rows"] if r["envelope"]["original_value"]=="120")
            def check_range(days,expected):
                keys=["journal-row-"+str(i) for i in expected]
                page.wait_for_function("""([days,keys])=>{
                  const s=JSON.parse(d5Ui());
                  const present=Object.keys(s).filter(k=>k.startsWith('journal-row-'));
                  return s['journal-range-'+days]?.selected===true &&
                    present.length===keys.length && keys.every(k=>present.includes(k));
                }""",arg=[days,keys],timeout=30000)
                shot("03-range-"+str(days))
            for days,expected in ((7,[fresh["id"]]),(30,[fresh["id"],id12]),(0,[fresh["id"],id12,id40]),(7,[fresh["id"]])):
                tap("journal-range-"+str(days))
                check_range(days,expected)
            case["checks"].append("JOURNAL_TEMPORAL_FILTER_PASS")
            tap("journal-row-"+str(fresh["id"]))
            route_ready("editRoute",fresh["id"])
            page.wait_for_function("JSON.parse(d5Ui())['d5-correction-input']?.text==='100'",timeout=15000)
            tap("d5-correction-save")
            route_ready("journalRoute")
            assert db()==saved
            case["checks"].append("UNCHANGED_EDIT_UUID_PASS")
            assert not blocked and not errors and not ui()["errors"],(blocked,errors,ui()["errors"])
            case["status"]="PASS"
            return
        if SLICE=="mixed":
            page.wait_for_function("""()=>{
              const s=JSON.parse(d5Ui());
              return s.plotData && s.plotData.exact===false &&
                s.kpiTexts.includes('103 mg/dL');
            }""",timeout=30000)
            legacy=db()
            assert len(legacy["rows"])==1 and legacy["rows"][0]["status"]=="synced" and legacy["pending"]==0,legacy
            reveal("trend-plot")
            shot("00-legacy-plot")
            case["checks"].append("LEGACY_ONLY_PLOT_KPI_PASS")
            tap("fixture-add")
        control("glucose-input")
        assert ui()["direction"]==("rtl" if locale=="ar" else "ltr")
        if SLICE!="mixed":
            assert db()=={"rows":[],"pending":0}
        else:
            assert db()==legacy
        shot("01-before")
        tap("glucose-half-dial-unit-toggle")
        tap("glucose-input")
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.insert_text("7,83")
        page.wait_for_function("JSON.parse(d5Ui())['glucose-input'].text==='7,83'",timeout=15000)
        tap("glucose-half-dial-unit-toggle")
        page.wait_for_function("JSON.parse(d5Ui())['glucose-input'].text==='141'",timeout=15000)
        tap("glucose-half-dial-unit-toggle")
        page.wait_for_function("JSON.parse(d5Ui())['glucose-input'].text==='7.8'",timeout=15000)
        shot("02-input")
        tap("save-log-button")
        control("post-save-receipt")
        actual=db()
        assert actual["pending"]==0 and len(actual["rows"])==(2 if SLICE=="mixed" else 1),actual
        row=next(r for r in actual["rows"] if r["status"]=="d5_candidate_local")
        assert row["status"]=="d5_candidate_local" and row["envelope"]["original_value"]=="7.83" and row["envelope"]["original_unit"]=="mmol/L",row
        shot("03-receipt")
        case["checks"].append("CAPTURE_SOURCE_AND_UNIT_PASS")
        if SLICE=="mixed":
            assert legacy["rows"][0] in actual["rows"]
            tap("post-save-done")
            page.wait_for_function("""()=>{
              const s=JSON.parse(d5Ui());
              return s['d5-trend-exact-average']?.text==='—' &&
                s.plotData==null && s.kpiTexts.includes('— mg/dL');
            }""",timeout=30000)
            case["mixed_dashboard"]=ui()
            reveal("d5-trend-exact-average")
            shot("07-mixed-dashboard")
            case["checks"].append("MIXED_GRAPH_KPI_FAIL_CLOSED_PASS")
            tap("fixture-reports")
            page.wait_for_function("""()=>{
              const t=JSON.parse(d5Ui()).reportTexts;
              return t.includes('— mg/dL') && t.includes('141');
            }""",timeout=30000)
            case["mixed_report"]=ui()["reportTexts"]
            shot("08-mixed-report")
            assert db()==actual,(db(),actual)
            assert not blocked and not errors and not ui()["errors"],(blocked,errors,ui()["errors"])
            case["checks"].append("MIXED_REPORT_FAIL_CLOSED_PASS")
            case["status"]="PASS"
            return
        if SLICE=="consumers":
            # Use the real receipt action and a new AddLogScreen. Do not
            # repeat correction/delete already qualified at d223d101.
            tap("post-save-done")
            control("fixture-add")
            tap("fixture-add")
            control("glucose-input")
            page.wait_for_timeout(350)
            tap("glucose-input")
            page.wait_for_function("JSON.parse(d5Ui())['capture-editable']?.focused===true",timeout=15000)
            field=page.locator("input:focus, textarea:focus")
            field.wait_for(state="attached",timeout=10000)
            assert field.count()==1
            field.fill("100")
            page.wait_for_function("JSON.parse(d5Ui())['glucose-input']?.text==='100'",timeout=15000)
            tap("save-log-button")
            control("post-save-receipt")
            actual=db()
            assert actual["pending"]==0 and len(actual["rows"])==2,actual
            expected_units={("7.83","mmol/L"),("100","mg/dL")}
            assert {(r["envelope"]["original_value"],r["envelope"]["original_unit"]) for r in actual["rows"]}==expected_units,actual
            ids={r["id"]:r["envelope"]["original_unit"] for r in actual["rows"]}
            case["checks"].append("TWO_REAL_CAPTURES_PASS")
            tap("post-save-done")
            def check_plot(unit,avg,index):
                page.wait_for_function("""([unit,avg,index])=>{
                  const s=JSON.parse(d5Ui()), p=s.plotData;
                  return p && p.unit===unit && s.rangeIndex===index &&
                    s['d5-trend-exact-average']?.text===avg &&
                    s.kpiTexts.includes(avg+' '+unit);
                }""",arg=[unit,avg,index],timeout=30000)
                observed=ui()
                plot=observed["plotData"]
                assert plot["exact"] and plot["low"] is None and plot["high"] is None,plot
                assert set(plot["ids"])==set(ids) and set(plot["canonical"])=={"141.0620697","100"},plot
                assert plot["daily"]==(index!=0),plot
                assert "—" in observed["kpiTexts"],observed["kpiTexts"]
                case.setdefault("plot_observations",[]).append({"unit":unit,"average":avg,"range":index,"plot":plot,"kpi":observed["kpiTexts"]})
            check_plot("mg/dL","121",1)
            reveal("trend-plot")
            shot("07-daily-mg")
            for index in (0,2,3,1):
                tap("trend-range-"+str(index))
                check_plot("mg/dL","121",index)
            case["checks"].append("GRAPH_RANGES_AND_KPI_MG_PASS")
            tap("fixture-unit")
            check_plot("mmol/L","6.7",1)
            tap("trend-range-0")
            check_plot("mmol/L","6.7",0)
            tap("trend-plot",chart=True)
            page.wait_for_function("JSON.parse(d5Ui())['trend-selection']!=null",timeout=15000)
            selected=ui()
            assert selected["selectedId"] in ids and selected["selectedUnit"]=="mmol/L",selected
            expected="7.8" if ids[selected["selectedId"]]=="mmol/L" else "5.6"
            assert expected in selected["selectionTexts"] and "mmol/L" in selected["selectionTexts"],selected["selectionTexts"]
            case["selection"]={"id":selected["selectedId"],"expected":expected,"texts":selected["selectionTexts"]}
            reveal("trend-selection")
            shot("08-selected-mmol")
            case["checks"].append("GRAPH_EXACT_SELECTION_MMOl_PASS")
            tap("fixture-reports")
            report_average,report_latest=("6.7 mmol/L","5.6") if MMOL_REPORT else ("121 mg/dL","100")
            def check_report(period):
                page.wait_for_function("""([avg,latest,period])=>{
                  const s=JSON.parse(d5Ui()),t=s.reportTexts;
                  return t.includes(avg) && t.includes(latest) &&
                    s.reportPeriod===period;
                }""",arg=[report_average,report_latest,period],timeout=30000)
            check_report(21)
            case["report_texts"]=ui()["reportTexts"]
            shot("09-report-summary")
            reveal("report-latest")
            shot("10-report-latest")
            for period in (7,90,21):
                tap("report-period-"+str(period))
                check_report(period)
            case["checks"].append("REPORT_AVERAGE_LATEST_PERIODS_PASS")
            assert db()==actual,(db(),actual)
            assert not blocked and not errors and not ui()["errors"],(blocked,errors,ui()["errors"])
            case["status"]="PASS"
            return
        tap("post-save-view-journal")
        route_ready("journalRoute")
        page.wait_for_function("JSON.parse(d5Ui()).texts.some(t=>t.includes('141'))",timeout=15000)
        shot("04-journal")
        case["checks"].append("JOURNAL_DISPLAY_PASS")
        # Journal row tap, real edit UI, no programmatic mutation.
        tap("journal-row-"+str(row["id"]))
        route_ready("editRoute",row["id"])
        control("d5-correction-input")
        # A browser context may mount a TextField before the route transition
        # ends. Wait for stable layout and the actual focused editable.
        page.wait_for_function("""async () => {
          const before=JSON.parse(d5Ui())['d5-correction-input'];
          if(!before) return false;
          await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
          const after=JSON.parse(d5Ui())['d5-correction-input'];
          return after && ['x','y','w','h'].every(k=>Math.abs(before[k]-after[k])<0.1);
        }""",timeout=15000)
        page.wait_for_timeout(350)
        tap("d5-correction-input")
        page.wait_for_function("JSON.parse(d5Ui())['correction-editable']?.focused===true",timeout=15000)
        case["correction_focus_before"]=ui()["correction-editable"]
        # Drive the real browser text input, not Dart callbacks or DB.
        # Playwright fill models replacement by an input method (IME);
        # no Ctrl+A/Backspace timing assumption on any viewport.
        field=page.locator("input:focus, textarea:focus")
        field.wait_for(state="attached",timeout=10000)
        assert field.count()==1
        field.fill("")
        page.wait_for_function("JSON.parse(d5Ui())['d5-correction-input']?.text===''",timeout=15000)
        field.fill("8.2")
        case["correction_input_mode"]="focused_browser_input_fill"
        # Do not save unless the real Flutter text controller has received
        # the intended input. A touch/keyboard race is not a storage error.
        page.wait_for_function("JSON.parse(d5Ui())['d5-correction-input']?.text==='8.2'",timeout=15000)
        case["correction_input"]=ui()["d5-correction-input"]["text"]
        tap("d5-correction-save")
        # The actual edit route leaves only after replace has finished.
        # Observe once after navigation, without polling for a desired value.
        route_ready("journalRoute")
        committed=db()
        case["correction_snapshot"]=committed
        assert len(committed["rows"])==1 and committed["pending"]==0,committed
        changed=committed["rows"][0]
        case["correction_readback"]={"original_value":changed["envelope"]["original_value"],"original_unit":changed["envelope"]["original_unit"]}
        assert changed["uuid"]!=row["uuid"] and changed["envelope"]["original_value"]=="8.2" and changed["envelope"]["original_unit"]=="mmol/L",committed
        shot("05-corrected")
        case["checks"].append("CORRECTION_NEW_UUID_PASS")
        tap("journal-row-"+str(changed["id"]))
        route_ready("editRoute",changed["id"])
        tap("d5-correction-delete")
        route_ready("dialogRoute")
        tap("dialog-cancel")
        route_ready("editRoute",changed["id"])
        assert db()==committed,(db(),committed)
        tap("d5-correction-delete")
        route_ready("dialogRoute")
        tap("dialog-confirm")
        route_ready("journalRoute")
        deleted=db()
        case["delete_snapshot"]=deleted
        assert deleted=={"rows":[],"pending":0},deleted
        shot("06-deleted")
        case["checks"].append("DELETE_CANCEL_CONFIRM_PASS")
        assert not blocked and not errors and not ui()["errors"],(blocked,errors,ui()["errors"])
        case["status"]="PASS"
    except Exception:
        case["status"]="FAIL"
        case["error"]=traceback.format_exc()
        try: shot("failure")
        except Exception: pass
    finally:
        case["blocked"]=blocked
        case["page_errors"]=errors
        case["console_errors"]=console_errors[:30]
        try:
            case["intl_failures"]=page.evaluate("window.d5IntlFailures || []")
            last_ui=ui()
            case["last_editable"]=last_ui.get("correction-editable")
            case["last_routes"]={k:last_ui.get(k) for k in ("journalRoute","editRoute","dialogRoute")}
            case["last_snapshot"]=db()
            case["active_dom"]=page.evaluate("""() => {
              const e=document.activeElement;
              return e ? {tag:e.tagName,type:e.getAttribute('type'),
                value:('value' in e)?e.value:null} : null;
            }""")
        except Exception as error:
            case["diagnostic_error"]=str(error)
        ctx.close()

with sync_playwright() as p:
    # WebKit web processes must not be shared across independent cases.
    # No retry, no skipped assertion: a crash remains a failed case.
    browser=p.chromium.launch() if ENGINE=="chromium" else None
    def run_case(lang,w,h):
        if browser is not None:
            exercise(browser,lang,w,h)
        else:
            isolated=p.webkit.launch()
            try:
                exercise(isolated,lang,w,h)
            finally:
                isolated.close()
    try:
        # Mobile first: avoid repeating a shared bootstrap failure.
        for lang in ("fr","ar"):
            run_case(lang,390,844)
        if all("BROWSER_BOOT_PASS" in case["checks"] for case in cases):
            for lang in ("fr","ar"):
                for w,h in ((768,1024),(1280,900)):
                    run_case(lang,w,h)
        else:
            for lang in ("fr","ar"):
                for w,h in ((768,1024),(1280,900)):
                    cases.append({"locale":lang,"viewport":[w,h],"head":HEAD,
                        "checks":[],"frames":[],"status":"NOT_RUN",
                        "reason":"Mobile bootstrap gate not met"})
    finally:
        if browser is not None:
            browser.close()
# Validate each final on-disk frame, not only bytes at capture time.
for c in cases:
    seen=set()
    for f in c["frames"]:
        assert f["file"] not in seen,f
        seen.add(f["file"])
        assert hashlib.sha256((OUT/f["file"]).read_bytes()).hexdigest()==f["sha256"],f
(OUT/"report.json").write_text(json.dumps({"head":HEAD,"engine":ENGINE,"scope":SLICE+" synthetic real Web slice only","cases":cases},indent=2),encoding="utf-8")
assert len(cases)==6 and all(c["status"]=="PASS" and not c.get("page_crashed",False) for c in cases),json.dumps(cases,ensure_ascii=False)
print("D5_14_"+ENGINE.upper()+"_"+SLICE.upper()+"_WEB_SLICE_PASS 6/6 (not full FUE)")
