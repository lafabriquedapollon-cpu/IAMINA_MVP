"""Synthetic D8-C proof. No real patient input; no content logging."""
import hashlib
import http.server
import json
import os
import threading
from functools import partial
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from PIL import Image
from playwright.sync_api import sync_playwright

ENGINE = os.environ["D8C_ENGINE"]
SOURCE = os.environ["EXPECTED_SHA"]
ROOT = Path(os.environ["D8C_WEB"]).resolve()
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d8-c-proof"
PROOF.mkdir(exist_ok=True)
assert ENGINE in ("chromium", "webkit") and (ROOT / "index.html").is_file()
FIXTURE = "Navigation simple — اقتراح"
records = []

class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

def exercise(browser, origin, lang, w, h, large, scenario):
    label = f"{ENGINE}-{lang}-{w}x{h}-scale{2 if large else 1}-{scenario}"
    receipt = dict(source_sha=SOURCE, engine=ENGINE, browser_version=browser.version,
                   case=label, frames=[], states={}, verdict="FAIL")
    ctx = browser.new_context(viewport={"width": w, "height": h},
        device_scale_factor=1, locale=lang, has_touch=w < 600, service_workers="block")
    blocked, errors, downloads = [], [], []
    def guard(route):
        req = route.request
        u = urlsplit(req.url)
        allowed = req.url.startswith(origin + "/") and req.method == "GET"
        static = u.path == "/" or (ROOT / u.path.lstrip("/")).is_file()
        if (allowed and static) or req.url.startswith(("data:", "blob:")):
            route.continue_()
        else:
            blocked.append("denied")
            route.abort()
    ctx.route("**/*", guard)
    page = ctx.new_page()
    page.on("pageerror", lambda _: errors.append("pageerror"))
    page.on("download", lambda _: downloads.append("download"))
    page.on("websocket", lambda _: blocked.append("websocket"))
    def ui():
        return page.evaluate("JSON.parse(d8cRead())")
    def wait(key, present=True):
        page.wait_for_function("([k,p])=>typeof d8cRead==='function'&&Boolean(JSON.parse(d8cRead())[k])===p",
                               arg=[key,present], timeout=20000)
    def validate(state, expected_lang):
        assert state["errors"] == 0
        assert state["direction"] == ("rtl" if expected_lang == "ar" else "ltr")
        assert state["scale"] == (2 if large else 1)
        for k in ('open','cat-usability','cat-bug','cat-suggestion','cat-other',
                  'review','confirm','modify','exit','back','retry'):
            if k in state:
                assert state[k]['h']>=48 and state[k]['w']>=48, (k,state[k])
        for t in state["texts"]:
            assert not t["exceeded"], t
            assert t["x"] >= -1 and t["x"] + t["w"] <= w + 1, t
    current_lang = lang
    def shot(stage):
        state = ui()
        validate(state,current_lang)
        path = PROOF / f"{label}-{stage}.png"
        page.screenshot(path=str(path), animations="disabled", timeout=15000)
        with Image.open(path) as img:
            assert img.size == (w,h)
            assert len(img.convert("RGB").getcolors(w*h) or []) > 30
        receipt["frames"].append(dict(file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                                       size=[w,h]))
        receipt["states"][stage] = state
    def reveal(key):
        wait(key)
        for _ in range(20):
            r = ui()[key]
            x, y = r["x"]+r["w"]/2, r["y"]+r["h"]/2
            viewport = ui()["scroll"]
            top = max(0, viewport["y"])
            bottom = min(h, viewport["y"]+viewport["h"])
            if top+8 <= r["y"] and r["y"]+r["h"] <= bottom-8:
                break
            page.mouse.move(w/2,(top+bottom)/2)
            page.mouse.wheel(0, max(-400,min(400,y-(top+bottom)/2)))
            page.wait_for_timeout(150)
        assert 0 < x < w and top+8 <= r["y"] and r["y"]+r["h"] <= bottom-8, (key,r)
        return x, y
    def click(key):
        x,y = reveal(key)
        assert ui()[key].get("enabled",True), key
        if w < 600:
            page.touchscreen.tap(x,y)
        else:
            page.mouse.click(x,y)
    def cleared():
        state=ui()
        assert state["draftLength"]==0 and state["inputLength"]==0
        assert state["category"] is None and not state["pending"]
        assert "review-comment" not in state and "confirm" not in state
    def open_form(keyboard=False):
        if keyboard:
            for _ in range(8):
                page.keyboard.press("Tab")
                if ui()["open"]["focused"]:
                    break
            assert ui()["open"]["focused"]
            shot("keyboard-focus")
            page.keyboard.press("Enter")
        else:
            click("open")
        wait("edit")
        cleared()
        assert not ui()["review"]["enabled"]
    def type_fixture(text=FIXTURE, *, native_fill=False):
        # Wait for actual editable geometry/focus and native Web input attachment.
        # No programmatic assignment to the controller or input value.
        wait("editor")
        page.wait_for_timeout(250)
        click("editor")
        page.wait_for_function("JSON.parse(d8cRead()).commentFocused===true")
        page.wait_for_function("""() => {
          let el=document.activeElement;
          while(el?.shadowRoot?.activeElement) el=el.shadowRoot.activeElement;
          return !!el && (el.tagName==='TEXTAREA'||el.tagName==='INPUT'||el.isContentEditable);
        }""")
        # Observe delivery at the native DOM boundary, without recording input.
        page.evaluate("""() => {
          let el=document.activeElement;
          while(el?.shadowRoot?.activeElement) el=el.shadowRoot.activeElement;
          window.__d8cInputEvents=0;
          el.addEventListener('input',()=>window.__d8cInputEvents++,{passive:true});
        }""")
        if native_fill:
            # Distinct browser input path, only the genuinely focused editable.
            # Playwright fill sends an input event; never set Dart state directly.
            native=page.locator('textarea:focus, input:focus, [contenteditable="true"]:focus')
            assert native.count()==1, "focused native editor must be unique"
            native.fill(text)
        else:
            page.keyboard.insert_text(text)
        receipt.setdefault("nativeInput",[]).append({
            "method":"fill" if native_fill else "keyboard",
            "events":page.evaluate("window.__d8cInputEvents")
        })
        if len(text)<=500:
            page.wait_for_function("""n=>{
              const s=JSON.parse(d8cRead());
              return s.draftLength===n && s.inputLength===n;
            }""",arg=len(text))
            if text==FIXTURE:
                assert ui()["exactDraftFixture"] and ui()["exactInputFixture"]
    def review_fixture(*, recovery=False):
        click("cat-suggestion")
        type_fixture(native_fill=recovery)
        if recovery:
            page.keyboard.press('End')
            page.keyboard.press('Space')
            page.keyboard.press('x')
            page.wait_for_function('()=>{const s=JSON.parse(d8cRead());return s.exactExtendedDraftFixture&&s.exactExtendedInputFixture;}')
            shot('recovery-keyboard-edited')
            page.keyboard.press('Backspace')
            page.keyboard.press('Backspace')
            page.wait_for_function('()=>{const s=JSON.parse(d8cRead());return s.exactDraftFixture&&s.exactInputFixture;}')
        click("review")
        wait("reviewing")
        state=ui()
        assert state["pending"] and state["exactFixture"]
        assert state["review-comment"]["matchesFixture"]
        assert state["category"]=="suggestion"
        reveal("review-comment")
        shot("review")
    def storage():
        return page.evaluate("""async () => ({
          local:localStorage.length,session:sessionStorage.length,
          cookies:document.cookie.length,
          databases:typeof indexedDB.databases==='function'?(await indexedDB.databases()).length:null,
          caches:typeof caches==='undefined'?null:(await caches.keys()).length
        })""")
    try:
        page.goto(origin + "/?" + urlencode(dict(lang=lang,large=int(large),
                   before=int(scenario=="before"))),wait_until="load")
        wait("home")
        initial=storage()
        assert initial["local"]==initial["session"]==initial["cookies"]==0
        assert ("open" in ui()) != (scenario=="before")
        shot("settings")
        if scenario!="before":
            open_form(keyboard=w>=600 and not large and scenario=="main")
            shot("editing")
            reveal("exit")
            shot("editing-actions")
            if scenario=="category-only":
                click("cat-bug")
                click("review")
                wait("empty-comment")
                assert not ui()["exactFixture"] and ui()["draftLength"]==0
                shot("empty-review")
                click("confirm")
                wait("done")
                cleared()
                shot("simulated")
            elif scenario=="invalid":
                click("cat-other")
                type_fixture("x"*501)
                wait("invalid")
                cleared()
                assert all(k not in ui() for k in ('review','editor','comment','cat-other'))
                reveal("invalid")
                shot("rejected")
                click('retry')
                wait('edit')
                wait('invalid',False)
                wait('editor')
                cleared()
                assert not ui()['review']['enabled']
                shot('retry-empty')
                review_fixture(recovery=True)
                click("exit")
                wait("home")
                cleared()
            else:
                review_fixture()
                if scenario=="main":
                    click("modify")
                    wait("edit")
                    assert ui()["draftLength"]==len(FIXTURE) and not ui()["pending"]
                    assert "confirm" not in ui()
                    click("cat-usability")
                    click("review")
                    wait("reviewing")
                    assert ui()["category"]=="usability" and ui()["review-comment"]["matchesFixture"]
                    reveal("confirm")
                    shot("confirmation")
                    click("confirm")
                    wait("done")
                    cleared()
                    shot("simulated")
                    click("back")
                    wait("home")
                    open_form()
                    type_fixture(native_fill=True)
                    reveal("comment")
                    shot("reopened-typed")
                    # Real keyboard editing of the reopened native field.
                    page.keyboard.press('End')
                    page.keyboard.press('Space')
                    page.keyboard.press('x')
                    page.wait_for_function('()=>{const s=JSON.parse(d8cRead());return s.exactExtendedDraftFixture&&s.exactExtendedInputFixture;}')
                    shot('reopened-keyboard-edited')
                    click("exit")
                    wait("home")
                    cleared()
                    open_form()
                    shot("reopened-empty")
                elif scenario=="owner":
                    page.evaluate("d8cSwitch(false)")
                    wait("edit")
                    cleared()
                    assert ui()["owner"]=="b" and ui()["epoch"]==2
                    shot("owner-b")
                    page.evaluate("d8cSwitch(false)")
                    page.wait_for_function("JSON.parse(d8cRead()).epoch===3")
                    cleared()
                    assert ui()["owner"]=="a"
                    shot("owner-a-again")
                elif scenario=="locale":
                    page.evaluate("d8cSwitch(true)")
                    current_lang="ar" if lang=="fr" else "fr"
                    wait("edit")
                    page.wait_for_function("d=>JSON.parse(d8cRead()).direction===d",
                                           arg="rtl" if current_lang=="ar" else "ltr")
                    cleared()
                    shot("new-language")
                elif scenario=="reload":
                    page.reload(wait_until="load")
                    wait("home")
                    cleared()
                    open_form()
                    shot("reload-empty")
                else:
                    raise AssertionError(scenario)
        final=storage()
        receipt["storageBefore"]=initial
        receipt["storageAfter"]=final
        assert final==initial, (initial,final)
        assert not blocked and not errors and not downloads
        receipt["verdict"]="PASS"
    finally:
        if receipt['verdict'] != 'PASS':
            try:
                receipt['failureState']=ui()
            except Exception:
                receipt['failureStateUnavailable']=True
        receipt.update(blocked=blocked,pageErrors=errors,downloads=downloads)
        records.append(receipt)
        (PROOF/"matrix.json").write_text(json.dumps(records,ensure_ascii=False,indent=2))
        ctx.close()
        print("D8C_UI_CASE",label,receipt["verdict"],flush=True)

with http.server.ThreadingHTTPServer(("127.0.0.1",0),partial(Handler,directory=str(ROOT))) as server:
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser=getattr(pw,ENGINE).launch()
            try:
                for lang in ("fr","ar"):
                    for w,h,large in ((390,844,False),(768,1024,False),(1280,900,False),(390,844,True)):
                        for scenario in ("before","main","category-only"):
                            exercise(browser,f"http://127.0.0.1:{server.server_port}",lang,w,h,large,scenario)
                    for scenario in ("invalid","owner","locale","reload"):
                        exercise(browser,f"http://127.0.0.1:{server.server_port}",lang,390,844,False,scenario)
            finally:
                browser.close()
    finally:
        server.shutdown()
        thread.join()
assert len(records)==32
assert all(r["verdict"]=="PASS" for r in records)
print("D8C_UI_PASS",SOURCE,ENGINE,len(records),flush=True)
