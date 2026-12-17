"""Real Chromium/WebKit, scoped Drift Web, real loopback HTTP only."""
import http.server, json, os, threading, time
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

root = Path(os.environ["RUNNER_TEMP"]) / "d11-undo-web"
fixtures = json.loads(Path(os.environ["D11_TOKEN_FILE"]).read_text())
class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()
with http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(root))) as server:
    origin = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            for engine in ("chromium", "webkit"):
                browser = getattr(pw, engine).launch()
                locale = {"chromium": "fr-FR", "webkit": "ar-MA"}[engine]
                zone = {"chromium": "Europe/Paris", "webkit": "Africa/Casablanca"}[engine]
                context = browser.new_context(viewport={"width":390,"height":844}, service_workers="block", locale=locale, timezone_id=zone)
                blocked = []
                diagnostics = []
                stages = []
                batch_status = []
                def safe_url(url):
                    parsed = urlsplit(url)
                    return parsed.scheme + '://' + parsed.netloc + parsed.path
                def guard(route):
                    url = route.request.url
                    if url == origin + "/__d11_undo_fixture" and route.request.method == "GET":
                        if "fixture" in stages:
                            route.abort()
                            return
                        stages.append("fixture")
                        route.fulfill(status=200, content_type="application/json",
                                      headers={"Cache-Control":"no-store"},
                                      body=json.dumps(fixtures[engine]))
                    elif (url.startswith(origin + "/") or url.startswith("http://127.0.0.1:8000/api/v1/") or url.startswith(("blob:", "data:"))):
                        route.continue_()
                    else:
                        blocked.append(safe_url(url))
                        route.abort()
                context.route("**/*", guard)
                page = context.new_page()
                # Validate real browser language before loading Flutter or handing over fixture.
                actual = page.evaluate("() => ({language: navigator.language, languages: Array.from(navigator.languages), canonical: Intl.getCanonicalLocales(navigator.languages)})")
                assert actual["language"] == locale and actual["canonical"], (engine, actual)
                print("D11_UNDO_LOCALE_PREFLIGHT", engine, json.dumps(actual), flush=True)
                # Record only categories and route paths, never bearer or body.
                def page_error(error):
                    # Before fixture delivery, startup errors cannot contain
                    # credentials from the fixture. Afterwards only log type.
                    if "fixture" not in stages:
                        message = str(error)[:300]
                        for value in fixtures[engine].values():
                            if isinstance(value, str):
                                message = message.replace(value, "[redacted]")
                        diagnostics.append("startup:" + message)
                    else:
                        diagnostics.append("pageerror_after_fixture")
                page.on("pageerror", page_error)
                page.on("console", lambda m: diagnostics.append("console:" + m.type) if m.type == "error" else None)
                page.on("requestfailed", lambda req: diagnostics.append("failed:" + safe_url(req.url)))
                def observe_response(res):
                    if safe_url(res.url) == "http://127.0.0.1:8000/api/v1/logs/batch":
                        batch_status.append(res.status)
                    if res.status >= 400:
                        diagnostics.append(str(res.status) + ":" + safe_url(res.url))
                page.on("response", observe_response)
                try:
                    page.goto(origin + "/", wait_until="load", timeout=60000)
                    deadline = time.monotonic() + 90
                    while True:
                        result = page.title()
                        assert not any(event.startswith("startup:") or event == "pageerror_after_fixture" for event in diagnostics), "Browser exception"
                        assert not blocked, "Unexpected external egress"
                        if result == "D11_UNDO_PASS" or result.startswith("D11_UNDO_FAIL:"):
                            break
                        assert time.monotonic() < deadline, "Undo probe did not reach terminal stage"
                        page.wait_for_timeout(100)
                    assert page.evaluate("document.documentElement.lang") == locale
                    assert result == "D11_UNDO_PASS", (engine, result)
                    assert stages == ["fixture"]
                    assert batch_status == [200], (engine, batch_status)
                    assert not blocked, "Unexpected external egress"
                except Exception:
                    print("D11_UNDO_BROWSER_DIAGNOSTICS", engine, json.dumps({"blocked": blocked, "events": diagnostics, "title": page.title(), "fixture_delivered": bool(stages), "batch_status": batch_status}), flush=True)
                    raise
                print("D11_UNDO_BROWSER_PASS", engine, flush=True)
                context.close()
                browser.close()
    finally:
        server.shutdown()
        thread.join()
print("D11_UNDO_WEB_PASS 2/2")
