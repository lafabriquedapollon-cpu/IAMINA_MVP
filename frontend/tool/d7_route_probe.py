"""Real product router and shell, synthetic auth only; text scale 100/200%."""
import hashlib
import base64
import tempfile
import traceback
import http.server
import json
import os
import re
from pathlib import Path
import threading
from functools import partial
from PIL import Image
from playwright.sync_api import sync_playwright

ENGINE = os.environ["D7_ENGINE"]
SOURCE = os.environ["EXPECTED_SHA"]
BASELINE = SOURCE
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d7-route-proof"
PROOF.mkdir(parents=True, exist_ok=True)
VIEWPORTS = [(390,844),(430,932),(768,1024),(1280,900)]
SECTIONS = ["profile-medical-section", "profile-iamina-section",
            "profile-data-section", "profile-privacy-section",
            "profile-notifications-section", "profile-account-section"]

def exercise(browser, origin, locale, w, h, large, zoom_context=None):
    result = dict(engine=ENGINE, source=SOURCE, productBaseline=BASELINE,
                  locale=locale, viewport=[w,h], textScale=2 if large else 1, frames=[])
    zoom = zoom_context is not None
    case_id = f"{ENGINE}-{locale}-native-zoom" if zoom else f"{ENGINE}-{locale}-{w}x{h}-scale{2 if large else 1}"
    result["caseId"] = case_id
    folder = PROOF / "zoom" if zoom else PROOF
    folder.mkdir(exist_ok=True)
    ctx = zoom_context if zoom else browser.new_context(viewport={"width":w,"height":h},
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
    downloads=[]
    page.on("download",lambda d:downloads.append(d.suggested_filename))
    if zoom:
        page.add_init_script("""(() => {
          if (location.origin === '"""+origin+"""' && 'serviceWorker' in navigator) {
            Object.defineProperty(navigator.serviceWorker, 'register', {
              value: () => Promise.reject(new Error('D7 isolated fixture: worker disabled'))
            });
          }
        })();""")
    page.on("pageerror", lambda err: errors.append(str(err)))
    cdp=ctx.new_cdp_session(page) if zoom else None
    def metrics():return page.evaluate("()=>({width:innerWidth,height:innerHeight,dpr:devicePixelRatio})")
    stage = "boot"
    def ui():
        return page.evaluate("JSON.parse(d7Ui())")
    def shot(name):
        p = folder / f"{case_id}-{name}.png"
        assert re.fullmatch(r"[a-z0-9-]+\.png", p.name), p.name
        assert not p.exists(), f"Duplicate screenshot: {p.name}"
        m=metrics()
        if zoom:
            dom=page.evaluate("""()=>({documentWidth:document.documentElement.scrollWidth,
                views:[...document.querySelectorAll('flutter-view')].map(e=>{
                const r=e.getBoundingClientRect();return {x:r.x,w:r.width};})})""")
            assert dom["documentWidth"]<=m["width"]+2 and dom["views"],dom
            assert all(abs(v["x"])<=2 and abs(v["w"]-m["width"])<=2 for v in dom["views"]),dom
            for key,b in ui().items():
                if (key.startswith("mobile-nav-") or key.endswith("-header")) and isinstance(b,dict) and "x" in b:
                    assert b["x"]>=-2 and b["x"]+b["w"]<=m["width"]+2,(key,b,m)
            p.write_bytes(base64.b64decode(cdp.send("Page.captureScreenshot",{
                "format":"png","fromSurface":True,"captureBeyondViewport":False})["data"],validate=True))
            result.setdefault("geometry",{})[name]=dict(metrics=m,dom=dom)
        else:
            page.screenshot(path=str(p), animations="disabled", timeout=15000)
        with Image.open(p) as image:
            target=[round(m["width"]*m["dpr"]),round(m["height"]*m["dpr"])] if zoom else [w,h]
            assert all(abs(a-b)<=2 for a,b in zip(image.size,target)),(image.size,target)
            assert len(image.convert("RGB").getcolors(image.width*image.height) or []) > 50
            size=list(image.size)
        result["frames"].append({"file":p.name,"size":size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()})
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
        if w<700 and not zoom:
            page.touchscreen.tap(x,y)
        else:
            page.mouse.click(x,y)
        page.wait_for_function("([key, old]) => Math.abs(JSON.parse(d7Ui())[key].h-old)>20",
                               arg=[section,old],timeout=5000)
        page.wait_for_timeout(400)
    try:
        page.goto(origin,wait_until="load")
        page.wait_for_function("typeof d7Mount === 'function'",timeout=60000)
        page.evaluate("([ar,large]) => d7Mount(ar,large)", [locale=="ar",large])
        page.wait_for_function("""() => {
          const u=JSON.parse(d7Ui());
          return u['profile-account-section-header'] && !u['profile-first-use'];
        }""",timeout=20000)
        page.wait_for_function("JSON.parse(d7Ui()).uri === '/settings?probe=alias'",timeout=15000)
        page.wait_for_timeout(450)
        if zoom:
            stage="native-zoom"
            result["before"]=metrics()
            shot("100")
            worker=next((v for v in ctx.service_workers if v.url.startswith("chrome-extension://")),None)
            if worker is None:worker=ctx.wait_for_event("serviceworker",timeout=15000)
            assert page.url.startswith(origin+"/"),page.url
            observed=worker.evaluate("""async url=>{
                const tabs=await chrome.tabs.query({});
                const matches=tabs.filter(t=>t.url===url);
                if(matches.length!==1)throw Error('fixture tab not unique');
                const id=matches[0].id;
                const before=await chrome.tabs.getZoom(id);
                await chrome.tabs.setZoom(id,2);
                return {before,after:await chrome.tabs.getZoom(id)};
            }""",page.url)
            assert observed=={"before":1,"after":2},observed
            page.wait_for_function("b=>Math.abs(innerWidth*2-b.width)<=8 && Math.abs(devicePixelRatio/b.dpr-2)<0.05",arg=result["before"],timeout=15000)
            result["tabZoom"]=observed
            result["after"]=metrics()
            w,h=result["after"]["width"],result["after"]["height"]
            result["viewport"]=[w,h]
            assert not [v.url for v in ctx.service_workers if not v.url.startswith("chrome-extension://")]
            assert page.evaluate("async()=> (await navigator.serviceWorker.getRegistrations()).length")==0
            page.wait_for_timeout(500)
        initial=ui()
        assert initial["uri"] == "/settings?probe=alias", initial
        assert initial["navSettings"] == 1 and initial["navProfile"] == 0, initial
        assert initial["settingsSelected"], initial
        assert initial["textScale"] == (2 if large else 1)
        assert initial["direction"] == ("rtl" if locale=="ar" else "ltr")
        assert "profile-ramadan-section" not in initial
        assert all(section in initial for section in SECTIONS)
        for section in SECTIONS:
            assert initial[section]["h"] <= initial[section+"-header"]["h"]+15, (section,initial)
        assert [initial[section]["y"] for section in SECTIONS] == sorted(initial[section]["y"] for section in SECTIONS)
        before=page.evaluate("d7Read().then(JSON.parse)")
        assert len(before["rows"])==1 and before["logs"]==0
        result["initial"]=initial
        # Layout oracle, not just a successful tap. Check actual rendered paragraphs.
        if large:
            assert set(initial["subtitles"]) == set(SECTIONS), initial
            for key, subtitle in initial["subtitles"].items():
                assert subtitle["maxLines"] is None and not subtitle["exceeded"], (key,subtitle)
        if large and w<700:
            labels=initial["readableLabels"]
            assert set(labels)=={"/dashboard","/journal","/summary","/settings","/ajouter"}, labels
            targets=[]
            for route,paragraph in labels.items():
                assert paragraph["text"] and paragraph["maxLines"] is None and not paragraph["exceeded"], (route,paragraph)
                if locale=="fr":
                    assert all(n==1 for n in paragraph["wordLines"]), (route,paragraph)
                r=initial["mobile-nav-"+route]
                b=paragraph["bounds"]
                assert r["w"]>=48 and r["h"]>=48, (route,r)
                assert 0<=r["x"] and 0<=r["y"] and r["x"]+r["w"]<=w+1 and r["y"]+r["h"]<=h+1, (route,r)
                assert b["x"]>=r["x"]-1 and b["y"]>=r["y"]-1 and b["x"]+b["w"]<=r["x"]+r["w"]+1 and b["y"]+b["h"]<=r["y"]+r["h"]+1, (route,b,r)
                targets.append(r)
            for i,a in enumerate(targets):
                for b in targets[i+1:]:
                    assert min(a["x"]+a["w"],b["x"]+b["w"])-max(a["x"],b["x"])<=0.5 or min(a["y"]+a["h"],b["y"]+b["h"])-max(a["y"],b["y"])<=0.5, (a,b)
        elif not large:
            assert "readableNav" not in initial, initial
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
        stage="keyboard"
        # Physical keyboard: focus must reach a section header and activate it.
        # Observe height changes independently of keyboard events.
        heights={s:ui()[s]["h"] for s in SECTIONS}
        activated=None
        for _ in range(60):
            page.keyboard.press("Tab")
            page.wait_for_timeout(80)
            focused=ui().get("focusedHeader")
            if focused in SECTIONS:
                page.keyboard.press("Enter")
                page.wait_for_function("([s,h])=>JSON.parse(d7Ui())[s].h>h+20",
                                       arg=[focused,heights[focused]],timeout=5000)
                page.wait_for_timeout(400)
                activated=focused
                break
        assert activated, "No section header reachable by keyboard"
        assert ui()["uri"].split("?")[0] == "/settings"
        shot("keyboard-expanded")
        toggle(activated)
        assert page.evaluate("d7Read().then(JSON.parse)")==before
        assert not blocked and not errors and not downloads and not ui()["errors"], (blocked,errors,downloads,ui()["errors"])
        result["result"]="PASS"
    except Exception as err:
        result.update(result="FAIL", stage=stage, error=repr(err), trace=traceback.format_exc(), blocked=blocked,pageErrors=errors)
        try:
            page.screenshot(path=str(folder/f"{case_id}-failure.png"),timeout=5000)
            result["ui"]=ui()
        except Exception:
            pass
    finally:
        ctx.close()
    return result

def native_zoom(pw,origin,locale):
    with tempfile.TemporaryDirectory(prefix="d7-zoom-") as tmp:
        ext=Path(tmp)/"extension";ext.mkdir()
        (ext/"manifest.json").write_text(json.dumps({
            "manifest_version":3,"name":"D7 local CI zoom oracle","version":"1.0",
            "permissions":["tabs"],"background":{"service_worker":"worker.js"}}))
        (ext/"worker.js").write_text("// Isolated local fixture, no host permissions.\n")
        ctx=pw.chromium.launch_persistent_context(str(Path(tmp)/"profile"),
            channel="chromium",headless=True,no_viewport=True,
            args=["--window-size=1280,900","--disable-background-networking",
                  f"--disable-extensions-except={ext}",f"--load-extension={ext}"])
        return exercise(None,origin,locale,1280,900,False,zoom_context=ctx)

def main():
    results=[];zooms=[]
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
                            for large in (False,True):
                                r=exercise(browser,origin,locale,w,h,large)
                                results.append(r)
                                print(r["viewport"],locale,r["textScale"],r["result"],r.get("error",""),flush=True)
                finally:
                    browser.close()
                if ENGINE=="chromium":
                    for locale in ("fr","ar"):
                        z=native_zoom(pw,origin,locale)
                        zooms.append(z)
                        print("D7_NATIVE",z["caseId"],z["result"],z.get("error",""),flush=True)
        finally:
            server.shutdown()
            thread.join()
    (PROOF/"report.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
    if ENGINE=="chromium":
        (PROOF/"zoom"/"report.json").write_text(json.dumps(zooms,ensure_ascii=False,indent=2),encoding="utf-8")
        assert len(zooms)==2 and all(z["result"]=="PASS" and len(z["frames"])==9 for z in zooms),zooms
        frames=[f for z in zooms for f in z["frames"]]
        assert len({f["file"] for f in frames})==18
        assert all(hashlib.sha256((PROOF/"zoom"/f["file"]).read_bytes()).hexdigest()==f["sha256"] for f in frames)
        print(f"D7_NATIVE_ZOOM_PASS source={SOURCE} cases=2/2 frames=18/18")
    assert len(results)==16 and all(r["result"]=="PASS" for r in results)
    # Every scenario must have its own complete, portable evidence set.
    assert len({r["caseId"] for r in results}) == 16
    expected_stages = {"initial", "keyboard-expanded"} | {s+"-expanded" for s in SECTIONS}
    seen = set()
    for r in results:
        expected = {f'{r["caseId"]}-{stage}.png' for stage in expected_stages}
        names = {f["file"] for f in r["frames"]}
        assert len(r["frames"]) == 8 and names == expected, (r["caseId"], names)
        assert not seen.intersection(names), "Duplicate evidence across cases"
        seen.update(names)
        for frame in r["frames"]:
            p = PROOF / frame["file"]
            assert re.fullmatch(r"[a-z0-9-]+\.png", p.name), p.name
            assert hashlib.sha256(p.read_bytes()).hexdigest() == frame["sha256"], p.name
    assert len(seen) == 128 and seen == {p.name for p in PROOF.glob("*.png")}
    print(f"D7_ROUTE_PASS source={SOURCE} engine={ENGINE} cases=16/16 frames=128/128")

if __name__=="__main__":
    main()
