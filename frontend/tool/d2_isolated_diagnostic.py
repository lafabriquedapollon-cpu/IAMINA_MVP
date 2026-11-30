"""D2-only synthetic browser diagnostic. Never qualifies D1/D5 or releases."""
import functools
import http.server
import os
from pathlib import Path
import tempfile
import threading
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from d1_prf_counter_browser_probe import isolated_d2_checks
from h4_egress_guard import (
    NoServiceWorkerScripts, static_request_allowed, attach_direct_transport_guard,
)
from h4_websocket_guard import attach_websocket_guard


class Handler(NoServiceWorkerScripts, http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def run():
    engine = os.environ["D1_PRF_ENGINE"]
    assert engine in ("chromium", "webkit")
    root = Path(os.environ["D2_ISOLATED_WEB"]).resolve()
    assert (root / "source-sha.txt").read_text().strip() == os.environ["EXPECTED_SHA"]
    handler = functools.partial(Handler, directory=str(root))
    blocked = []
    with tempfile.TemporaryDirectory(prefix="d2-only-") as profile, \
            http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as pw:
                ctx = getattr(pw, engine).launch_persistent_context(
                    profile, headless=True, locale="fr-FR",
                    viewport={"width": 390, "height": 844}, service_workers="block")
                def route(r):
                    if static_request_allowed(r.request, (origin,)):
                        r.continue_()
                    else:
                        blocked.append(urlsplit(r.request.url).path)
                        r.abort()
                ctx.route("**/*", route)
                attach_websocket_guard(ctx, blocked)
                attach_direct_transport_guard(ctx, blocked)
                try:
                    # Both cohorts run independently with a fresh document
                    # at each locale entry. Baseline is diagnostic evidence;
                    # experimental cohort has its own explicit required verdict.
                    os.environ["D2_EXPERIMENT_SETTLE_MS"] = "0"
                    baseline = [isolated_d2_checks(ctx, origin, ar) for ar in (False, True)]
                    os.environ["D2_EXPERIMENT_SETTLE_MS"] = "250"
                    outcomes = [isolated_d2_checks(ctx, origin, ar) for ar in (False, True)]
                    print("D2_EXPERIMENT_COMPARE baseline=" + str(baseline) +
                          " settle250=" + str(outcomes), flush=True)
                finally:
                    ctx.close()
                assert not blocked, "D2 diagnostic egress refused"
                assert all(outcomes), "D2 stabilization experiment failed"
                print("D2_SETTLE250_EXPERIMENT_PASS source=" + os.environ["EXPECTED_SHA"] +
                      " engine=" + engine, flush=True)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    run()
