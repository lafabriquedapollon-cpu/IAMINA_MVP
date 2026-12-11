"""Initial D5-14 actual browser slice. Synthetic debug memory only.
No API/network writes or direct widget callbacks. Read-only UI/DB probes.
Not full FUE: fixture routing is not product admission or persistence.
"""
import hashlib
import json
import os
from pathlib import Path
import traceback

from playwright.sync_api import sync_playwright

ORIGIN = "http://127.0.0.1:7385"
OUT = Path(os.environ["RUNNER_TEMP"]) / "d5-14-web-proof"
OUT.mkdir(exist_ok=True)
HEAD = os.environ["GITHUB_SHA"]
cases = []

def exercise(browser, locale, width, height):
    case = {"locale":locale,"viewport":[width,height],"head":HEAD,"checks":[],"frames":[]}
    cases.append(case)
    ctx = browser.new_context(viewport={"width":width,"height":height},
        device_scale_factor=1,has_touch=width<1000,service_workers="block")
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
    page.on("pageerror",lambda error:errors.append(str(error)))
    def ui():
        return page.evaluate("JSON.parse(d5Ui())")
    def db():
        return page.evaluate("d5Read().then(JSON.parse)")
    def control(key):
        page.wait_for_function("key=>{const r=JSON.parse(d5Ui())[key];return r&&r.w>0&&r.h>0}",arg=key,timeout=30000)
        return ui()[key]
    def tap(key):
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
        if width<1000: page.touchscreen.tap(x,y)
        else: page.mouse.click(x,y)
    def shot(name):
        f=OUT/f"{locale}-{width}x{height}-{name}.png"
        page.screenshot(path=str(f),animations="disabled")
        case["frames"].append({"file":f.name,"sha256":hashlib.sha256(f.read_bytes()).hexdigest()})
    try:
        page.goto(ORIGIN+"/",wait_until="domcontentloaded",timeout=60000)
        page.wait_for_function("typeof window.d5Mount==='function'",timeout=60000)
        page.evaluate("ar=>d5Mount(ar)",locale=="ar")
        control("glucose-input")
        assert ui()["direction"]==("rtl" if locale=="ar" else "ltr")
        assert db()=={"rows":[],"pending":0}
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
        assert actual["pending"]==0 and len(actual["rows"])==1,actual
        row=actual["rows"][0]
        assert row["status"]=="d5_candidate_local" and row["envelope"]["original_value"]=="7.83" and row["envelope"]["original_unit"]=="mmol/L",row
        shot("03-receipt")
        case["checks"].append("CAPTURE_SOURCE_AND_UNIT_PASS")
        tap("post-save-view-journal")
        page.wait_for_function("JSON.parse(d5Ui()).texts.some(t=>t.includes('141'))",timeout=15000)
        shot("04-journal")
        case["checks"].append("JOURNAL_DISPLAY_PASS")
        # Journal row tap, real edit UI, no programmatic mutation.
        tap("journal-row-"+str(row["id"]))
        control("d5-correction-input")
        tap("d5-correction-input")
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.insert_text("8.2")
        tap("d5-correction-save")
        page.wait_for_function("d5Read().then(JSON.parse).then(s=>s.rows.length===1&&s.rows[0].uuid!=="+json.dumps(row["uuid"])+")",timeout=15000)
        changed=db()["rows"][0]
        assert changed["envelope"]["original_value"]=="8.2" and changed["envelope"]["original_unit"]=="mmol/L"
        assert db()["pending"]==0
        shot("05-corrected")
        case["checks"].append("CORRECTION_NEW_UUID_PASS")
        tap("journal-row-"+str(changed["id"]))
        tap("d5-correction-delete")
        tap("dialog-cancel")
        assert db()["rows"][0]["uuid"]==changed["uuid"]
        tap("d5-correction-delete")
        tap("dialog-confirm")
        page.wait_for_function("d5Read().then(JSON.parse).then(s=>s.rows.length===0)",timeout=15000)
        assert db()["pending"]==0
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
        ctx.close()

with sync_playwright() as p:
    browser=p.chromium.launch()
    for lang in ("fr","ar"):
        for w,h in ((390,844),(768,1024),(1280,900)):
            exercise(browser,lang,w,h)
    browser.close()
(OUT/"report.json").write_text(json.dumps({"head":HEAD,"scope":"initial synthetic real Web slice only","cases":cases},indent=2),encoding="utf-8")
assert len(cases)==6 and all(c["status"]=="PASS" for c in cases),json.dumps(cases,ensure_ascii=False)
print("D5_14_INITIAL_WEB_SLICE_PASS 6/6 (not full FUE)")
