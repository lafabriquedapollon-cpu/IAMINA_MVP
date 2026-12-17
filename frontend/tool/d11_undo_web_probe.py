"""Real Chromium/WebKit, scoped Drift Web, real loopback HTTP only."""
import http.server, json, os, threading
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
                context = browser.new_context(viewport={"width":390,"height":844}, service_workers="block")
                blocked = []
                diagnostics = []
                stages = []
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
                page.on("response", lambda res: diagnostics.append(str(res.status) + ":" + safe_url(res.url)) if res.status >= 400 else None)
                try:
                    page.goto(origin + "/", wait_until="load", timeout=60000)
                    page.wait_for_function("document.title === 'D11_UNDO_PASS' || document.title.startsWith('D11_UNDO_FAIL:')", timeout=90000)
                    result = page.title()
                    assert result == "D11_UNDO_PASS", (engine, result)
                    assert stages == ["fixture"]
                    assert not blocked, "Unexpected external egress"
                except Exception:
                    print("D11_UNDO_BROWSER_DIAGNOSTICS", engine, json.dumps({"blocked": blocked, "events": diagnostics, "title": page.title(), "fixture_delivered": bool(stages)}), flush=True)
                    raise
                print("D11_UNDO_BROWSER_PASS", engine, flush=True)
                context.close()
                browser.close()
    finally:
        server.shutdown()
        thread.join()
print("D11_UNDO_WEB_PASS 2/2")
