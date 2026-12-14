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
        for locale in ("fr", "ar"):
            for route, name in routes:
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
        # Refusal without the audit marker, on the same loopback server.
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, service_workers="block")
        page = ctx.new_page()
        record = {"case": engine + "-refused-no-audit", "status": "FAIL"}
        try:
            page.goto(origin + "/", wait_until="domcontentloaded", timeout=30000)
            page.get_by_text("RECETTE_REFUSEE", exact=True).wait_for(timeout=45000)
            assert page.evaluate("typeof window.iaminaRecetteRead") == "undefined"
            page.screenshot(path=str(proof / (record["case"] + ".png")))
            record["status"] = "PASS"
        except Exception as exc:
            record["error"] = str(exc)[:1000]
        finally:
            results.append(record)
            ctx.close()
            browser.close()
finally:
    server.shutdown()
    (proof / "matrix.json").write_text(json.dumps(
        {"engine": engine, "api_hits": api_hits, "cases": results},
        indent=2, ensure_ascii=False))
assert len(results) == 15 and all(r["status"] == "PASS" for r in results) and not api_hits, results
print("RECETTE_LOCAL_REAL_UI_PASS", engine, len(results), flush=True)
