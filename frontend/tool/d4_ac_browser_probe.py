"""D4 A+C real Chromium/WebKit interactions against the full AddLogScreen.
No remote API, persistent patient vault or production entrypoint.
Baseline is observational; candidate assertions are fail-closed.
"""
import hashlib
import http.server
import json
import os
from pathlib import Path
import threading
from contextlib import contextmanager
from functools import partial

from PIL import Image
from playwright.sync_api import sync_playwright

ENGINE = os.environ["D4_ENGINE"]
assert ENGINE in ("chromium", "webkit")
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d4-ac-browser-proof"
PROOF.mkdir(parents=True, exist_ok=True)
SOURCE = os.environ["EXPECTED_SHA"]
BEFORE = "bbed4b0cab7314071bde64936fd4d8f53b58814c"
VIEWPORTS = [(390, 844), (430, 932), (768, 1024), (1280, 900)]
NOTICE = {
    "fr": "Enregistrement non confirmé. Réessaie sans modifier la mesure.",
    "ar": "لم يتم تأكيد الحفظ. أعد المحاولة دون تغيير القياس.",
}
SESSION = {
    "fr": "Session modifiée. Enregistrement refusé.",
    "ar": "تغيرت الجلسة. تم رفض الحفظ.",
}

class LocalHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

@contextmanager
def serve(root):
    handler = partial(LocalHandler, directory=str(root))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()

