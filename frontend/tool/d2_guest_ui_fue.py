"""Guest-only browser convergence FUE. No account, patient, API or clinical operations."""
import contextlib
import functools
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import threading

from playwright.sync_api import sync_playwright, expect
from d2_guest_browser_probe import enable_semantics, navigation, shot, PROOF
from h4_egress_guard import NoServiceWorkerScripts, static_request_allowed, attach_direct_transport_guard
from h4_websocket_guard import attach_websocket_guard

COPY = {
    "fr": ("fr-FR", "Accueil", "Mesures", "Rapports", "Profil", "Ajouter une mesure",
           "Découvrir IAMINA", "ne remplace pas un médecin", "Découvrir les mesures", "Découvrir les rapports",
           "Découvrir le profil", "Capteurs", "Voir mes rapports", "Langue de l’interface"),
    "ar": ("ar-MA", "الرئيسية", "القياسات", "التقارير", "الملف الشخصي", "إضافة قياس",
           "اكتشف IAMINA", "لا يحل محل الطبيب", "اكتشف القياسات", "اكتشف التقارير",
           "اكتشف الملف الشخصي", "أجهزة الاستشعار", "عرض تقاريري", "لغة الواجهة"),
    "en": ("en-US", "Home", "Measurements", "Reports", "Profile", "Add a measurement",
           "Discover IAMINA", "does not replace a doctor", "Explore measurements", "Explore reports",
           "Explore profile", "Sensors", "View my reports", "Interface language"),
}

