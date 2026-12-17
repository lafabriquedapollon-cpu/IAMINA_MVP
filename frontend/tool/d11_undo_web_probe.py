"""Real Chromium/WebKit, scoped Drift Web, real loopback HTTP only."""
import http.server, json, os, threading
from functools import partial
from pathlib import Path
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
                def guard(route):
                    url = route.request.url
                    if (url.startswith(origin + "/") or url.startswith("http://127.0.0.1:8000/api/v1/") or url.startswith(("blob:", "data:"))):
                        route.continue_()
                    else:
                        blocked.append(True)
                        route.abort()
                context.route("**/*", guard)
                page = context.new_page()
                page.goto(origin)
                page.wait_for_function("window.d11UndoResult === 'READY'", timeout=60000)
                page.evaluate("data => d11UndoRun(JSON.stringify(data))", fixtures[engine])
                page.wait_for_function("window.d11UndoResult !== 'READY'", timeout=90000)
                result = page.evaluate("window.d11UndoResult")
                assert result == "PASS", (engine, result)
                assert not blocked, "Unexpected external egress"
                print("D11_UNDO_BROWSER_PASS", engine, flush=True)
                context.close()
                browser.close()
    finally:
        server.shutdown()
        thread.join()
print("D11_UNDO_WEB_PASS 2/2")