def exercise(browser, origin, locale, width, height, mode, baseline=False):
    label = f"{ENGINE}-{'before' if baseline else 'after'}-{locale}-{width}x{height}-{mode}"
    result = dict(case=label, source=BEFORE if baseline else SOURCE,
                  viewport=[width, height], locale=locale, engine=ENGINE, frames=[], checks=[])
    ctx = browser.new_context(viewport=dict(width=width, height=height),
                              device_scale_factor=1, has_touch=width < 1000,
                              locale=locale, service_workers="block")
    blocked, errors = [], []
    def guard(route):
        url = route.request.url
        if url.startswith(origin + "/") or url.startswith(("blob:", "data:")):
            route.continue_()
        else:
            blocked.append(url.split("?", 1)[0])
            route.abort()
    ctx.route("**/*", guard)
    page = ctx.new_page()
    page.on("pageerror", lambda err: errors.append(str(err)))
    stage = "boot"
    def ui():
        return page.evaluate("JSON.parse(window.d4Ui())")
    def db():
        return page.evaluate("window.d4Read().then(JSON.parse)")
    def until(expr, arg=None):
        page.wait_for_function(expr, arg=arg, timeout=15000)
    def control(key, enabled=None):
        until("""([key, enabled]) => {
          const v = JSON.parse(d4Ui())[key];
          return v && v.w > 0 && v.h > 0 &&
                 (enabled === null || v.enabled === enabled);
        }""", [key, enabled])
        return ui()[key]
    def tap(key, enabled=None):
        r = control(key, enabled)
        x, y = r["x"] + r["w"]/2, r["y"] + r["h"]/2
        assert 0 <= x < width and 0 <= y < height, (key, r)
        if width < 1000:
            page.touchscreen.tap(x, y)
        else:
            page.mouse.click(x, y)
    def shot(name):
        path = PROOF / f"{label}-{name}.png"
        page.screenshot(path=str(path), animations="disabled", timeout=15000)
        with Image.open(path) as image:
            assert image.size == (width, height)
            assert len(image.convert("RGB").getcolors(width*height) or []) > 50
        result["frames"].append(dict(file=path.name,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    def calls(n):
        until("n => d4Read().then(s => JSON.parse(s).a.calls === n)", n)
    def assert_row(expected_calls, expected_value=126):
        state = db()
        a, b = state["a"], state["b"]
        assert a["calls"] == expected_calls and len(a["rows"]) == 1, state
        assert a["rows"][0]["value"] == expected_value, state
        assert a["sameSnapshot"] and len(set(a["uuids"])) == 1, state
        assert a["rows"][0]["uuid"] == a["uuids"][0], state
        assert b["calls"] == 0 and b["rows"] == [], state
        return state
    def enter(value):
        tap("glucose-input")
        page.keyboard.type(str(value))
        until("v => JSON.parse(d4Ui())['glucose-input']?.text === v", str(value))
        control("save-log-button", True)
    try:
        page.goto(origin, wait_until="load")
        until("typeof d4Mount === 'function'")
        page.evaluate("([ar, ack]) => d4Mount(ar, ack)", [locale == "ar", mode != "nominal"])
        control("save-log-button", False)
        control("amina-page-exit")
        assert ui()["direction"] == ("rtl" if locale == "ar" else "ltr")
        assert db()["a"]["rows"] == []
        enter(126)
        shot("entry")
        if not baseline:
            stage = "unsaved-header-exit"
            tap("amina-page-exit")
            control("dialog")
            shot("discard-confirmation")
            tap("continue-editing")
            until("!JSON.parse(d4Ui()).dialog")
            assert ui()["glucose-input"]["text"] == "126"
            assert db()["a"]["rows"] == []
            result["checks"].append("unsaved-header-confirmation/cancel")
        stage = "double-click-and-pending"
        r = control("save-log-button", True)
        # Real consecutive pointer actions; database held until release.
        tap("save-log-button", True)
        x, y = r["x"] + r["w"]/2, r["y"] + r["h"]/2
        if width < 1000:
            page.touchscreen.tap(x, y)
        else:
            page.mouse.click(x, y)
        calls(1)
        control("save-log-button", False)
        assert db()["a"]["rows"] == []
        assert "post-save-receipt" not in ui()
        shot("pending-before-exit")
        tap("amina-page-exit")
        if baseline:
            # Observe exact A-only page behavior, not a pass for the candidate.
            control("d4-dashboard")
            shot("pending-after-exit")
            page.evaluate("d4Release()")
            until("d4Read().then(s => JSON.parse(s).a.rows.length === 1)")
            assert not blocked and not errors and not ui()["errors"]
            result["result"] = "OBSERVED"
            return result
        assert "dialog" not in ui() and "save-log-button" in ui()
        assert "d4-dashboard" not in ui()
        assert db()["a"]["calls"] == 1
        shot("pending-after-exit")
        result["checks"].append("double-action/pending-back/no-early-receipt")
        page.evaluate("d4Release()")
        if mode == "nominal":
            stage = "nominal-receipt"
            control("post-save-receipt")
            assert_row(1)
            shot("receipt")
            tap("post-save-add-another")
            enter(135)
            tap("save-log-button", True)
            control("post-save-receipt")
            state = db()["a"]
            assert state["calls"] == 2 and len(state["rows"]) == 2
            assert sorted(row["value"] for row in state["rows"]) == [126, 135]
            assert len(set(state["uuids"])) == 2
            result["checks"].append("nominal/new-draft-distinct-uuid")
        else:
            stage = "lost-ack"
            control("save-log-button", True)
            assert_row(1)
            assert "post-save-receipt" not in ui()
            notice = control("save-log-notice")
            assert notice["text"] == NOTICE[locale], notice
            save = control("save-log-button", True)
            assert notice["y"] + notice["h"] <= save["y"]
            assert "snackbar" not in ui()
            shot("uncertain")
            tap("amina-page-exit")
            control("dialog")
            shot("uncertain-discard")
            tap("continue-editing")
            until("!JSON.parse(d4Ui()).dialog")
            assert_row(1)
            control("save-log-button", True)
            result["checks"].append("lost-ack/one-row/no-receipt/nonoverlap/header-confirmation")
            if mode == "session":
                stage = "session-switch"
                page.evaluate("d4Switch(true)")
                control("save-log-button", False)
                until("msg => JSON.parse(d4Ui())['save-log-notice']?.text === msg", SESSION[locale])
                shot("session-refused")
                # Tap disabled CTA using physical coordinates; no write to B.
                tap("save-log-button", False)
                assert_row(1)
                assert "post-save-receipt" not in ui()
                result["checks"].append("different-db-refused")
                page.evaluate("d4Switch(false)")
                control("save-log-button", True)
            stage = "retry"
            if width >= 1000:
                for _ in range(16):
                    page.keyboard.press("Tab")
                    if ui()["focusInSave"]:
                        break
                assert ui()["focusInSave"], "Retry not reachable via keyboard"
                page.keyboard.press("Enter")
            else:
                tap("save-log-button", True)
            control("post-save-receipt")
            assert_row(2)
            assert "save-log-notice" not in ui()
            shot("receipt")
            result["checks"].append("real-retry/same-snapshot/one-row/receipt")
        stage = "confirmed-header-exit"
        before_exit = db()
        tap("amina-page-exit")
        control("d4-dashboard")
        assert db() == before_exit
        shot("confirmed-exit")
        result["checks"].append("confirmed-header-exit/no-additional-write")
        assert not blocked and not errors and not ui()["errors"], (blocked, errors, ui()["errors"])
        result["result"] = "PASS"
        return result
    except Exception as err:
        result.update(result="FAIL", stage=stage, error=repr(err),
                      blocked=blocked, pageErrors=errors)
        try:
            page.screenshot(path=str(PROOF / f"{label}-failure.png"), timeout=5000)
            result["ui"] = ui()
        except Exception:
            pass
        return result
    finally:
        ctx.close()

def main():
    results = []
    with sync_playwright() as pw:
        browser = (pw.chromium.launch(args=["--disable-dev-shm-usage"])
                   if ENGINE == "chromium" else pw.webkit.launch())
        try:
            with serve(Path(os.environ["D4_BEFORE_WEB"])) as origin:
                for w,h in VIEWPORTS:
                    for locale in ("fr", "ar"):
                        results.append(exercise(browser, origin, locale, w,h,"retry",True))
            with serve(Path(os.environ["D4_AFTER_WEB"])) as origin:
                for w,h in VIEWPORTS:
                    for locale in ("fr", "ar"):
                        for mode in ("retry", "nominal", "session"):
                            results.append(exercise(browser, origin, locale, w,h,mode))
        finally:
            browser.close()
    (PROOF/"report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2),encoding="utf-8")
    for result in results:
        print(result["case"], result["result"], result.get("stage",""), result.get("error",""), flush=True)
    candidate = [r for r in results if r["case"].startswith(ENGINE + "-after-")]
    baseline = [r for r in results if r["case"].startswith(ENGINE + "-before-")]
    assert len(candidate) == 24 and all(r["result"] == "PASS" for r in candidate)
    assert len(baseline) == 8 and all(r["result"] == "OBSERVED" for r in baseline)
    print(f"D4_AC_BROWSER_PASS source={SOURCE} engine={ENGINE} candidate=24/24 baseline=8/8")

if __name__ == "__main__":
    main()