class Handler(NoServiceWorkerScripts, http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if not static_request_allowed(type("Request", (), {"url": "http://localhost" + self.path, "method": "GET"})(), ("http://localhost",)):
            self.send_error(403)
            return
        super().do_GET()
    def log_message(self, *_):
        pass

@contextlib.contextmanager
def serve(root):
    handler = functools.partial(Handler, directory=str(root))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()

def text_visible(page, label, exact=True):
    target = page.get_by_text(label, exact=exact).first
    expect(target).to_be_visible(timeout=15000)
    return target

def limits_group(page, label):
    # Flutter exposes the paragraph as the accessible name of the expanded
    # group, not as a standalone DOM text node. Observed in all 9 AFTER trees.
    return page.get_by_role("group", name=re.compile(re.escape(label)))

def control(page, label):
    pattern = re.compile("^" + re.escape(label) + r"(?:\s|$)")
    target = page.get_by_role("button", name=pattern).or_(page.get_by_role("tab", name=pattern))
    if target.count() == 0:
        target = page.get_by_text(pattern)
    expect(target).to_have_count(1, timeout=10000)
    expect(target).to_be_visible()
    return target

def act(target, mobile):
    target.scroll_into_view_if_needed()
    if mobile:
        target.tap(timeout=10000)
    else:
        target.click(timeout=10000)

def nav(page, label, mobile):
    target = navigation(page, label)
    expect(target).to_have_count(1)
    act(target, mobile)

def assert_direction(page, lang, width):
    home, profile = COPY[lang][1], COPY[lang][4]
    h, p = navigation(page, home), navigation(page, profile)
    expect(h).to_have_count(1)
    expect(p).to_have_count(1)
    a, b = h.bounding_box(), p.bounding_box()
    assert a and b
    if width < 700:
        assert (a["x"] > b["x"]) == (lang == "ar"), "Mobile navigation direction"
    else:
        assert (a["x"] + a["width"] / 2 > width / 2) == (lang == "ar"), "Navigation rail direction"

def keyboard_focus(page, target):
    for _ in range(40):
        if target.evaluate("""el => {
            let active = document.activeElement;
            while (active?.shadowRoot?.activeElement) active = active.shadowRoot.activeElement;
            return active === el || el.contains(active);
        }"""):
            return
        page.keyboard.press("Tab")
    raise AssertionError("Guide not reachable by sequential Tab focus")

def visit(browser, origin, stage, lang, viewport):
    locale, home, measures, reports, profile, add, guide, limits, gm, gr, gp, sensors, summary, languages = COPY[lang]
    w, h = viewport
    mobile = w < 700
    tag = f"{stage}-{lang}-{w}x{h}"
    record = {"stage": stage, "locale": lang, "viewport": [w, h], "screenshots": [], "checks": [], "result": "FAIL"}
    blocked, errors = [], []
    with browser.new_context(locale=locale, viewport={"width": w, "height": h}, has_touch=mobile,
                             device_scale_factor=1, service_workers="block") as ctx:
        def route(r):
            if static_request_allowed(r.request, (origin,)):
                r.continue_()
            else:
                blocked.append("nonstatic-request")
                r.abort()
        ctx.route("**/*", route)
        attach_websocket_guard(ctx, blocked)
        attach_direct_transport_guard(ctx, blocked)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        def capture(suffix):
            record["screenshots"].append(shot(page, tag + "-" + suffix))
        def check(name):
            record["checks"].append(name)
        try:
            page.goto(origin, wait_until="domcontentloaded")
            enable_semantics(page)
            text_visible(page, add)
            assert_direction(page, lang, w)
            capture("home")
            check("home-and-direction")
            if stage == "before":
                expect(page.get_by_text(guide, exact=False)).to_have_count(0)
                nav(page, profile, mobile)
                text_visible(page, {"fr":"Accéder à mon profil","ar":"الوصول إلى ملفي","en":"Access my profile"}[lang])
                expect(page.get_by_text(languages, exact=True)).to_have_count(0)
                capture("profile")
                check("baseline-absence-guide-and-selector")
            else:
                tile = control(page, guide)
                expect(limits_group(page, limits)).to_have_count(0)
                act(tile, mobile)
                expect(limits_group(page, limits)).to_be_visible(timeout=15000)
                capture("expanded")
                act(control(page, gm), mobile)
                text_visible(page, sensors)
                check("guide-measurements")
                nav(page, home, mobile)
                act(control(page, guide), mobile)
                act(control(page, gr), mobile)
                text_visible(page, summary)
                check("guide-reports")
                nav(page, home, mobile)
                act(control(page, guide), mobile)
                act(control(page, gp), mobile)
                text_visible(page, languages)
                capture("profile")
                check("guide-profile")
                for selected, label in (("ar","العربية"),("en","English"),("fr","Français")):
                    act(control(page, label), mobile)
                    text_visible(page, COPY[selected][-1])
                    assert_direction(page, selected, w)
                    capture("language-" + selected)
                    check("language-" + selected)
                nav(page, COPY["fr"][1], mobile)
                tile = control(page, COPY["fr"][6])
                keyboard_focus(page, tile)
                page.keyboard.press("Enter")
                expect(limits_group(page, COPY["fr"][7])).to_be_visible(timeout=15000)
                check("keyboard-guide-open")
                capture("keyboard-open")
                page.keyboard.press("Enter")
                expect(limits_group(page, COPY["fr"][7])).to_have_count(0, timeout=10000)
                check("keyboard-guide-close")
                page.reload(wait_until="domcontentloaded")
                enable_semantics(page)
                text_visible(page, add)
                assert_direction(page, lang, w)
                expect(limits_group(page, limits)).to_have_count(0)
                check("refresh-resets-guest-language")
            assert not blocked, blocked
            assert not errors, errors
            record["result"] = "PASS"
        except Exception as err:
            record["error"] = str(err)[:1000]
            try:
                record["aria_tree"] = page.locator("body").aria_snapshot(timeout=5000)[:8000]
                record["screenshots"].append(shot(page, tag + "-failure", require_complete=False))
            except Exception as diagnostic:
                record["diagnostic_error"] = str(diagnostic)[:300]
        record["blocked_requests"] = blocked
        record["page_errors"] = errors
    return record

def main():
    PROOF.mkdir(parents=True, exist_ok=True)
    # Baseline 9/9 PASS and 18 verified screenshots preserved in artifact
    # 16292602837, run 48318627420, source 0eab985a. Only AFTER failed.
    root = Path(os.environ["D2_AFTER_WEB"]).resolve()
    build = hashlib.sha256((root/"main.dart.js").read_bytes()).hexdigest()
    results = []
    with sync_playwright() as pw, serve(root) as after:
        browser = pw.chromium.launch(headless=True)
        try:
            for viewport in ((390,844),(768,1024),(1280,900)):
                for lang in COPY:
                    record = visit(browser, after, "after", lang, viewport)
                    record.update(source_sha=os.environ["EXPECTED_SHA"],
                                  build_sha256=build, browser_version=browser.version,
                                  baseline_artifact_id=16292602837,
                                  baseline_zip_sha256="bc4c6af47b51a39e516cc091e2946c3ea84cd276dfbd506201e32c63ab47ccb3")
                    results.append(record)
                    (PROOF/"matrix.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                    print("D2_FUE after", lang, viewport, record["result"], record.get("error",""), flush=True)
        finally:
            browser.close()
    assert len(results) == 9 and all(r["result"] == "PASS" for r in results), "Guest Web AFTER FUE incomplete"
    print("D2_GUEST_WEB_AFTER_PASS 9/9", flush=True)


if __name__ == "__main__":
    main()
