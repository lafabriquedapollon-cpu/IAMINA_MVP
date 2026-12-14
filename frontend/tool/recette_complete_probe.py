"""Loopback-only real-widget visual smoke. Never a hosted release gate."""
import contextlib
import functools
import http.server
import io
import json
import os
import pathlib
import threading
import time
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import sync_playwright

root = pathlib.Path(os.environ["RECETTE_WEB"]).resolve()
proof = pathlib.Path(os.environ["RECETTE_PROOF"]).resolve()
proof.mkdir(parents=True, exist_ok=True)
engine = os.environ["RECETTE_ENGINE"]
mode = os.environ.get("RECETTE_CASES", "all")
assert mode in ("all", "refusal-only", "bootstrap-refusal")
CSP = ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval' 'unsafe-inline'; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; "
       "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'none'")
api_hits = []

class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        super().end_headers()
    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith("/api") or path.startswith("/auth"):
            api_hits.append(path)
            self.send_error(403)
            return
        super().do_GET()
    def do_POST(self):
        api_hits.append(urlsplit(self.path).path)
        self.send_error(403)
    def log_message(self, *_):
        pass

server = http.server.ThreadingHTTPServer(
    ("127.0.0.1", 0), functools.partial(Handler, directory=str(root)))
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
origin = f"http://127.0.0.1:{server.server_port}"
results = []
routes = [
    ("/dashboard", "dashboard"),
    ("/journal", "journal"),
    ("/summary", "reports"),
    ("/settings", "settings"),
    ("/ajouter?focus=meal", "add"),
    ("/onboarding", "onboarding"),
    ("/companion", "companion"),
]

def snapshot(page, name):
    data = page.screenshot(path=str(proof / (name + ".png")))
    image = Image.open(io.BytesIO(data)).convert("RGB")
    # A blank renderer cannot pass by exposing DOM semantics alone.
    reduced = image.resize((100, 100))
    assert len(reduced.getcolors(maxcolors=10001) or []) >= 12, "near-blank render"

def audit_state(page, expected, locale, path):
    page.wait_for_function(
        """screen => typeof window.iaminaRecetteRead === 'function' &&
           JSON.parse(window.iaminaRecetteRead()).screens.includes(screen)""",
        arg=expected, timeout=45000)
    page.wait_for_timeout(1200)
    state = page.evaluate("JSON.parse(window.iaminaRecetteRead())")
    assert expected in state["screens"], state
    assert state["route"] == path.split("?")[0], state
    assert state["locale"] == locale, state
    assert state["audit"] and state["syntheticDb"], state
    assert state["scope"] == "amina_vault_v1_audit", state
    assert not state["remote"] and not state["clinicalTransport"], state
    assert not state["mealAdmitted"] and not state["authRequests"], state
    assert not state["errors"], state
    if expected == "dashboard":
        assert "shell" in state["screens"], state
        assert "assets/images/iamina_logo_horizontal.png" in state["logos"], state
    return state

