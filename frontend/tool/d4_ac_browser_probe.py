"""D4 A+C real Chromium/WebKit interactions against the full AddLogScreen.
No remote API, persistent patient vault or production entrypoint.
Baseline is observational; candidate assertions are fail-closed.
"""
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
from contextlib import contextmanager
from functools import partial

from PIL import Image
from playwright.sync_api import sync_playwright

ENGINE = os.environ["D4_ENGINE"]
assert ENGINE in ("chromium", "webkit")
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d4-ac-browser-proof"
PROOF.mkdir(parents=True, exist_ok=True)
SOURCE = os.environ["EXPECTED_SHA"]
BEFORE = "bbed4b0cab7314071bde64936fd4d8f53b58814c"
VIEWPORTS = [(390, 844), (430, 932), (768, 1024), (1280, 900)]
NOTICE = {
    "fr": "Enregistrement non confirmé. Réessaie sans modifier la mesure.",
    "ar": "لم يتم تأكيد الحفظ. أعد المحاولة دون تغيير القياس.",
}
SESSION = {
    "fr": "Session modifiée. Enregistrement refusé.",
    "ar": "تغيرت الجلسة. تم رفض الحفظ.",
}

class LocalHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

@contextmanager
def serve(root):
    handler = partial(LocalHandler, directory=str(root))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()

