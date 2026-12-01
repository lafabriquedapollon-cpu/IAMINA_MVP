"""D8-A observations on the existing notification UI, no real account/API."""
import hashlib
import http.server
import json
import os
import threading
import traceback
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright

ENGINE=os.environ["D8_ENGINE"]
SOURCE=os.environ["EXPECTED_SHA"]
PRODUCT=os.environ["D8_PRODUCT_BASELINE"]
PROOF=Path(os.environ["RUNNER_TEMP"])/"d8-a-proof"
PROOF.mkdir(exist_ok=True)
assert ENGINE in ("chromium","webkit")

@contextmanager
def serve(root):
    class Handler(http.server.SimpleHTTPRequestHandler):
        def end_headers(self):
            self.send_header("Cache-Control","no-store")
            super().end_headers()
    with http.server.ThreadingHTTPServer(("127.0.0.1",0),partial(Handler,directory=str(root))) as server:
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        try: yield f"http://127.0.0.1:{server.server_port}"
        finally: server.shutdown();t.join()

def exercise(browser,origin,lang,w,h,mode,large=False):
    label=f"{ENGINE}-{lang}-{w}x{h}-{mode}-scale{2 if large else 1}"
    result=dict(case=label,source=SOURCE,product=PRODUCT,frames=[],states={},mode=mode)
    ctx=browser.new_context(viewport=dict(width=w,height=h),device_scale_factor=1,
        locale=lang,has_touch=w<600,service_workers="block")
    blocked=[];errors=[];downloads=[]
    def guard(route):
        url=route.request.url
        if (url.startswith(origin+"/") and route.request.method=="GET") or url.startswith(("blob:","data:")):
            route.continue_()
        else: blocked.append(url.split("?",1)[0]);route.abort()
    ctx.route("**/*",guard)
    page=ctx.new_page()
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("download",lambda d:downloads.append(d.suggested_filename))
    def ui():return page.evaluate("JSON.parse(d8Read())")
    def wait(key,present=True):
        page.wait_for_function("([k,p])=>Boolean(JSON.parse(d8Read())[k])===p",arg=[key,present],timeout=12000)
    def ready(calls):
        page.wait_for_function("n=>JSON.parse(d8Read()).calls===n",arg=calls,timeout=12000)
    def tap(key):
        wait(key)
        for _ in range(12):
            r=ui()[key];x=r["x"]+r["w"]/2;y=r["y"]+r["h"]/2
            view=ui().get("scrollViewport") if key not in ("amina-page-exit",) and not key.startswith("button:") else None
            top=max(0,view["y"]) if view else 0
            bottom=min(h,view["y"]+view["h"]) if view else h
            if 1<x<w-1 and top+8<y<bottom-8:break
            page.mouse.move(w/2,(top+bottom)/2);page.mouse.wheel(0,max(-450,min(450,y-(top+bottom)/2)));page.wait_for_timeout(250)
        assert 1<x<w-1 and top+8<y<bottom-8,(key,r,view)
        assert r.get("enabled") is not False,(key,r)
        if w<600:page.touchscreen.tap(x,y)
        else:page.mouse.click(x,y)
        page.wait_for_timeout(300)
    def shot(stage):
        page.wait_for_timeout(250)
        path=PROOF/f"{label}-{stage}.png"
        page.screenshot(path=str(path),animations="disabled",timeout=15000)
        with Image.open(path) as img:
            assert img.size==(w,h)
            assert len(img.convert("RGB").getcolors(w*h) or [])>50
        result["frames"].append(dict(file=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),size=[w,h]))
        result["states"][stage]=dict(ui=ui(),aria=page.locator("body").aria_snapshot(timeout=10000))
    try:
        page.goto(origin,wait_until="load")
        page.wait_for_function("typeof d8Mount==='function'",timeout=20000)
        page.evaluate("([l,m,s])=>d8Mount(l,m,s)",[lang,"race" if mode.startswith("race") else mode,large])
        wait("d2-notifications-screen" if mode=="shell" else "d2-live-notifications-screen")
        assert ui()["direction"]==("rtl" if lang=="ar" else "ltr")
        assert ui()["scale"]==(2 if large else 1)
        if mode=="shell":
            wait("d2-notifications-unavailable")
            shot("unavailable")
            assert ui()["calls"]==0 and not ui()["actions"] and "d2-proactivity-toggle" not in ui()
        elif mode.startswith("race"):
            ready(1);shot("pending-a")
            other="ar" if lang=="fr" else "fr"
            page.evaluate("([l,s])=>d8Change(l,s)",[other,mode=="race-owner"])
            ready(2)
            page.evaluate("d8Release(2)")
            expected="d2-notice-18" if mode=="race-owner" else "d2-notice-8"
            wait(expected);shot("new-response")
            page.evaluate("d8Release(1)")
            page.wait_for_timeout(450);shot("old-response")
            state=ui()
            result["staleOwnerVisible"]=mode=="race-owner" and "d2-notice-8" in state
            if mode=="race-locale":
                # Check which versioned consent copy is actually rendered.
                tap("d2-proactivity-toggle");wait("dialog");shot("consent-after-race")
                texts=[p["text"] for p in ui()["paragraphs"]]
                result["staleConsentVisible"]=("Informations facultatives non médicales. Aucun envoi externe." if lang=="fr" else "معلومات اختيارية غير طبية. لا إشعارات خارج التطبيق.") in texts
                cancel="button:Annuler" if other=="fr" else "button:إلغاء"
                tap(cancel);wait("dialog",False)
            assert not any(a.startswith(("enable:","disable:")) for a in ui()["actions"])
            result["observation"]="STALE" if result.get("staleOwnerVisible") or result.get("staleConsentVisible") else "FRESH"
        elif mode.startswith("adversarial-"):
            wait("d2-notice-8");shot("initial-a")
            toggle="d2-proactivity-toggle"
            other="ar" if lang=="fr" else "fr"
            assert ui()[toggle]["value"] is False
            if mode in ("adversarial-dialog-locale","adversarial-dialog-owner"):
                tap(toggle);wait("dialog");shot("open-consent-a")
                if mode.endswith("locale"):
                    page.evaluate("l=>d8Change(l,false)",other)
                    ready(2)
                else:
                    page.evaluate("d8Swap(true)")
                    ready(2);wait("d2-notice-18")
                shot("changed-context")
                # If the modal survives, try its real confirmation button.
                state=ui()
                if "dialog" in state:
                    confirm=next(k for k in ("button:Activer","button:تفعيل") if k in state)
                    tap(confirm);wait("dialog",False)
                shot("old-dialog-refused")
                assert not any(a.startswith("enable:") for a in ui()["actions"]),ui()["actions"]
                assert ui()[toggle]["value"] is False
                if mode.endswith("owner"):
                    assert "d2-notice-8" not in ui() and "d2-notice-18" in ui()
            elif mode=="adversarial-mutation":
                tap(toggle);wait("dialog")
                tap("button:Activer" if lang=="fr" else "button:تفعيل")
                page.wait_for_function("JSON.parse(d8Read()).mutationPending")
                shot("pending-mutation-a")
                page.evaluate("d8Swap(true)")
                ready(2);wait("d2-notice-18");shot("new-owner-b")
                page.evaluate("d8ReleaseMutation()")
                page.wait_for_timeout(450);shot("old-mutation-return")
                state=ui()
                assert state[toggle]["value"] is False and "d2-notice-8" not in state and "d2-notice-9" not in state and "d2-notice-18" in state
                assert state["actions"].count(f"enable:1:{lang}")==1 and not any(a.startswith("enable:2:") for a in state["actions"])
            elif mode=="adversarial-same-locale":
                page.evaluate("d8Swap(true)")
                ready(2);wait("d2-notice-18");shot("owner-b")
                assert "d2-notice-8" not in ui() and ui()["locale"]==lang
                page.evaluate("d8Swap(true)")
                ready(3);wait("d2-notice-8");shot("owner-a-again")
                assert "d2-notice-18" not in ui() and ui()[toggle]["value"] is False
            elif mode=="adversarial-epoch-only":
                # No host rebuild or new admission is simulated here.
                before_actions=ui()["actions"]
                page.evaluate("d8Swap(false)")
                wait("d2-live-unavailable");shot("epoch-no-host-rebuild")
                state=ui()
                result["epochWithoutRebuild"]="VISIBLE" if "d2-notice-8" in state else "HIDDEN"
                assert result["epochWithoutRebuild"]=="HIDDEN"
                assert "d2-proactivity-toggle" not in state and "d2-notice-18" not in state
                assert state["actions"]==before_actions and state["calls"]==1
                assert not any(a.startswith(("enable:","disable:")) for a in state["actions"])
            else: raise AssertionError(mode)
            result["adversarial"]="PASS"
        else:
            if mode=="outage":
                wait("d2-live-unavailable");shot("outage")
                assert "d2-proactivity-toggle" not in ui()
                tap("button:Réessayer" if lang=="fr" else "button:إعادة المحاولة")
            wait("d2-notice-8");shot("initial")
            toggle="d2-proactivity-toggle"
            assert ui()[toggle]["value"] is False
            tap(toggle);wait("dialog");shot("confirm-cancel")
            assert not any(a.startswith("enable:") for a in ui()["actions"])
            tap("button:Annuler" if lang=="fr" else "button:إلغاء")
            wait("dialog",False);assert ui()[toggle]["value"] is False
            tap(toggle);wait("dialog")
            tap("button:Activer" if lang=="fr" else "button:تفعيل")
            wait("d2-notice-9");shot("enabled")
            assert ui()[toggle]["value"] is True
            assert ui()["actions"].count(f"enable:1:{lang}")==1
            tap("d2-notice-8:Marquer comme lu" if lang=="fr" else "d2-notice-8:تحديد كمقروء")
            assert ui()["actions"].count("read:8")==1
            tap("d2-read-all");wait("d2-read-all",False);shot("read")
            assert ui()["actions"].count("read-all")==1
            tap(toggle);wait("d2-notice-9",False);shot("revoked")
            assert ui()[toggle]["value"] is False and ui()["actions"].count(f"disable:1:{lang}")==1
            tap("d2-notice-8:Supprimer" if lang=="fr" else "d2-notice-8:حذف")
            wait("d2-live-empty");shot("empty")
            assert ui()["actions"].count("delete:8")==1
            tap("amina-page-exit");wait("d8-home");shot("exit")
        assert not blocked and not errors and not downloads and not ui()["errors"],(blocked,errors,downloads,ui()["errors"])
        assert page.evaluate("async()=> (await navigator.serviceWorker.getRegistrations()).length")==0
        result["result"]="PASS"
    except Exception as e:
        result.update(result="FAIL",error=repr(e),trace=traceback.format_exc())
        try:shot("failure")
        except Exception:pass
    finally:
        result.update(blocked=blocked,pageErrors=errors,downloads=downloads)
        ctx.close()
    return result