try:
    with sync_playwright() as playwright:
        browser = getattr(playwright, engine).launch(headless=True)
        for locale in (("fr", "ar") if mode in ("all", "bootstrap-refusal") else ()):
            for route, name in (routes if mode == "all" else routes[:1]):
                case = f"{engine}-{locale}-{name}"
                ctx = browser.new_context(
                    viewport={"width": 390, "height": 844},
                    locale="ar-MA" if locale == "ar" else "fr-MA",
                    service_workers="block",
                )
                external, errors = [], []
                def request_guard(request_route):
                    url = request_route.request.url
                    if url.startswith(origin + "/") or url.startswith(("data:", "blob:")):
                        request_route.continue_()
                    else:
                        external.append(urlsplit(url).hostname or "non-http")
                        request_route.abort()
                ctx.route("**/*", request_guard)
                page = ctx.new_page()
                page.on("pageerror", lambda exc: errors.append(str(exc)[:300]))
                record = {"case": case, "route": route, "status": "FAIL"}
                try:
                    response = page.goto(origin + "/?audit=visual-cert&lang=" + locale + "#" + route,
                                         wait_until="domcontentloaded", timeout=30000)
                    assert response and response.status == 200
                    record["state"] = audit_state(page, name, locale, route)
                    snapshot(page, case)
                    assert not external and not errors and not api_hits, (external, errors, api_hits)
                    record["status"] = "PASS"
                except Exception as exc:
                    record["error"] = str(exc)[:1000]
                    with contextlib.suppress(Exception):
                        page.screenshot(path=str(proof / (case + "-failure.png")))
                finally:
                    record["external"] = external
                    record["page_errors"] = errors
                    results.append(record)
                    ctx.close()
                    print(case, record["status"], flush=True)
        # Refusal without the audit marker. Assert actual widget geometry,
        # visible pixels and absence of the admitted probe or vault requests.
        for browser_locale in (None, "fr-MA", "ar-MA"):
            options = {} if browser_locale is None else {"locale": browser_locale}
            ctx = browser.new_context(viewport={"width": 390, "height": 844},
                                      device_scale_factor=1, service_workers="block", **options)
            external, requests, errors = [], [], []
            def refuse_request_guard(request_route):
                url = request_route.request.url
                requests.append(urlsplit(url).path)
                if url.startswith(origin + "/") or url.startswith(("data:", "blob:")):
                    request_route.continue_()
                else:
                    external.append(urlsplit(url).hostname or "non-http")
                    request_route.abort()
            ctx.route("**/*", refuse_request_guard)
            page = ctx.new_page()
            page.on("pageerror", lambda exc: errors.append(str(exc)[:300]))
            record = {"case": engine + "-refused-no-audit-" + (browser_locale or "default"), "status": "FAIL"}
            try:
                response = page.goto(origin + "/", wait_until="domcontentloaded", timeout=30000)
                assert response and response.status == 200
                record["navigator"] = page.evaluate("({language: navigator.language, languages: Array.from(navigator.languages)})")
                label = page.locator("#recette-refusal-label")
                label.wait_for(state="visible", timeout=10000)
                assert label.inner_text() == "RECETTE_REFUSEE"
                state = label.evaluate("""el => {
                  const r = el.getBoundingClientRect();
                  return {text:el.textContent,x:r.x,y:r.y,width:r.width,height:r.height};
                }""")
                page.wait_for_timeout(800)
                record["refusal_widget"] = state
                assert state["text"] == "RECETTE_REFUSEE"
                x, y, w, h = [state[key] for key in ("x", "y", "width", "height")]
                assert w > 0 and h > 0 and x >= 0 and y >= 0 and x+w <= 390 and y+h <= 844, state
                assert page.evaluate("typeof window.iaminaRecetteRead") == "undefined"
                assert page.evaluate("typeof window.iaminaRecetteRefusal") == "undefined"
                data = page.screenshot(path=str(proof / (record["case"] + ".png")))
                image = Image.open(io.BytesIO(data)).convert("L")
                crop = image.crop((int(x), int(y), int(x+w+1), int(y+h+1)))
                histogram = crop.histogram()
                dark, light = sum(histogram[:100]), sum(histogram[180:])
                record["refusal_pixels"] = {"dark": dark, "light": light}
                assert dark >= 10 and light >= 10, "refusal text area has no visible contrast"
                forbidden = [p for p in requests if p.startswith(("/api", "/auth")) or
                             p.endswith(("sqlite3.wasm", "drift_worker.js", "flutter_bootstrap.js", "main.dart.js", "iamina_app_lock.js", "iamina_service_worker.js")) or p.startswith("/canvaskit/")]
                assert not external and not errors and not api_hits and not forbidden, (external, errors, api_hits, forbidden)
                record["status"] = "PASS"
            except Exception as exc:
                record["error"] = str(exc)[:1000]
                with contextlib.suppress(Exception):
                    page.screenshot(path=str(proof / (record["case"] + "-failure.png")))
            finally:
                record["external"] = external
                record["page_errors"] = errors
                record["requests"] = requests
                results.append(record)
                print(record["case"], record["status"], json.dumps(record, ensure_ascii=False), flush=True)
                ctx.close()
        browser.close()
finally:
    server.shutdown()
    (proof / "matrix.json").write_text(json.dumps(
        {"engine": engine, "api_hits": api_hits, "cases": results},
        indent=2, ensure_ascii=False))
expected_count = {"refusal-only": 3, "bootstrap-refusal": 5, "all": 17}[mode]
assert len(results) == expected_count and all(r["status"] == "PASS" for r in results) and not api_hits, results
print("RECETTE_LOCAL_BOOTSTRAP_REFUSAL_PASS" if mode == "bootstrap-refusal" else ("RECETTE_LOCAL_REFUSAL_PASS" if mode == "refusal-only" else "RECETTE_LOCAL_REAL_UI_PASS"), engine, len(results), flush=True)
