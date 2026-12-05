"""R4 BEFORE: actual MealCapturePanel, synthetic local vault, no product login."""
import hashlib
import http.server
import json
import os
import struct
import threading
import traceback
from functools import partial
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit
from playwright.sync_api import sync_playwright

ROOT = (Path(os.environ["RUNNER_TEMP"]) / "d10-b1-web").resolve()
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d10-b1-proof"
ENGINE = os.environ["D10_ENGINE"]
SHA = os.environ["EXPECTED_SHA"]
BASE = "10e40bf82bd82d40af4ba16283083ad411ae7fcf"
PROOF.mkdir(exist_ok=True)
receipt = {"sha": SHA, "componentBase": BASE, "engine": ENGINE,
           "kind": "BEFORE product component synthetic admission", "cases": [], "verdict": "FAIL"}

class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=ROOT))
threading.Thread(target=server.serve_forever, daemon=True).start()
origin = f"http://127.0.0.1:{server.server_port}"

def run_case(browser, lang, width, height, scale, theme, scenario):
    label = f"{lang}-{width}x{height}-s{scale}-{theme}-{scenario}"
    item = {"id": label, "viewport": [width, height], "lang": lang, "scale": scale,
            "theme": theme, "scenario": scenario, "blocked": [], "errors": [], "frames": [],
            "verdict": "FAIL"}
    receipt["cases"].append(item)
    ctx = browser.new_context(viewport={"width": width, "height": height},
                              device_scale_factor=1, locale=lang,
                              has_touch=width < 600, service_workers="block")
    def guard(route):
        req = route.request
        u = urlsplit(req.url)
        target = (ROOT / unquote(u.path).lstrip("/")).resolve()
        if ((u.scheme, u.netloc) == ("http", urlsplit(origin).netloc)
                and req.method == "GET" and target.is_relative_to(ROOT)
                and (target == ROOT or target.is_file())) or req.url.startswith(("data:", "blob:")):
            route.continue_()
        else:
            item["blocked"].append({"method": req.method, "host": u.netloc, "path": u.path})
            route.abort()
    ctx.route("**/*", guard)
    page = ctx.new_page()
    page.on("pageerror", lambda e: item["errors"].append(str(e)[:1000]))
    page.on("websocket", lambda _: item["blocked"].append({"type": "websocket"}))
    try:
        page.goto(origin + "/?" + urlencode(dict(lang=lang, scale=scale, theme=theme, scenario=scenario)))
        page.wait_for_function("typeof d10PanelRead === 'function' || typeof d10PanelStartupError === 'string'", timeout=90000)
        assert not page.evaluate("typeof d10PanelStartupError === 'string'"), page.evaluate("window.d10PanelStartupError")
        assert page.evaluate("window.isSecureContext && !!crypto.subtle && !!navigator.locks")
        def state():
            return page.evaluate("JSON.parse(d10PanelRead())")
        def wait(admitted):
            page.wait_for_function("""({admitted,seeded}) => {
              const s=JSON.parse(d10PanelRead()); const k=s.keys;
              const f=!!k['meal-favorite-row-egg'];
              const r=Object.keys(k).some(x=>x.startsWith('meal-history-'));
              return s.admitted===admitted && !!k['meal-food-search'] &&
                  f===(admitted&&seeded) && r===(admitted&&seeded);
            }""", arg={"admitted": admitted, "seeded": scenario != "empty"}, timeout=30000)
        def shot(name, admitted):
            wait(admitted)
            page.wait_for_load_state("networkidle")
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
            s = state()
            assert s["errors"] == 0 and s["enabledHint"] is False and s["selected"] == [], s
            assert s["direction"] == ("rtl" if lang == "ar" else "ltr") and s["scale"] == scale, s
            assert not any(k.startswith("meal-habitual-") for k in s["keys"]), s
            assert not item["blocked"] and not item["errors"], item
            path = PROOF / f"{label}-{name}.png"
            page.screenshot(path=str(path), animations="disabled", timeout=20000)
            raw = path.read_bytes()
            assert raw[:8] == b"\x89PNG\r\n\x1a\n"
            assert struct.unpack(">II", raw[16:24]) == (width, height)
            item["frames"].append({"file": path.name, "sha256": hashlib.sha256(raw).hexdigest(),
                                   "state": name, "observation": s})
        shot("admitted-off", True)
        assert page.evaluate("d10PanelAdmission(false)")
        shot("locked", False)
        assert page.evaluate("d10PanelAdmission(true)")
        wait(True)
        assert state()["enabledHint"] is False
        item["verdict"] = "PASS"
        print("PASS", label, flush=True)
    except Exception:
        item["failure"] = traceback.format_exc()
        print(item["failure"], flush=True)
    finally:
        ctx.close()

try:
    with sync_playwright() as p:
        browser = getattr(p, ENGINE).launch()
        receipt["browserVersion"] = browser.version
        cases = [(lang,w,h,1,"light","history")
                 for lang in ("fr","en","ar") for w,h in ((390,844),(768,1024),(1280,900))]
        cases += [(lang,390,844,1,"dark","history") for lang in ("fr","en","ar")]
        cases += [(lang,390,844,2,"light","history") for lang in ("fr","en","ar")]
        cases += [(lang,390,844,1,"light","empty") for lang in ("fr","en","ar")]
        for case in cases:
            run_case(browser,*case)
        browser.close()
        assert len(receipt["cases"]) == 18 and all(c["verdict"]=="PASS" for c in receipt["cases"])
        assert sum(len(c["frames"]) for c in receipt["cases"]) == 36
        receipt["verdict"] = "PASS"
finally:
    server.shutdown()
    (PROOF/"receipt.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")
print("VERDICT",receipt["verdict"],flush=True)
