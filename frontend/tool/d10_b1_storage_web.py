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
    if ENGINE == "chromium":
        # Headed Chromium may not render a background tab's compositor.
        # All snapshots occur outside the frozen observation interval.
        page.bring_to_front()
        page.wait_for_function("document.visibilityState === 'visible'", timeout=5000)
    image = page.screenshot(path=str(PROOF / (name + ".png")))
    receipt.setdefault("screenshots", []).append({
        "file": name + ".png", "sha256": hashlib.sha256(image).hexdigest()})

try:
    with sync_playwright() as p:
        if ENGINE == 'chromium':
            browser = p.chromium.launch(headless=False, ignore_default_args=[
                '--disable-backgrounding-occluded-windows',
                '--disable-renderer-backgrounding',
                '--disable-background-timer-throttling',
            ])
        else:
            browser = getattr(p, ENGINE).launch()
        receipt['browserMode'] = 'headed-xvfb' if ENGINE == 'chromium' else 'headless'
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
        cmd(a, "add", id="rice")
        cmd(a, "add", id="invalid", expected_ok=False)
        cmd(a, "save", ids=[], expected_ok=False)
        cmd(a, "enable")
        record("explicit A ON and valid favorites", cmd(a, "status")["enabled"]
               and cmd(a, "load")["value"] == ["rice"])
        snap(a, "a-on")
        b = new_page()
        cmd(b, "open", owner="B")
        record("same-origin B cannot read A favorites or ON",
               cmd(b, "load")["value"] == [] and not cmd(b, "status")["enabled"])
        cmd(b, "add", id="baghrir")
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
        # R5: distinguish actual Chromium freeze from an injected missed
        # notification. WebKit has no CDP lifecycle control in this harness.
        lifecycle = {"realFreeze": "NOT_RUN", "missedSignal": "NOT_RUN"}
        receipt["lifecycle"] = lifecycle
        def extra_gate(name, ok, **details):
            receipt["checks"].append({"name": name, "pass": bool(ok), **details})
            print("PASS" if ok else "FAIL", name, flush=True)

        if ENGINE == "chromium":
            # CDP acknowledgement alone is not evidence of a frozen renderer.
            # Independent same-origin observer A measures synthetic timer
            # progress of B without evaluating anything in B during freeze.
            session = ctx.new_cdp_session(b)
            b.bring_to_front()
            b.evaluate("""() => {
                window.__d10Lifecycle = [];
                document.addEventListener('freeze', () => window.__d10Lifecycle.push('freeze'));
                document.addEventListener('resume', () => window.__d10Lifecycle.push('resume'));
                localStorage.setItem('d10.qa.heartbeat', '0');
                let tick = 0;
                window.__d10Heartbeat = setInterval(() => {
                    localStorage.setItem('d10.qa.heartbeat', String(++tick));
                }, 50);
            }""")
            def heartbeat():
                return a.evaluate("Number(localStorage.getItem('d10.qa.heartbeat'))")
            cmd(a, "enable")
            cmd(b, "enable")
            assert cmd(a, "status")["enabled"] and cmd(b, "status")["enabled"]
            # Playwright v1.55.0 crPage.ts enables focus emulation by default.
            # Disable it only on the target of the lifecycle experiment.
            session.send("Emulation.setFocusEmulationEnabled", {"enabled": False})
            a.bring_to_front()
            a.wait_for_timeout(1000)
            hidden_before_freeze = b.evaluate("document.visibilityState")
            baseline_start = heartbeat()
            a.wait_for_timeout(3000)
            baseline_end = heartbeat()
            session.send("Page.setWebLifecycleState", {"state": "frozen"})
            try:
                a.wait_for_timeout(250)
                frozen_start = heartbeat()
                cmd(a, "revoke")
                a.wait_for_timeout(2200)
                frozen_end = heartbeat()
            finally:
                session.send("Page.setWebLifecycleState", {"state": "active"})
                b.bring_to_front()
            resumed = cmd(b, "status")
            a.wait_for_timeout(1500)
            resumed_end = heartbeat()
            events = b.evaluate("window.__d10Lifecycle")
            b.evaluate("""() => {
                clearInterval(window.__d10Heartbeat);
                localStorage.removeItem('d10.qa.heartbeat');
            }""")
            # This attests CDP-induced renderer task suspension, not an OS
            # process kill or iOS lifecycle. Preserve lifecycle event evidence.
            paused = (hidden_before_freeze == 'hidden' and
                      baseline_end - baseline_start >= 2 and
                      frozen_end == frozen_start and resumed_end - frozen_end >= 2)
            off = not resumed["enabled"]
            lifecycle["realFreeze"] = {
                "mechanism": "headed Chromium hidden tab CDP freeze with independent timer observer",
                "visibilityBeforeFreeze": hidden_before_freeze,
                "focusEmulationDisabled": True,
                "events": events, "firstObservedEnabled": resumed["enabled"],
                "baselineStart": baseline_start, "baselineEnd": baseline_end,
                "frozenStart": frozen_start, "frozenEnd": frozen_end,
                "resumedEnd": resumed_end, "frozenObservationMsMinimum": 2200,
                "timerSuspensionAttested": paused,
                "verdict": "PASS" if paused and off else "FAIL",
            }
            extra_gate("Chromium renderer freeze/resume after peer revoke",
                       paused and off)
            session.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
            session.detach()
            cmd(b, "revoke")
        else:
            lifecycle["realFreeze"] = {
                "verdict": "NOT_RUN", "reason": "No CDP lifecycle control for WebKit"}
        # Drop only the stop callback, not storage or the channel itself.
        # This is fault injection, not a claim of actual OS suspension.
        b.evaluate("""() => {
            const Native = window.BroadcastChannel;
            window.__d10Dropped = 0;
            window.BroadcastChannel = class extends Native {
                set onmessage(callback) {
                    super.onmessage = callback == null ? null : event => {
                        window.__d10Dropped++;
                    };
                }
                get onmessage() { return super.onmessage; }
            };
        }""")
        cmd(b, "open", owner="A")
        cmd(a, "enable")
        cmd(b, "enable")
        assert cmd(a, "status")["enabled"] and cmd(b, "status")["enabled"]
        cmd(a, "revoke")
        b.wait_for_function("window.__d10Dropped > 0", timeout=5000)
        dropped = b.evaluate("window.__d10Dropped")
        missed = cmd(b, "status")
        missed_enabled = missed["enabled"]
        lifecycle["missedSignal"] = {"dropped": dropped,
                                      "cachedBeforeCheck": missed["cachedBeforeCheck"],
                                      "otherTabStillEnabled": missed_enabled,
                                      "verdict": "FAIL" if missed_enabled else "PASS"}
        extra_gate("fail closed despite dropped stop callback",
                   not missed_enabled and missed["cachedBeforeCheck"])
        snap(b, "missed-stop")
        cmd(b, "revoke")
        # Restore an unmodified browser page before concurrency experiments.
        ready(b)
        cmd(b, "open", owner="A")
        import time
        def concurrent_mutation(left, right):
            at = int(time.time() * 1000) + 1000
            for page, request in [(a, left), (b, right)]:
                page.evaluate("""({at, request}) => {
                    window.__d10Pending = new Promise(resolve => {
                        setTimeout(async () => {
                            const start = Date.now();
                            const result = JSON.parse(await window.d10StorageCommand(
                                JSON.stringify(request)));
                            resolve({start, end: Date.now(), result});
                        }, Math.max(0, at - Date.now()));
                    });
                }""", {"at": at, "request": request})
            return [page.evaluate("window.__d10Pending") for page in (a, b)]

        def mutation(op, id):
            return {"op": op, "id": id}

        def overlapping(writes):
            return max(w["start"] for w in writes) <= min(w["end"] for w in writes)

        cmd(b, "open", owner="B")
        cmd(a, "remove", id="rice")
        cmd(b, "remove", id="baghrir")
        writes = concurrent_mutation(mutation("add", "rice"), mutation("add", "baghrir"))
        independent_ok = all(w["result"]["ok"] for w in writes) and (
            cmd(a, "load")["value"] == ["rice"] and cmd(b, "load")["value"] == ["baghrir"])
        receipt["differentOwnerWrites"] = {"writes": writes, "pass": independent_ok}
        extra_gate("concurrent different-owner mutations remain isolated", independent_ok)

        cmd(b, "open", owner="A")
        trials = []
        for trial in range(3):
            cmd(a, "remove", id="baghrir")
            cmd(a, "remove", id="msemen")
            assert cmd(a, "load")["value"] == cmd(b, "load")["value"] == ["rice"]
            writes = concurrent_mutation(mutation("add", "baghrir"), mutation("add", "msemen"))
            final_a = cmd(a, "load")["value"]
            final_b = cmd(b, "load")["value"]
            trials.append({"trial": trial, "writes": writes, "overlapAtMsResolution": overlapping(writes),
                           "finalA": final_a, "finalB": final_b,
                           "bothIndependentEditsPreserved": all(w["result"]["ok"] for w in writes)
                           and final_a == final_b == ["baghrir", "msemen", "rice"]})
        receipt["sameOwnerWrites"] = trials
        extra_gate("same-owner concurrent mutations retain both independent additions",
                   all(t["bothIndependentEditsPreserved"] for t in trials))
        extra_gate("at least one overlapping same-owner write window",
                   any(t["overlapAtMsResolution"] for t in trials))
        removals = []
        for trial in range(3):
            cmd(a, "add", id="baghrir")
            cmd(a, "remove", id="msemen")
            assert cmd(a, "load")["value"] == cmd(b, "load")["value"] == ["baghrir", "rice"]
            writes = concurrent_mutation(mutation("remove", "baghrir"), mutation("add", "msemen"))
            final_a, final_b = cmd(a, "load")["value"], cmd(b, "load")["value"]
            removals.append({"trial": trial, "writes": writes, "overlapAtMsResolution": overlapping(writes),
                             "finalA": final_a, "finalB": final_b,
                             "pass": all(w["result"]["ok"] for w in writes)
                             and final_a == final_b == ["msemen", "rice"]})
        receipt["concurrentRemoveAdd"] = removals
        extra_gate("concurrent remove/add preserves both intents", all(t["pass"] for t in removals))
        extra_gate("overlapping remove/add window", any(t["overlapAtMsResolution"] for t in removals))
        extra_gate("replacement snapshot rejected",
                   not cmd(b, "save", ids=["baghrir"], expected_ok=False)["ok"]
                   and cmd(a, "load")["value"] == ["msemen", "rice"])
        snap(a, "after-concurrent-mutations")

        # Fault injection: no fallback to uncoordinated writes.
        b.evaluate("""() => Object.defineProperty(navigator, 'locks', {
            configurable: true, value: undefined
        })""")
        cmd(b, "open", owner="A")
        extra_gate("missing Web Locks denies mutation",
                   not cmd(b, "add", id="baghrir", expected_ok=False)["ok"]
                   and cmd(a, "load")["value"] == ["msemen", "rice"])
        ready(b)
        cmd(b, "open", owner="A")
        extra_gate("reload after unavailable lock retains committed data",
                   cmd(b, "load")["value"] == ["msemen", "rice"])
        # Record both gates, even if one fails.
        network_ok = not receipt["blocked"] and not receipt["errors"]
        receipt["checks"].extend([
            {"name": "no external traffic or page errors", "pass": network_ok},
            {"name": "cross-tab revoke gate", "pass": not other_enabled},
        ])
        assert all(c["pass"] for c in receipt["checks"]), "One or more qualification gates failed"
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