def main():
    results=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(args=["--disable-dev-shm-usage"]) if ENGINE=="chromium" else pw.webkit.launch()
        try:
            with serve(Path(os.environ["D8_WEB"])) as origin:
                for w,h in [(390,844),(430,932),(768,1024),(1280,900)]:
                    for lang in ("fr","ar"):
                        results.append(exercise(browser,origin,lang,w,h,"nominal"))
                for lang in ("fr","ar"):
                    results.append(exercise(browser,origin,lang,390,844,"outage"))
                    results.append(exercise(browser,origin,lang,390,844,"shell"))
                    results.append(exercise(browser,origin,lang,390,844,"nominal",True))
                    for mode in ("race-locale","race-owner","adversarial-dialog-locale","adversarial-dialog-owner","adversarial-mutation","adversarial-same-locale","adversarial-epoch-only"):
                        results.append(exercise(browser,origin,lang,390,844,mode))
        finally:browser.close()
    (PROOF/"report.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
    assert len(results)==28
    for r in results:
        print("D8_CASE",r["case"],r["result"],r.get("observation",""),r.get("adversarial",""),r.get("epochWithoutRebuild",""),r.get("error",""),flush=True)
        for f in r["frames"]:
            assert hashlib.sha256((PROOF/f["file"]).read_bytes()).hexdigest()==f["sha256"]
    print(f"D8_OBSERVATIONS source={SOURCE} product={PRODUCT} engine={ENGINE} cases={len(results)} completed={sum(r['result']=='PASS' for r in results)} stale={sum(r.get('observation')=='STALE' for r in results)} frames={sum(len(r['frames']) for r in results)}",flush=True)
    assert all(r["result"]=="PASS" for r in results),[(r["case"],r.get("error")) for r in results if r["result"]!="PASS"]
    assert sum(r.get("observation")=="FRESH" for r in results)==4, [(r["case"],r.get("observation")) for r in results if r["mode"].startswith("race")]
    print(f"D8_FRESHNESS_GATE_PASS source={SOURCE} engine={ENGINE} races=4/4",flush=True)
    assert sum(r.get("adversarial")=="PASS" for r in results)==10
    assert sum(r.get("epochWithoutRebuild")=="HIDDEN" for r in results)==2
    print(f"D8_ADVERSARIAL_PASS source={SOURCE} engine={ENGINE} cases=10/10 epoch_only_hidden=2/2",flush=True)
if __name__=="__main__":main()
