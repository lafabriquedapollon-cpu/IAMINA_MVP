"""Real browser proof of synthetic D8-B fixture; no patient/product route."""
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

ENGINE = os.environ["D8B_ENGINE"]
SOURCE = os.environ["EXPECTED_SHA"]
ROOT = Path(os.environ["D8B_WEB"]).resolve()
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d8-b-proof"
PROOF.mkdir(exist_ok=True)
assert ENGINE in ("chromium", "webkit") and (ROOT / "index.html").is_file()

class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

EXPECTED = {
    "down": ("80.500 kg", "79.125 kg", "−1.375 kg"),
    "up": ("80.500 kg", "81.375 kg", "+0.875 kg"),
    "equal": ("80.500 kg", "80.500 kg", "0.000 kg"),
    "empty": None, "single": None, "conflict": None, "invalid": None, "scope": None,
}
records = []

def exercise(browser, origin, lang, w, h, large, scenario, before):
    label = f"{ENGINE}-{lang}-{w}x{h}-scale{2 if large else 1}-{scenario}-{'before' if before else 'after'}"
    receipt = dict(source_sha=SOURCE, engine=ENGINE, browser_version=browser.version,
                   case=label, frames=[], states={}, verdict="FAIL")
    ctx = browser.new_context(viewport={"width": w, "height": h},
        device_scale_factor=1, locale=lang, has_touch=w < 600, service_workers="block")
    blocked, errors, downloads = [], [], []
    def route_guard(route):
        req = route.request
        u = urlsplit(req.url)
        allowed = req.url.startswith(origin + "/") and req.method == "GET"
        static = (u.path == "/" or (ROOT / u.path.lstrip("/")).is_file())
        if (allowed and static) or req.url.startswith(("data:", "blob:")):
            route.continue_()
        else:
            blocked.append(u.path)
            route.abort()
    ctx.route("**/*", route_guard)
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("download", lambda d: downloads.append(d.suggested_filename))
    def ui():
        return page.evaluate("JSON.parse(d8bRead())")
    def wait(key, present=True):
        page.wait_for_function("([k,p])=>typeof d8bRead==='function'&&Boolean(JSON.parse(d8bRead())[k])===p",
                               arg=[key,present], timeout=20000)
    def validate(state):
        assert not state["errors"], state["errors"]
        assert state["direction"] == ("rtl" if lang == "ar" else "ltr")
        assert state["scale"] == (2 if large else 1)
        for t in state["texts"]:
            assert not t["exceeded"], t
            assert t["x"] >= -1 and t["x"] + t["w"] <= w + 1, t
    def shot(stage):
        state = ui()
        validate(state)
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
        for _ in range(16):
            r = ui()[key]
            x, y = r["x"]+r["w"]/2, r["y"]+r["h"]/2
            viewport = ui()["scroll"]
            top = max(0, viewport["y"])
            bottom = min(h, viewport["y"]+viewport["h"])
            if top+8 <= r['y'] and r['y']+r['h'] <= bottom-8:
                break
            page.mouse.move(w/2,(top+bottom)/2)
            page.mouse.wheel(0, max(-400,min(400,y-(top+bottom)/2)))
            page.wait_for_timeout(150)
        assert 0 < x < w and top+8 <= r['y'] and r['y']+r['h'] <= bottom-8, (key,r)
        return x, y
    def click(key):
        x, y = reveal(key)
        if w < 600:
            page.touchscreen.tap(x,y)
        else:
            page.mouse.click(x,y)
    try:
        page.goto(origin + "/?" + urlencode(dict(lang=lang, large=int(large),
                   before=int(before), case=scenario)), wait_until="load")
        wait("home")
        assert ("open" in ui()) != before
        shot("settings")
        if not before:
            if w >= 600 and not large:
                # Actual keyboard traversal/activation, not a direct widget callback.
                for _ in range(8):
                    page.keyboard.press("Tab")
                    if ui()["open"]["focused"]:
                        break
                assert ui()["open"]["focused"], "keyboard focus not reached"
                shot("keyboard-focus")
                page.keyboard.press("Enter")
            else:
                click("open")
            wait("detail")
            wait("result-message")
            state = ui()
            keys = ("first-date","first-value","last-date","last-value","delta")
            expected = EXPECTED[scenario]
            if expected is not None:
                assert tuple(state[k]["text"] for k in ("first-value","last-value","delta")) == expected
                assert state["first-date"]["text"] == "2026-11-01"
                assert state["last-date"]["text"] == "2026-12-01"
                assert all(state[k]["direction"] == "ltr" for k in keys)
            else:
                assert not any(k in state for k in keys)
                msg = ("لا توجد قياسات مؤرخة كافية لعرض الفرق." if lang=="ar" else
                       "Pas assez de mesures datées pour afficher un écart.") if scenario in ("empty","single") else (
                       "لا تسمح القياسات بإجراء مقارنة موثوقة." if lang=="ar" else
                       "Les mesures ne permettent pas une comparaison fiable.")
                assert state["result-message"]["text"] == msg
            shot("detail")
            if expected is not None:
                reveal("delta")
                shot("measured-delta")
            click("back")
            wait("home")
            wait("detail",False)
            shot("returned")
            click("open")
            wait("detail")
            assert ui()["result-message"]["text"] == state["result-message"]["text"]
            assert (ui().get("delta") or {}).get("text") == (state.get("delta") or {}).get("text")
            shot("reopened")
        assert not blocked and not errors and not downloads, (blocked,errors,downloads)
        receipt["verdict"] = "PASS"
    finally:
        receipt.update(blocked=blocked,pageErrors=errors,downloads=downloads)
        records.append(receipt)
        (PROOF/"matrix.json").write_text(json.dumps(records,ensure_ascii=False,indent=2))
        ctx.close()
        print("D8B_UI_CASE",label,receipt["verdict"],flush=True)

with http.server.ThreadingHTTPServer(("127.0.0.1",0),partial(Handler,directory=str(ROOT))) as server:
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser=getattr(pw,ENGINE).launch()
            try:
                for lang in ("fr","ar"):
                    for w,h,large in ((390,844,False),(768,1024,False),(1280,900,False),(390,844,True)):
                        exercise(browser,f"http://127.0.0.1:{server.server_port}",lang,w,h,large,"down",True)
                        for scenario in EXPECTED if w==390 and not large else ("down","empty"):
                            exercise(browser,f"http://127.0.0.1:{server.server_port}",lang,w,h,large,scenario,False)
            finally:
                browser.close()
    finally:
        server.shutdown()
        thread.join()
assert len(records)==36, len(records)
assert all(r["verdict"]=="PASS" for r in records)
print("D8B_UI_PASS",SOURCE,ENGINE,len(records),flush=True)
