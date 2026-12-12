"""D22 ergonomics: local synthetic full AddLogScreen, exact paired builds."""
import hashlib
import json
import math
import os
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright
from d4_ac_browser_probe import serve

ENGINE = os.environ["D4_ENGINE"]
SHA = os.environ["EXPECTED_SHA"]
BASE = "17ce5ba5af2c1b08d7d2001ec863ea63de443169"
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d22-erg-proof"
PROOF.mkdir(exist_ok=True)
reports = []

def exercise(browser, origin, variant, lang, w, h, large):
    ctx = browser.new_context(viewport={"width":w,"height":h},
                              device_scale_factor=1, has_touch=w<1000,
                              locale=lang, service_workers="block")
    blocked, errors, downloads = [], [], []
    def guard(route):
        u = route.request.url
        if (u.startswith(origin+"/") and route.request.method=="GET") or u.startswith(("blob:","data:")):
            route.continue_()
        else:
            blocked.append(u.split("?",1)[0])
            route.abort()
    ctx.route("**/*", guard)
    page = ctx.new_page()
    page.on("pageerror", lambda _: errors.append("pageerror"))
    page.on("download", lambda _: downloads.append("download"))
    record = {"case":f"{ENGINE}-{variant}-{lang}-{w}x{h}-{int(large)+1}",
              "source": SHA if variant=="after" else BASE,
              "variant":variant,"locale":lang,"viewport":[w,h],
              "frames":[],"verdict":"FAIL"}
    reports.append(record)
    def ui(): return page.evaluate("JSON.parse(d4Ui())")
    def rect(key):
        page.wait_for_function("(k)=>!!JSON.parse(d4Ui())[k]", arg=key, timeout=15000)
        return ui()[key]
    def visible(key):
        for _ in range(12):
            r = rect(key)
            view = ui().get("scrollViewport", {"x":0,"y":0,"w":w,"h":h})
            top=max(0,view["y"]); bottom=min(h,view["y"]+view["h"])
            cy=r["y"]+r["h"]/2
            if top+3<=cy<=bottom-3: return r
            page.mouse.move(view["x"]+view["w"]/2,(top+bottom)/2)
            page.mouse.wheel(0,max(-300,min(300,cy-(top+bottom)/2)))
            page.wait_for_timeout(200)
        raise AssertionError(("control not visible",key))
    def tap(key):
        r=visible(key)
        x,y=r["x"]+r["w"]/2,r["y"]+r["h"]/2
        if w<1000: page.touchscreen.tap(x,y)
        else: page.mouse.click(x,y)
        page.wait_for_timeout(120)
    def read(): return rect("glucose-input")["text"]
    def wait_text(value):
        page.wait_for_function("(v)=>JSON.parse(d4Ui())['glucose-input']?.text===v",arg=value,timeout=10000)
    def shot(stage):
        f=PROOF/(record["case"]+"-"+stage+".png")
        page.screenshot(path=str(f),animations="disabled")
        with Image.open(f) as im: assert im.size==(w,h)
        record["frames"].append({"file":f.name,"sha256":hashlib.sha256(f.read_bytes()).hexdigest(),"size":[w,h]})
    try:
        page.goto(origin,wait_until="load")
        page.wait_for_function("typeof d4Mount==='function'")
        page.evaluate("([ar,large])=>d4Mount(ar,false,large,false)",[lang=="ar",large])
        tap("glucose-input")
        for digit in "126":
            page.keyboard.press(digit)
            page.wait_for_timeout(160)
        wait_text("126")
        shot("entry")
        if variant=="after":
            plus,minus="glucose-half-dial-plus","glucose-half-dial-minus"
            field=rect("glucose-input")
            arc=rect("glucose-half-dial-arc")
            low=rect("glucose-half-dial-low-guide")
            high=rect("glucose-half-dial-high-guide")
            center=arc["x"]+arc["w"]/2
            assert low["text"]=="70 mg/dL" and high["text"]=="180 mg/dL", (low,high)
            assert low["x"]+low["w"]<=center<=high["x"], ("guides reversed or overlap",low,high,arc)
            record["guideOrder"]={"low":low,"high":high,"centerX":center}
            assert field["y"]+field["h"]<=arc["y"], "value overlaps arc"
            for k in (plus,minus):
                r=rect(k)
                assert r["w"]>=48 and r["h"]>=48
                assert r["y"]+r["h"]<=arc["y"]
            tap(plus); wait_text("127")
            tap(minus); wait_text("126")
            shot("adjusted")
            # Existing unit toggle and both adjustments must stay coherent.
            tap("glucose-half-dial-unit-toggle"); wait_text("7.0")
            tap(plus); wait_text("7.1")
            tap(minus); wait_text("7.0")
            tap("glucose-half-dial-unit-toggle"); wait_text("126")
            record["unitRoundTrip"]="PASS"
            # Pointer drag on the ring; CDP touch on Chromium mobile, mouse
            # pointer on WebKit (not a claim of physical iPhone touch).
            arc=visible("glucose-half-dial-arc")
            cx=arc["x"]+arc["w"]/2; cy=arc["y"]+arc["h"]-18
            radius=min(arc["w"]/2-30,arc["h"]-35)
            points=[(cx+radius*math.cos(math.pi+f*math.pi),cy+radius*math.sin(math.pi+f*math.pi)) for f in (.37,.43,.49,.55,.61,.67)]
            assert all(0<x<w and 0<y<h for x,y in points)
            if ENGINE=="chromium" and w<1000:
                cdp=ctx.new_cdp_session(page)
                for i,(x,y) in enumerate(points):
                    cdp.send("Input.dispatchTouchEvent",{"type":"touchStart" if i==0 else "touchMove","touchPoints":[{"x":x,"y":y}]})
                    page.wait_for_timeout(35)
                cdp.send("Input.dispatchTouchEvent",{"type":"touchEnd","touchPoints":[]})
                record["gesture"]="cdp-touch"
            else:
                page.mouse.move(*points[0]);page.mouse.down()
                for point in points[1:]: page.mouse.move(*point,steps=4)
                page.mouse.up()
                record["gesture"]="mouse-pointer"
            page.wait_for_timeout(250)
            assert 145<=float(read())<=160,read()
            shot("drag")
            record["selected"]=read()
        else:
            assert "glucose-half-dial-plus" not in ui() and "glucose-half-dial-minus" not in ui()
        db=page.evaluate("d4Read().then(JSON.parse)")
        assert db["a"]["calls"]==0 and db["a"]["rows"]==[] and db["b"]["rows"]==[]
        assert not blocked and not errors and not downloads and not ui()["errors"]
        record["verdict"]="PASS" if variant=="after" else "OBSERVED"
    finally:
        record.update(blocked=blocked,pageErrors=errors,downloads=downloads)
        (PROOF/"matrix.json").write_text(json.dumps(reports,ensure_ascii=False,indent=2))
        ctx.close()

def main():
    cases=[(lang,w,h,large) for lang in ("fr","ar") for w,h in ((390,844),(768,1024),(1280,900)) for large in (False,True)]
    with sync_playwright() as pw:
        browser=getattr(pw,ENGINE).launch()
        try:
            for variant in ("before","after"):
                with serve(Path(os.environ["D22_"+variant.upper()+"_WEB"])) as origin:
                    for case in cases:
                        exercise(browser,origin,variant,*case)
        finally: browser.close()
    assert len(reports)==24 and all(r["verdict"]==("PASS" if r["variant"]=="after" else "OBSERVED") for r in reports)
    print("D22_ERG_PASS",ENGINE,SHA,"12/12 after, 12/12 before observations")
if __name__=="__main__":
    main()
