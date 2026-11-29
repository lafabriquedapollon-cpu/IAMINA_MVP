"""D6 BEFORE: real ReportsScreen, local synthetic data, no export."""
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import threading
from functools import partial
from PIL import Image
from playwright.sync_api import sync_playwright

ENGINE=os.environ["D6_ENGINE"]
SOURCE=os.environ["EXPECTED_SHA"]
BASELINE=os.environ["D6_PRODUCT_BASELINE"]
assert re.fullmatch(r"[0-9a-f]{40}",BASELINE),BASELINE
PROOF=Path(os.environ["RUNNER_TEMP"])/"d6-before-proof"
PROOF.mkdir(parents=True,exist_ok=True)
VIEWPORTS=[(390,844),(430,932),(768,1024),(1280,900)]

def exercise(browser,origin,locale,w,h,empty):
    case=f"{ENGINE}-{locale}-{w}x{h}-{'empty' if empty else 'populated'}"
    result=dict(caseId=case,engine=ENGINE,source=SOURCE,productBaseline=BASELINE,
                locale=locale,viewport=[w,h],empty=empty,frames=[])
    ctx=browser.new_context(viewport={"width":w,"height":h},device_scale_factor=1,
                             has_touch=w<700,locale=locale,service_workers="block")
    blocked,errors=[],[]
    def guard(route):
        url=route.request.url
        if (url.startswith(origin+"/") and not url.startswith(origin+"/forbidden-api")
            and route.request.method=="GET") or url.startswith(("blob:","data:")):
            route.continue_()
        else:
            blocked.append(url.split("?")[0])
            route.abort()
    ctx.route("**/*",guard)
    page=ctx.new_page()
    page.on("pageerror",lambda err:errors.append(str(err)))
    downloads=[]
    page.on("download",lambda download:downloads.append(download.suggested_filename))
    stage="boot"
    def ui():
        return page.evaluate("JSON.parse(d6Ui())")
    def shot(name):
        p=PROOF/f"{case}-{name}.png"
        assert re.fullmatch(r"[a-z0-9-]+\.png",p.name) and not p.exists()
        page.screenshot(path=str(p),animations="disabled",timeout=15000)
        with Image.open(p) as image:
            assert image.size==(w,h) and len(image.convert("RGB").getcolors(w*h) or [])>50
        result["frames"].append(dict(file=p.name,sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
    def verify(days,average):
        expected=(f"Aucune mesure sur {days} jours" if locale=="fr" else
                  f"لا توجد قياسات خلال آخر {days} يوماً") if empty else f"{average} mg/dL"
        page.wait_for_function("s=>JSON.parse(d6Ui()).texts.includes(s)",arg=expected,timeout=15000)
        assert ui()["direction"]==("rtl" if locale=="ar" else "ltr")
        result.setdefault("observed",[]).append(dict(days=days,expected=expected,texts=ui()["texts"]))
        shot(f"period-{days}")
    def tap(days):
        b=ui()["periods"][f"{days} j"]
        x,y=b["x"]+b["w"]/2,b["y"]+b["h"]/2
        assert 0<x<w and 0<y<h,b
        if w<700: page.touchscreen.tap(x,y)
        else: page.mouse.click(x,y)
    try:
        page.goto(origin,wait_until="load")
        page.wait_for_function("typeof d6Mount === 'function'",timeout=60000)
        page.evaluate("([ar,empty])=>d6Mount(ar,empty)",[locale=="ar",empty])
        page.wait_for_function("Object.keys(JSON.parse(d6Ui()).periods).length===3",timeout=20000)
        before=page.evaluate("d6Read().then(JSON.parse)")
        assert len(before["profiles"])==1 and len(before["logs"])==(0 if empty else 3)
        stage="period-21"
        verify(21,120)
        for days,avg in [(7,100),(90,140)]:
            stage=f"period-{days}"
            tap(days)
            verify(days,avg)
        assert page.evaluate("d6Read().then(JSON.parse)")==before
        assert not blocked and not errors and not downloads and not ui()["errors"],(blocked,errors,downloads,ui()["errors"])
        result["result"]="PASS"
    except Exception as err:
        result.update(result="FAIL",stage=stage,error=repr(err),blocked=blocked,pageErrors=errors)
        try:
            shot("failure")
            result["ui"]=ui()
        except Exception: pass
    finally:
        ctx.close()
    return result

def main():
    results=[]
    handler=partial(http.server.SimpleHTTPRequestHandler,directory=os.environ["D6_WEB"])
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
                            for empty in (False,True):
                                r=exercise(browser,origin,locale,w,h,empty)
                                results.append(r)
                                print(r["caseId"],r["result"],r.get("error",""),flush=True)
                finally: browser.close()
        finally:
            server.shutdown()
            thread.join()
    (PROOF/"report.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
    assert len(results)==16 and all(r["result"]=="PASS" for r in results)
    seen=set()
    for r in results:
        expected={f'{r["caseId"]}-period-{days}.png' for days in (7,21,90)}
        assert len(r["frames"])==3 and {f["file"] for f in r["frames"]}==expected
        assert not seen.intersection(expected)
        seen.update(expected)
        for f in r["frames"]: assert hashlib.sha256((PROOF/f["file"]).read_bytes()).hexdigest()==f["sha256"]
    assert len(seen)==48 and seen=={p.name for p in PROOF.glob("*.png")}
    print(f"D6_BEFORE_PASS source={SOURCE} product={BASELINE} engine={ENGINE} cases=16/16 frames=48/48")
if __name__=="__main__": main()
