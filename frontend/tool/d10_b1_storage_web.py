"""Synthetic browser test of actual FlutterSecureStorage, not product auth."""
import hashlib
import http.server
import json
import os
import traceback
from functools import partial
from pathlib import Path
from threading import Thread
from urllib.parse import unquote, urlsplit
from playwright.sync_api import sync_playwright

ROOT = (Path(os.environ["RUNNER_TEMP"]) / "d10-b1-web").resolve()
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d10-b1-proof"
ENGINE = os.environ["D10_ENGINE"]
receipt = {"sha": os.environ["EXPECTED_SHA"], "engine": ENGINE,
           "admission": "synthetic", "storage": "FlutterSecureStorage",
           "checks": [], "blocked": [], "errors": []}
PROOF.mkdir(exist_ok=True)
server = http.server.ThreadingHTTPServer(
    ("127.0.0.1", 0), partial(http.server.SimpleHTTPRequestHandler, directory=ROOT))
Thread(target=server.serve_forever, daemon=True).start()
origin = f"http://127.0.0.1:{server.server_port}"

def record(name, ok, **details):
    receipt["checks"].append({"name": name, "pass": bool(ok), **details})
    print("PASS" if ok else "FAIL", name, flush=True)
    assert ok, name

def cmd(page, op, expected_ok=True, **kwargs):
    result = page.evaluate(
        """async request => JSON.parse(await window.d10StorageCommand(JSON.stringify(request)))""",
        {"op": op, **kwargs})
    assert result["ok"] == expected_ok, (op, result)
    return result

def ready(page):
    page.goto(origin + "/")
    locale = page.evaluate("() => ({language: navigator.language, languages: navigator.languages, canonical: Intl.getCanonicalLocales(navigator.languages)})")
    receipt.setdefault("localeChecks", []).append(locale)
    assert locale["language"] in ("fr", "fr-FR") and locale["canonical"] == [locale["language"]], locale
    page.wait_for_function("typeof window.d10StorageCommand === 'function'", timeout=90000)
    assert page.evaluate("window.isSecureContext"), "secure context required"
    assert page.evaluate("Boolean(window.crypto && window.crypto.subtle)"), "WebCrypto unavailable"

def snap(page, name):
    image = page.screenshot(path=str(PROOF / (name + ".png")))
    receipt.setdefault("screenshots", []).append({
        "file": name + ".png", "sha256": hashlib.sha256(image).hexdigest()})

try:
    with sync_playwright() as p:
        browser = getattr(p, ENGINE).launch()
        receipt["browserVersion"] = browser.version
        ctx = browser.new_context(viewport={"width": 390, "height": 844},
                                  device_scale_factor=1, locale="fr",
                                  service_workers="block")
        def guard(route):
            req = route.request
            u = urlsplit(req.url)
            target = (ROOT / unquote(u.path).lstrip("/")).resolve()
            if ((u.scheme, u.netloc) == ("http", urlsplit(origin).netloc)
                    and req.method == "GET" and target.is_relative_to(ROOT)
                    and (target == ROOT or target.is_file())) or req.url.startswith(("data:", "blob:")):
                route.continue_()
            else:
                receipt["blocked"].append({"method": req.method, "type": req.resource_type, "host": u.netloc, "path": u.path[:240]})
                route.abort()
        ctx.route("**/*", guard)
        def new_page():
            page = ctx.new_page()
            page.on("pageerror", lambda error: receipt["errors"].append(str(error)[:1000]))
            page.on("console", lambda msg: receipt.setdefault("consoleErrors", []).append(msg.text[:1000]) if msg.type == "error" else None)
            page.on("websocket", lambda _: receipt["blocked"].append({"type": "websocket"}))
            ready(page)
            return page
        a = new_page()
        cmd(a, "seedLegacy")
        cmd(a, "open", owner="A")
        record("legacy not imported / default OFF",
               cmd(a, "load")["value"] == [] and not cmd(a, "status")["enabled"])
        cmd(a, "save", ids=["rice", "invalid"])
        cmd(a, "enable")
        record("explicit A ON and valid favorites", cmd(a, "status")["enabled"]
               and cmd(a, "load")["value"] == ["rice"])
        snap(a, "a-on")
        b = new_page()
        cmd(b, "open", owner="B")
        record("same-origin B cannot read A favorites or ON",
               cmd(b, "load")["value"] == [] and not cmd(b, "status")["enabled"])
        cmd(b, "save", ids=["baghrir"])
        cmd(b, "enable")
        cmd(a, "revoke")
        a.wait_for_timeout(500)
        record("A revoke does not disable B", cmd(b, "status")["enabled"])
        cmd(b, "revoke")
        record("simultaneous A B isolated", cmd(a, "load")["value"] == ["rice"]
               and cmd(b, "load")["value"] == ["baghrir"])
        cmd(a, "open", owner="B")
        record("same tab A to B", cmd(a, "load")["value"] == ["baghrir"]
               and not cmd(a, "status")["enabled"])
        cmd(a, "open", owner="A")
        record("same tab B to A", cmd(a, "load")["value"] == ["rice"]
               and not cmd(a, "status")["enabled"])
        cmd(a, "enable")
        ready(a)
        cmd(a, "open", owner="A")
        record("reload persists favorites not ON", cmd(a, "load")["value"] == ["rice"]
               and not cmd(a, "status")["enabled"])
        cmd(a, "enable")
        cmd(a, "revoke")
        record("same-tab revocation", not cmd(a, "status")["enabled"])
        ready(a)
        cmd(a, "open", owner="A")
        record("OFF survives reload", not cmd(a, "status")["enabled"])
        cmd(a, "enable")
        cmd(a, "lock")
        record("lock stops ON and denies reads", not cmd(a, "status")["enabled"]
               and not cmd(a, "load", expected_ok=False)["ok"])
        cmd(a, "open", owner="A")
        record("new admission OFF", not cmd(a, "status")["enabled"])
        record("legacy untouched", cmd(a, "checkLegacy")["value"] is True)
        # Deliberately distinct requirement: no global revocation claim from
        # per-session semantics. Record observed same-owner behavior and fail
        # the release gate if a second tab remains ON after revoke.
        cmd(b, "open", owner="A")
        cmd(a, "enable")
        cmd(b, "enable")
        cmd(a, "revoke")
        try:
            b.wait_for_function("""async () => !JSON.parse(await window.d10StorageCommand(JSON.stringify({op:"status"}))).enabled""", timeout=5000)
        except Exception as error:
            receipt["crossTabWaitError"] = str(error)[:1000]
        other_enabled = cmd(b, "status")["enabled"]
        receipt["crossTabRevocation"] = {
            "otherTabStillEnabled": other_enabled,
            "verdict": "FAIL" if other_enabled else "PASS"}
        snap(a, "a-revoked")
        snap(b, "other-tab-after-revoke")
        cmd(b, "revoke")
        record("both tabs individually revoked",
               not cmd(a, "status")["enabled"] and not cmd(b, "status")["enabled"])
        # Record both gates, even if one fails.
        network_ok = not receipt["blocked"] and not receipt["errors"]
        receipt["checks"].extend([
            {"name": "no external traffic or page errors", "pass": network_ok},
            {"name": "cross-tab revoke gate", "pass": not other_enabled},
        ])
        assert network_ok and not other_enabled, ("network/cross-tab", network_ok, other_enabled)
        receipt["verdict"] = "PASS"
        ctx.close()
        browser.close()
except Exception:
    receipt["verdict"] = "FAIL"
    receipt["failure"] = traceback.format_exc()
    raise
finally:
    (PROOF / "receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    server.shutdown()