def exercise(browser, origin, locale, width, height, mode, baseline=False, observation=False, zoom_context=None, diagnostic=None):
    zoom = zoom_context is not None
    variant = ("native-zoom" if zoom else "text200") if observation else ("before" if baseline else "after")
    if diagnostic: variant=diagnostic
    large=observation and not zoom and diagnostic not in ("semantics100","paced-semantics100")
    paced=diagnostic in ("paced-text200","paced-semantics100","paced-native-zoom")
    semantics=observation and diagnostic!="text200-no-semantics"
    label = f"{ENGINE}-{variant}-{locale}-{width}x{height}-{mode}"
    folder = PROOF / "access-observation" if observation else PROOF
    folder.mkdir(exist_ok=True)
    result = dict(case=label, source=BEFORE if baseline else SOURCE,
                  viewport=[width, height], locale=locale, engine=ENGINE, frames=[], checks=[],
                  observation=observation, textScale=2 if large else 1,
                  semantics=semantics, diagnostic=diagnostic, inputMode="paced-keypress" if paced else "burst-type")
    ctx = zoom_context if zoom else browser.new_context(viewport=dict(width=width, height=height),
                              device_scale_factor=1, has_touch=width < 1000,
                              locale=locale, service_workers="block")
    blocked, errors = [], []
    def guard(route):
        url = route.request.url
        if (url.startswith(origin + "/") and route.request.method == "GET") or url.startswith(("blob:", "data:")):
            route.continue_()
        else:
            blocked.append(url.split("?", 1)[0])
            route.abort()
    ctx.route("**/*", guard)
    page = ctx.new_page()
    downloads=[]
    page.on("download",lambda download: downloads.append(download.suggested_filename))
    if zoom:
        page.add_init_script("""(() => {
          if (location.origin === '"""+origin+"""' && 'serviceWorker' in navigator) {
            Object.defineProperty(navigator.serviceWorker,'register',{
              value:()=>Promise.reject(new Error('D4 isolated fixture: worker disabled'))
            });
          }
        })();""")
    page.on("pageerror", lambda err: errors.append(str(err)))
    cdp=ctx.new_cdp_session(page) if zoom else None
    def metrics():
        return page.evaluate("()=>({width:innerWidth,height:innerHeight,dpr:devicePixelRatio})")
    stage = "boot"
    def ui():
        return page.evaluate("JSON.parse(window.d4Ui())")
    def db():
        return page.evaluate("window.d4Read().then(JSON.parse)")
    def until(expr, arg=None):
        page.wait_for_function(expr, arg=arg, timeout=15000)
    def control(key, enabled=None):
        until("""([key, enabled]) => {
          const v = JSON.parse(d4Ui())[key];
          return v && v.w > 0 && v.h > 0 &&
                 (enabled === null || v.enabled === enabled);
        }""", [key, enabled])
        return ui()[key]
    def tap(key, enabled=None):
        r = control(key, enabled)
        if observation and key=="glucose-input":
            for _ in range(12):
                view=ui().get("scrollViewport")
                if not view: break
                top=max(0,view["y"]);bottom=min(height,view["y"]+view["h"])
                assert bottom>top,("input viewport exhausted",view)
                center=r["y"]+r["h"]/2
                if top+1<=center<=bottom-1: break
                page.mouse.move(view["x"]+view["w"]/2,(top+bottom)/2)
                page.mouse.wheel(0,max(-350,min(350,center-(top+bottom)/2)))
                page.wait_for_timeout(200)
                r=control(key,enabled)
            view=ui()["scrollViewport"]
            assert max(0,view["y"])<=r["y"]+r["h"]/2<=min(height,view["y"]+view["h"]),("input not reachable",r,view)
        x, y = r["x"] + r["w"]/2, r["y"] + r["h"]/2
        assert 0 <= x < width and 0 <= y < height, (key, r)
        if width < 1000 and not zoom:
            page.touchscreen.tap(x, y)
        else:
            page.mouse.click(x, y)
    def shot(name):
        path = folder / f"{label}-{name}.png"
        m=metrics()
        if zoom:
            path.write_bytes(base64.b64decode(cdp.send("Page.captureScreenshot",{
                "format":"png","fromSurface":True,"captureBeyondViewport":False})["data"],validate=True))
        else:
            page.screenshot(path=str(path), animations="disabled", timeout=15000)
        with Image.open(path) as image:
            expected=[round(m["width"]*m["dpr"]),round(m["height"]*m["dpr"])] if zoom else [width,height]
            assert all(abs(a-b)<=2 for a,b in zip(image.size,expected)),(image.size,expected)
            assert len(image.convert("RGB").getcolors(image.width*image.height) or []) > 50
            size=list(image.size)
        result["frames"].append(dict(file=path.name,size=size,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        if observation:
            result.setdefault("states",{})[name]=dict(ui=ui(),metrics=m,
                dom=page.evaluate("""()=>({documentWidth:document.documentElement.scrollWidth,
                  views:[...document.querySelectorAll('flutter-view')].map(e=>{
                    const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height};})})"""),
                aria=page.locator("body").aria_snapshot(timeout=15000))
    def calls(n):
        until("n => d4Read().then(s => JSON.parse(s).a.calls === n)", n)
    def assert_row(expected_calls, expected_value=126):
        state = db()
        a, b = state["a"], state["b"]
        assert a["calls"] == expected_calls and len(a["rows"]) == 1, state
        assert a["rows"][0]["value"] == expected_value, state
        assert a["sameSnapshot"] and len(set(a["uuids"])) == 1, state
        assert a["rows"][0]["uuid"] == a["uuids"][0], state
        assert b["calls"] == 0 and b["rows"] == [], state
        return state
    def enter(value):
        if observation:
            page.evaluate("""()=>{
              if(window.__d4InputEvents) { window.__d4InputEvents.length=0; return; }
              const events=window.__d4InputEvents=[];
              const ids=new WeakMap();let next=0;
              const describe=e=>{
                if(!e || !(e instanceof Element))return null;
                if(!ids.has(e))ids.set(e,++next);
                return {id:ids.get(e),tag:e.tagName,role:e.getAttribute("role"),
                  type:e.getAttribute("type"),value:e instanceof HTMLInputElement||e instanceof HTMLTextAreaElement?e.value:null,
                  start:typeof e.selectionStart==="number"?e.selectionStart:null,
                  end:typeof e.selectionEnd==="number"?e.selectionEnd:null,connected:e.isConnected};
              };
              const active=()=>{let a=document.activeElement;while(a?.shadowRoot?.activeElement)a=a.shadowRoot.activeElement;return describe(a);};
              window.__d4InputActive=active;
              for(const type of ["focusin","focusout","keydown","keypress","beforeinput","input","keyup","compositionstart","compositionend","selectionchange"]){
                document.addEventListener(type,e=>{
                  if(events.length>=400)return;
                  const t=e.composedPath()[0];
                  const item={event:type,trusted:e.isTrusted,key:e.key??null,data:e.data??null,
                    inputType:e.inputType??null,target:describe(t),active:active()};
                  events.push(item);
                  queueMicrotask(()=>{item.after={target:describe(t),active:active(),prevented:e.defaultPrevented};});
                },true);
              }
            }""")
        if observation and semantics:
            name='قياس الغلوكوز، إدخال رقمي' if locale=='ar' else 'Glycémie, saisie numérique'
            field=page.get_by_role('textbox',name=re.compile(re.escape(name)))
            assert field.count()==1, page.locator('body').aria_snapshot()
            result['entryAriaBefore']=page.locator('body').aria_snapshot()
        tap("glucose-input")
        if observation:
            result.setdefault("entryTrace",[]).append(dict(step="tap",ui=ui()))
            until("JSON.parse(d4Ui()).glucoseFocus === true")
            page.wait_for_timeout(200)
            result["entryTrace"].append(dict(step="focus-ready",ui=ui(),
                active=page.evaluate("()=>({tag:document.activeElement?.tagName,role:document.activeElement?.getAttribute('role')})")))
        if paced:
            prefix=""
            for digit in str(value):
                page.keyboard.press(digit)
                prefix+=digit
                page.wait_for_timeout(180)
                state=ui()
                result["entryTrace"].append(dict(step="key-"+digit,expected=prefix,ui=state))
                assert state["glucose-input"]["text"]==prefix,("digit-prefix mismatch",prefix,state["glucose-input"],state.get("glucoseSelection"))
        else:
            page.keyboard.type(str(value))
        if observation:
            page.wait_for_timeout(200)
            result["entryTrace"].append(dict(step="typed",ui=ui()))
            result["inputEvents"]=page.evaluate("window.__d4InputEvents")
            result['inputEnd']=page.evaluate('window.__d4InputActive()')
        until("v => JSON.parse(d4Ui())['glucose-input']?.text === v", str(value))
        control("save-log-button", True)
        if observation and semantics:
            assert field.count()==1, page.locator('body').aria_snapshot()
            result['entryAriaAfter']=page.locator('body').aria_snapshot()
            events=[e for e in result['inputEvents'] if e['event']=='input' and e['trusted'] and e['target'] and e['target']['tag']=='INPUT']
            ids={e['target']['id'] for e in events}
            assert len(ids)==1 and result['inputEnd']['id'] in ids, ('semantic editor replaced',events,result['inputEnd'])
            assert events[-1]['target']['value']==str(value) and result['inputEnd']['value']==str(value), ('DOM/controller mismatch',events,result['inputEnd'])
    try:
        page.goto(origin, wait_until="load")
        until("typeof d4Mount === 'function'")
        page.evaluate("([ar,ack,large,semantics]) => d4Mount(ar,ack,large,semantics)",
                      [locale=="ar",mode!="nominal",large,semantics])
        control("save-log-button", False)
        control("amina-page-exit")
        assert ui()["direction"] == ("rtl" if locale == "ar" else "ltr")
        assert db()["a"]["rows"] == []
        if observation:
            if zoom:
                stage="native-zoom"
                result["before"]=metrics()
                shot("100")
                worker=next((v for v in ctx.service_workers if v.url.startswith("chrome-extension://")),None)
                if worker is None:worker=ctx.wait_for_event("serviceworker",timeout=15000)
                assert page.url.startswith(origin+"/"),page.url
                observed=worker.evaluate("""async url=>{
                    const matches=(await chrome.tabs.query({})).filter(t=>t.url===url);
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
                width,height=result["after"]["width"],result["after"]["height"]
                result["viewport"]=[width,height]
                assert not [v.url for v in ctx.service_workers if not v.url.startswith("chrome-extension://")]
                assert page.evaluate("async()=> (await navigator.serviceWorker.getRegistrations()).length")==0
            page.wait_for_timeout(450)
            assert ui()["textScale"]==result["textScale"]
            shot("initial")
            if semantics:
                assert result["states"]["initial"]["aria"].strip(), "empty accessibility tree"
            title,subtitle = (("قراءة جديدة","سجّل ببساطة ما حدث للتو.") if locale=="ar" else
                ("Nouvelle mesure","Notez simplement ce qui vient de se passer."))
            texts=ui()["paragraphs"]
            header=[x for x in texts if x["text"] in (title,subtitle)]
            result["header"]=header
            assert {x["text"] for x in header}=={title,subtitle},header
            result["headerReadable"]=all(not x["exceeded"] and x["x"]>=-2 and x["x"]+x["w"]<=width+2 for x in header)
            if large: assert result["headerReadable"],header
            stage="entry"
        enter(126)
        shot("entry")
        if not baseline:
            stage = "unsaved-header-exit"
            tap("amina-page-exit")
            control("dialog")
            shot("discard-confirmation")
            tap("continue-editing")
            until("!JSON.parse(d4Ui()).dialog")
            assert ui()["glucose-input"]["text"] == "126"
            assert db()["a"]["rows"] == []
            result["checks"].append("unsaved-header-confirmation/cancel")
        stage = "double-click-and-pending"
        r = control("save-log-button", True)
        # Real consecutive pointer actions; database held until release.
        tap("save-log-button", True)
        x, y = r["x"] + r["w"]/2, r["y"] + r["h"]/2
        if width < 1000 and not zoom:
            page.touchscreen.tap(x, y)
        else:
            page.mouse.click(x, y)
        calls(1)
        control("save-log-button", False)
        assert db()["a"]["rows"] == []
        assert "post-save-receipt" not in ui()
        shot("pending-before-exit")
        tap("amina-page-exit")
        if baseline:
            # Observe exact A-only page behavior, not a pass for the candidate.
            control("d4-dashboard")
            shot("pending-after-exit")
            page.evaluate("d4Release()")
            until("d4Read().then(s => JSON.parse(s).a.rows.length === 1)")
            assert not blocked and not errors and not ui()["errors"]
            result["result"] = "OBSERVED"
            return result
        assert "dialog" not in ui() and "save-log-button" in ui()
        assert "d4-dashboard" not in ui()
        assert db()["a"]["calls"] == 1
        shot("pending-after-exit")
        result["checks"].append("double-action/pending-back/no-early-receipt")
        page.evaluate("d4Release()")
        if mode == "nominal":
            stage = "nominal-receipt"
            control("post-save-receipt")
            assert_row(1)
            shot("receipt")
            tap("post-save-add-another")
            enter(135)
            tap("save-log-button", True)
            control("post-save-receipt")
            state = db()["a"]
            assert state["calls"] == 2 and len(state["rows"]) == 2
            assert sorted(row["value"] for row in state["rows"]) == [126, 135]
            assert len(set(state["uuids"])) == 2
            result["checks"].append("nominal/new-draft-distinct-uuid")
        else:
            stage = "lost-ack"
            control("save-log-button", True)
            assert_row(1)
            assert "post-save-receipt" not in ui()
            notice = control("save-log-notice")
            assert notice["text"] == NOTICE[locale], notice
            save = control("save-log-button", True)
            assert notice["y"] + notice["h"] <= save["y"]
            assert "snackbar" not in ui()
            shot("uncertain")
            tap("amina-page-exit")
            control("dialog")
            shot("uncertain-discard")
            tap("continue-editing")
            until("!JSON.parse(d4Ui()).dialog")
            assert_row(1)
            control("save-log-button", True)
            result["checks"].append("lost-ack/one-row/no-receipt/nonoverlap/header-confirmation")
            if mode == "session":
                stage = "session-switch"
                page.evaluate("d4Switch(true)")
                control("save-log-button", False)
                until("msg => JSON.parse(d4Ui())['save-log-notice']?.text === msg", SESSION[locale])
                shot("session-refused")
                # Tap disabled CTA using physical coordinates; no write to B.
                tap("save-log-button", False)
                assert_row(1)
                assert "post-save-receipt" not in ui()
                result["checks"].append("different-db-refused")
                page.evaluate("d4Switch(false)")
                control("save-log-button", True)
            stage = "retry"
            if width >= 1000 or zoom:
                for _ in range(16):
                    page.keyboard.press("Tab")
                    if observation: page.wait_for_timeout(80)
                    if ui()["focusInSave"]:
                        break
                assert ui()["focusInSave"], "Retry not reachable via keyboard"
                page.keyboard.press("Enter")
            else:
                tap("save-log-button", True)
            control("post-save-receipt")
            assert_row(2)
            assert "save-log-notice" not in ui()
            shot("receipt")
            result["checks"].append("real-retry/same-snapshot/one-row/receipt")
        stage = "confirmed-header-exit"
        before_exit = db()
        tap("amina-page-exit")
        control("d4-dashboard")
        assert db() == before_exit
        shot("confirmed-exit")
        result["checks"].append("confirmed-header-exit/no-additional-write")
        assert not blocked and not errors and not downloads and not ui()["errors"], (blocked, errors, downloads, ui()["errors"])
        result["result"] = "PASS"
        return result
    except Exception as err:
        result.update(result="FAIL", stage=stage, error=repr(err), trace=traceback.format_exc(),
                      blocked=blocked, pageErrors=errors)
        try:
            if observation: shot("failure")
            else: page.screenshot(path=str(folder / f"{label}-failure.png"), timeout=5000)
            result["ui"] = ui()
            if observation: result["dbAtFailure"]=db()
        except Exception:
            pass
        return result
    finally:
        if observation and "inputEvents" not in result:
            try: result["inputEvents"]=page.evaluate("window.__d4InputEvents || []")
            except Exception: pass
        ctx.close()

def native_observation(pw,origin,locale,diagnostic=None):
    with tempfile.TemporaryDirectory(prefix="d4-zoom-") as tmp:
        ext=Path(tmp)/"extension";ext.mkdir()
        (ext/"manifest.json").write_text(json.dumps({
            "manifest_version":3,"name":"D4 local CI zoom oracle","version":"1.0",
            "permissions":["tabs"],"background":{"service_worker":"worker.js"}}))
        (ext/"worker.js").write_text("// Isolated local fixture. No host permissions.\n")
        ctx=pw.chromium.launch_persistent_context(str(Path(tmp)/"profile"),
            channel="chromium",headless=True,no_viewport=True,
            args=["--window-size=1280,900","--disable-background-networking",
                  f"--disable-extensions-except={ext}",f"--load-extension={ext}"])
        return exercise(None,origin,locale,1280,900,"session",observation=True,zoom_context=ctx,diagnostic=diagnostic)

def main():
    results = []
    observations=[]
    diagnostics=[]
    with sync_playwright() as pw:
        browser = (pw.chromium.launch(args=["--disable-dev-shm-usage"])
                   if ENGINE == "chromium" else pw.webkit.launch())
        try:
            with serve(Path(os.environ["D4_BEFORE_WEB"])) as origin:
                for w,h in VIEWPORTS:
                    for locale in ("fr", "ar"):
                        results.append(exercise(browser, origin, locale, w,h,"retry",True))
            with serve(Path(os.environ["D4_AFTER_WEB"])) as origin:
                for w,h in VIEWPORTS:
                    for locale in ("fr", "ar"):
                        for mode in ("retry", "nominal", "session"):
                            results.append(exercise(browser, origin, locale, w,h,mode))
                for w,h in VIEWPORTS[:2]:
                    for locale in ("fr","ar"):
                        observations.append(exercise(browser,origin,locale,w,h,"session",observation=True))
                for locale in ("fr","ar"):
                    for diagnostic in ("text200-no-semantics","semantics100","paced-text200","paced-semantics100"):
                        diagnostics.append(exercise(browser,origin,locale,390,844,"session",observation=True,diagnostic=diagnostic))
        finally:
            browser.close()
        if ENGINE=="chromium":
            with serve(Path(os.environ["D4_AFTER_WEB"])) as origin:
                for locale in ("fr","ar"):
                    observations.append(native_observation(pw,origin,locale))
                    diagnostics.append(native_observation(pw,origin,locale,"paced-native-zoom"))
    (PROOF/"report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2),encoding="utf-8")
    for result in results:
        print(result["case"], result["result"], result.get("stage",""), result.get("error",""), flush=True)
    folder=PROOF/"access-observation"
    (folder/"report.json").write_text(json.dumps(observations+diagnostics,ensure_ascii=False,indent=2),encoding="utf-8")
    assert len(diagnostics)==(10 if ENGINE=="chromium" else 8)
    for item in diagnostics:
        print("D4_ENTRY_DIAGNOSTIC",item["case"],item["result"],item.get("stage",""),item.get("error",""),flush=True)
    for item in observations:
        print("D4_ACCESS_OBSERVATION",item["case"],item["result"],item.get("stage",""),item.get("error",""),flush=True)
    assert len(observations)==(6 if ENGINE=="chromium" else 4)
    seen=set()
    for item in observations+diagnostics:
        # Observation is not qualification. Require genuine initial evidence even
        # when a later step is blocked; preserve the failure and independent DB.
        assert "initial" in item.get("states",{}),item.get("trace",item)
        if "native-zoom" in item["case"]: assert item.get("tabZoom")=={"before":1,"after":2}
        if any(t["step"]=="focus-ready" for t in item.get("entryTrace",[])):
            assert item.get("inputEvents"), (item["case"],"missing input event evidence")
        assert item.get("headerReadable") is True, (item["case"],item.get("header"))
        for frame in item["frames"]:
            assert frame["file"] not in seen
            seen.add(frame["file"])
            assert hashlib.sha256((folder/frame["file"]).read_bytes()).hexdigest()==frame["sha256"]
        assert not item.get("blocked"),item
        assert not item.get("pageErrors"),item
    print(f"D4_ACCESS_OBSERVATIONS_COLLECTED source={SOURCE} engine={ENGINE} cases={len(observations)} completed={sum(x['result']=='PASS' for x in observations)} frames={len(seen)} diagnostics={len(diagnostics)}")
    candidate = [r for r in results if r["case"].startswith(ENGINE + "-after-")]
    baseline = [r for r in results if r["case"].startswith(ENGINE + "-before-")]
    assert len(candidate) == 24 and all(r["result"] == "PASS" for r in candidate)
    assert len(baseline) == 8 and all(r["result"] == "OBSERVED" for r in baseline)
    print(f"D4_AC_BROWSER_PASS source={SOURCE} engine={ENGINE} candidate=24/24 baseline=8/8")
    assert all(item['result']=='PASS' for item in observations+diagnostics), [(item['case'],item.get('stage'),item.get('error')) for item in observations+diagnostics if item['result']!='PASS']
    print(f"D4_ACCESS_GATE_PASS source={SOURCE} engine={ENGINE} cases={len(observations)+len(diagnostics)}/{len(observations)+len(diagnostics)}")

if __name__ == "__main__":
    main()
