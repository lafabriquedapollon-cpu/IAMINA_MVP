"""Actual Settings candidate, synthetic read-only browser exploration."""
import hashlib
import http.server
import json
import os
from pathlib import Path
import threading
from functools import partial
from PIL import Image
from playwright.sync_api import sync_playwright

ENGINE = os.environ["D7_ENGINE"]
SOURCE = os.environ["EXPECTED_SHA"]
BASELINE = SOURCE
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d7-after-proof"
PROOF.mkdir(parents=True, exist_ok=True)
VIEWPORTS = [(390,844),(430,932),(768,1024),(1280,900)]
SECTIONS = ["profile-medical-section", "profile-iamina-section",
            "profile-data-section", "profile-privacy-section",
            "profile-notifications-section", "profile-account-section"]

def exercise(browser, origin, locale, w, h):
    result = dict(engine=ENGINE, source=SOURCE, productBaseline=BASELINE,
                  locale=locale, viewport=[w,h], frames=[])
    label = f"{ENGINE}-{locale}-{w}x{h}"
    ctx = browser.new_context(viewport={"width":w,"height":h},
                              device_scale_factor=1, has_touch=w<700,
                              locale=locale, service_workers="block")
    blocked, errors = [], []
    def guard(route):
        url = route.request.url
        if (url.startswith(origin + "/") and
            not url.startswith(origin + "/forbidden-api") and
            route.request.method == "GET") or url.startswith(("blob:","data:")):
            route.continue_()
        else:
            blocked.append(url.split("?")[0])
            route.abort()
    ctx.route("**/*", guard)
    page = ctx.new_page()
    page.on("pageerror", lambda err: errors.append(str(err)))
    stage = "boot"
    def ui():
        return page.evaluate("JSON.parse(d7Ui())")
    def shot(name):
        p = PROOF / f"{label}-{name}.png"
        page.screenshot(path=str(p), animations="disabled", timeout=15000)
        with Image.open(p) as image:
            assert image.size == (w,h)
            assert len(image.convert("RGB").getcolors(w*h) or []) > 50
        result["frames"].append({"file":p.name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()})
    def header(section):
        key = section + "-header"
        page.wait_for_function("key => Boolean(JSON.parse(d7Ui())[key])",arg=key,timeout=15000)
        for _ in range(30):
            state=ui()
            r=state[key]
            viewport=state["scrollViewport"]
            left=max(0,viewport["x"])
            top=max(0,viewport["y"])
            right=min(w,viewport["x"]+viewport["w"])
            bottom=min(h,viewport["y"]+viewport["h"])
            assert right>left and bottom>top, viewport
            x,y=r["x"]+r["w"]/2,r["y"]+r["h"]/2
            if left+1 <= x <= right-1 and top+1 <= y <= bottom-1:
                return r
            cx,cy=(left+right)/2,(top+bottom)/2
            page.mouse.move(cx,cy)
            page.mouse.wheel(0, max(-400,min(400,y-cy)))
            page.wait_for_timeout(160)
        raise AssertionError(f"header not reachable {key}: {ui()[key]}")
    def toggle(section):
        r=header(section)
        x,y=r["x"]+r["w"]/2,r["y"]+r["h"]/2
        old=ui()[section]["h"]
        if w<700:
            page.touchscreen.tap(x,y)
        else:
            page.mouse.click(x,y)
        page.wait_for_function("([key, old]) => Math.abs(JSON.parse(d7Ui())[key].h-old)>20",
                               arg=[section,old],timeout=5000)
        page.wait_for_timeout(400)
    try:
        page.goto(origin,wait_until="load")
        page.wait_for_function("typeof d7Mount === 'function'",timeout=60000)
        page.evaluate("ar => d7Mount(ar)", locale=="ar")
        page.wait_for_function("""() => {
          const u=JSON.parse(d7Ui());
          return u['profile-account-section-header'] && !u['profile-first-use'];
        }""",timeout=20000)
        page.wait_for_timeout(450)
        initial=ui()
        assert initial["direction"] == ("rtl" if locale=="ar" else "ltr")
        assert "profile-ramadan-section" not in initial
        assert all(section in initial for section in SECTIONS)
        for section in SECTIONS:
            assert initial[section]["h"] <= initial[section+"-header"]["h"]+15, (section,initial)
        assert [initial[section]["y"] for section in SECTIONS] == sorted(initial[section]["y"] for section in SECTIONS)
        before=page.evaluate("d7Read().then(JSON.parse)")
        assert len(before["rows"])==1 and before["logs"]==0
        result["initial"]=initial
        shot("initial")
        for section in SECTIONS:
            stage=section
            header(section)
            collapsed=ui()[section]["h"] <= ui()[section+"-header"]["h"]+15
            if collapsed:
                toggle(section)
            header(section)
            shot(section+"-expanded")
            toggle(section)
        assert page.evaluate("d7Read().then(JSON.parse)")==before
        assert not blocked and not errors and not ui()["errors"], (blocked,errors,ui()["errors"])
        result["result"]="PASS"
    except Exception as err:
        result.update(result="FAIL", stage=stage, error=repr(err), blocked=blocked,pageErrors=errors)
        try:
            page.screenshot(path=str(PROOF/f"{label}-failure.png"),timeout=5000)
            result["ui"]=ui()
        except Exception:
            pass
    finally:
        ctx.close()
    return result

def main():
    results=[]
    handler=partial(http.server.SimpleHTTPRequestHandler,directory=os.environ["D7_WEB"])
    with http.server.ThreadingHTTPServer(("127.0.0.1",0),handler) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            origin=f"http://127.0.0.1:{server.server_port}"
            with sync_playwright() as pw:
                browser=pw.chromium.launch() if ENGINE=="chromium" else pw.webkit.launch()
                try:
                    for w,h in VIEWPORTS:
                        for locale in ("fr","ar"):
                            r=exercise(browser,origin,locale,w,h)
                            results.append(r)
                            print(r["viewport"],locale,r["result"],r.get("error",""),flush=True)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            thread.join()
    (PROOF/"report.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
    assert len(results)==8 and all(r["result"]=="PASS" for r in results)
    print(f"D7_AFTER_PASS source={SOURCE} product={BASELINE} engine={ENGINE} cases=8/8")

if __name__=="__main__":
    main()
