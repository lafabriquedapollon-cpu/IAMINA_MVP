"""D2-only synthetic browser diagnostic. Never qualifies D1/D5 or releases."""
import functools
import http.server
import json
import os
from pathlib import Path
import tempfile
import threading
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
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


def native_ux_checks(ctx, origin):
    """Independent candidate UX checks; no programmatic focus on input fields."""
    engine = os.environ["D1_PRF_ENGINE"]
    proof = Path(os.environ["RUNNER_TEMP"]) / "d2-browser-proof" / "d2-isolated"
    proof.mkdir(parents=True, exist_ok=True)
    cases = []
    for arabic in (False, True):
        locale = "ar" if arabic else "fr"
        add, back, signin, email_label, password_label = (
            ("إضافة قياس", "رجوع", "تسجيل الدخول", "البريد الإلكتروني", "كلمة المرور")
            if arabic else
            ("Ajouter une mesure", "Retour", "Se connecter", "E-mail", "Mot de passe")
        )
        for width, height in ((390, 844), (768, 1024), (1280, 900)):
            prefix = f"{engine}-{locale}-{width}x{height}-ux"
            result = {"locale": locale, "viewport": [width, height], "checks": {}}
            stage = "before"
            page = None
            def open_form(native):
                p = ctx.new_page()
                p.set_viewport_size({"width": width, "height": height})
                try:
                    assert p.goto(origin + "/", wait_until="domcontentloaded").status == 200
                    p.wait_for_function("typeof d1MountIsolatedD2==='function'", timeout=60000)
                    p.evaluate("([ar,n])=>d1MountIsolatedD2(ar,n)", [arabic, native])
                    p.wait_for_selector("flutter-view, flt-glass-pane", timeout=60000)
                    placeholder = p.locator("flt-semantics-placeholder")
                    if placeholder.count():
                        placeholder.evaluate("(element)=>element.click()")
                    p.get_by_text(add, exact=True).first.click(timeout=15000)
                    return p
                except Exception:
                    p.close()
                    raise
            def focus_meta():
                return page.evaluate("""() => {
                    let e=document.activeElement;
                    while(e?.shadowRoot?.activeElement)e=e.shadowRoot.activeElement;
                    return {tag:e?.tagName||null,role:e?.getAttribute('role')||null,
                        native:e?.getAttribute('data-d2-native')||null};
                }""")
            try:
                page = open_form(False)
                expect(page.get_by_role("textbox").first).to_be_visible(timeout=15000)
                page.screenshot(path=str(proof / (prefix+"-before.png")), timeout=15000)
                page.close()
                page = None
                stage = "after"
                page = open_form(True)
                email = page.locator("input[data-d2-native=email]")
                password = page.locator("input[data-d2-native=password]")
                cancel = page.get_by_role("button", name=back, exact=True)
                submit = page.get_by_role("button", name=signin, exact=True)
                expect(email).to_be_visible(timeout=15000)
                expect(password).to_be_visible(timeout=15000)
                expect(submit).to_be_visible(timeout=15000)
                page.screenshot(path=str(proof / (prefix+"-after.png")), timeout=15000)
                stage = "accessible_names"
                expect(email).to_have_accessible_name(email_label)
                expect(password).to_have_accessible_name(password_label)
                expect(email).to_have_attribute("type", "email")
                expect(password).to_have_attribute("type", "password")
                expect(email).to_have_attribute("autocomplete", "username")
                expect(password).to_have_attribute("autocomplete", "current-password")
                result["checks"]["accessible_names"] = True
                stage = "layout"
                boxes = [email.bounding_box(), password.bounding_box(), submit.bounding_box()]
                assert all(b is not None and b["x"] >= 0 and b["x"]+b["width"] <= width+1
                           and b["y"] >= 0 and b["y"]+b["height"] <= height+1 for b in boxes)
                assert all(b["height"] >= 43.9 for b in boxes[:2])
                assert boxes[0]["y"]+boxes[0]["height"] <= boxes[1]["y"]
                assert boxes[1]["y"]+boxes[1]["height"] <= boxes[2]["y"]
                result["checks"]["layout"] = True
                result["boxes"] = boxes
                stage = "keyboard_anchor"
                # Test setup anchors on the preceding accessible button only.
                # Every transition thereafter uses actual keyboard events.
                cancel.focus()
                expect(cancel).to_be_focused(timeout=2000)
                # Synchronize the test anchor with Flutter's own focus tree,
                # not with the editing fields or a fixed sleep.
                stage = "keyboard_anchor_flutter"
                page.wait_for_function("JSON.parse(d1InspectAdmittedForm('a')).cancelPrimaryFocus === true", timeout=2000)
                stage = "keyboard_entry"
                page.keyboard.press("Tab")
                expect(email).to_be_focused(timeout=2000)
                result["checks"]["keyboard_entry"] = True
                stage = "keyboard_reverse_boundary"
                page.keyboard.press("Shift+Tab")
                expect(cancel).to_be_focused(timeout=2000)
                page.keyboard.press("Tab")
                expect(email).to_be_focused(timeout=2000)
                result["checks"]["keyboard_reverse_boundary"] = True
                stage = "keyboard_input"
                page.keyboard.insert_text("a@example.invalid")
                page.keyboard.press("Tab")
                expect(password).to_be_focused(timeout=2000)
                page.keyboard.insert_text("synthetic")
                form = page.evaluate("JSON.parse(d1InspectAdmittedForm('a'))")
                assert form["emailMatches"] and form["passwordMatches"]
                result["checks"]["keyboard_input"] = True
                stage = "keyboard_exit_submit"
                page.keyboard.press("Tab")
                expect(submit).to_be_focused(timeout=2000)
                result["checks"]["keyboard_exit_submit"] = True
                page.screenshot(path=str(proof / (prefix+"-focus-submit.png")), timeout=15000)
                stage = "keyboard_enter"
                page.keyboard.press("Enter")
                expect(page.get_by_text("D2 fixture a", exact=True)).to_be_visible(timeout=15000)
                result["checks"]["keyboard_enter"] = True
                result["result"] = "PASS"
            except Exception as exc:
                result["result"] = "FAIL"
                result["failedStage"] = stage
                result["error"] = type(exc).__name__
                if page is not None:
                    result["focus"] = focus_meta()
                    result["flutterFocus"] = page.evaluate("""() => {
                        const form = JSON.parse(d1InspectAdmittedForm('a'));
                        return {cancelPrimaryFocus:form.cancelPrimaryFocus,
                                submitPrimaryFocus:form.submitPrimaryFocus};
                    }""")
                    page.screenshot(path=str(proof / (prefix+"-failure.png")), timeout=15000)
            finally:
                if page is not None:
                    page.close()
            cases.append(result)
            print("D2_UX_CASE "+json.dumps(result), flush=True)
    passed = sum(c["result"]=="PASS" for c in cases)
    summary = {"source": os.environ["EXPECTED_SHA"], "engine": engine,
               "passed": passed, "total": len(cases), "cases": cases}
    (proof / (engine+"-ux.json")).write_text(json.dumps(summary, indent=2))
    print("D2_UX_SUMMARY "+json.dumps({k:v for k,v in summary.items() if k!="cases"}), flush=True)
    return len(cases)==6 and passed==6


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
                    # Require readiness, not a fixed delay. CI213 preserves the
                    # immediate/250ms comparison as independent evidence.
                    os.environ["D2_EXPERIMENT_SETTLE_MS"] = "0"
                    os.environ["D2_EXPERIMENT_ACTIVATION"] = "0"
                    os.environ["D2_EXPERIMENT_NATIVE"] = "1"
                    # Run the additional UX matrix independently of the proven
                    # 22-case regression suite. Both verdicts remain required.
                    outcomes = [isolated_d2_checks(ctx, origin, ar) for ar in (False, True)]
                    ux_outcome = native_ux_checks(ctx, origin)
                finally:
                    ctx.close()
                assert not blocked, "D2 diagnostic egress refused"
                assert all(outcomes), "D2 native immediate-input experiment failed"
                print("D2_NATIVE_IMMEDIATE_EXPERIMENT_PASS source=" + os.environ["EXPECTED_SHA"] +
                      " engine=" + engine, flush=True)
                assert ux_outcome, "D2 complete keyboard UX matrix failed"
                print("D2_NATIVE_UX_EXPERIMENT_PASS source=" + os.environ["EXPECTED_SHA"] +
                      " engine=" + engine, flush=True)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    run()
