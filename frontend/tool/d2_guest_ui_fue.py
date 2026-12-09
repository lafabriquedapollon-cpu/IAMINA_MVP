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

def focused_node(page):
    return page.evaluate("""() => {
        let active = document.activeElement;
        while (active?.shadowRoot?.activeElement) active = active.shadowRoot.activeElement;
        return {id: active?.id || "", role: active?.getAttribute("role") || "",
                label: active?.getAttribute("aria-label") || ""};
    }""")

def keyboard_focus(page, target, trace=None):
    # Real keyboard events only. Allow Flutter's focus tree and semantics
    # to settle after each key; DOM focus alone during a rebuild is stale.
    for step in range(40):
        page.wait_for_timeout(200)
        current = focused_node(page)
        if trace is not None:
            trace.append({"step": step, "focus": current})
        if target.evaluate("""el => {
            let active = document.activeElement;
            while (active?.shadowRoot?.activeElement) active = active.shadowRoot.activeElement;
            return active === el || el.contains(active);
        }"""):
            page.wait_for_timeout(200)
            if focused_node(page) == current:
                expect(target).to_be_focused()
                return
        page.keyboard.press("Tab", delay=80)
    raise AssertionError("Control not reachable by settled sequential Tab focus")

def keyboard_activate(page, target, trace):
    # Never activate a target whose accessible focus has changed.
    page.wait_for_timeout(200)
    expect(target).to_be_focused()
    trace.append({"activate": focused_node(page)})
    page.keyboard.press("Enter", delay=80)
    page.wait_for_timeout(400)


def visit_remaining(browser, origin, case, lang, viewport):
    locale, home, measures, reports, profile, add, guide, limits, gm, gr, gp, sensors, summary, languages = COPY[lang]
    w, h = viewport
    mobile = w < 700
    tag = f"after-{case}-{lang}-{w}x{h}"
    record = {"stage": "after", "case": case, "locale": lang, "viewport": [w, h],
              "screenshots": [], "checks": [], "focus_trace": [], "result": "FAIL"}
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
            if case == "language-refresh":
                nav(page, profile, mobile)
                text_visible(page, languages)
                labels = {"ar": "العربية", "en": "English", "fr": "Français"}
                for selected in ("ar", "en", "fr"):
                    # ChoiceChip renders as a named checkbox in the observed
                    # Flutter Web accessibility tree (artifact 16293354004).
                    chip = page.get_by_role("checkbox", name=labels[selected], exact=True)
                    expect(chip).to_have_count(1)
                    expect(chip).to_be_visible()
                    act(chip, mobile)
                    expect(chip).to_be_checked()
                    text_visible(page, COPY[selected][-1])
                    assert_direction(page, selected, w)
                    for other in labels:
                        if other != selected:
                            expect(page.get_by_role("checkbox", name=labels[other], exact=True)).not_to_be_checked()
                    capture("language-" + selected)
                    check("language-" + selected)
                # Deliberately leave a non-initial locale to prove reload
                # resets the temporary choice rather than just preserving it.
                different = "ar" if lang == "fr" else "fr"
                if different != "fr":
                    chip = page.get_by_role("checkbox", name=labels[different], exact=True)
                    act(chip, mobile)
                    expect(chip).to_be_checked()
                text_visible(page, COPY[different][-1])
                assert_direction(page, different, w)
                page.reload(wait_until="domcontentloaded")
                enable_semantics(page)
                text_visible(page, add)
                assert_direction(page, lang, w)
                expect(limits_group(page, limits)).to_have_count(0)
                capture("refresh")
                check("refresh-resets-guest-language")
            elif case == "pointer-guide":
                assert_direction(page, lang, w)
                capture("home")
                check("home-and-direction")
                for label, destination in ((gm, sensors), (gr, summary), (gp, languages)):
                    tile = control(page, guide)
                    expect(limits_group(page, limits)).to_have_count(0)
                    act(tile, mobile)
                    expect(limits_group(page, limits)).to_be_visible(timeout=15000)
                    capture("expanded-" + str(len(record["checks"])))
                    act(control(page, label), mobile)
                    text_visible(page, destination)
                    check("guide-" + str(len(record["checks"])))
                    if label != gp:
                        nav(page, home, mobile)
                        expect(control(page, guide)).to_be_visible()
                capture("profile")
            elif case == "keyboard":
                tile = control(page, guide)
                expect(limits_group(page, limits)).to_have_count(0)
                keyboard_focus(page, tile, record["focus_trace"])
                capture("guide-focused")
                # Real reverse traversal; no direct focus or synthetic click.
                page.keyboard.press("Tab", delay=80)
                page.wait_for_timeout(200)
                page.keyboard.press("Shift+Tab", delay=80)
                page.wait_for_timeout(200)
                expect(tile).to_be_focused()
                check("keyboard-tab-reverse")
                keyboard_activate(page, tile, record["focus_trace"])
                expect(limits_group(page, limits)).to_be_visible(timeout=15000)
                capture("keyboard-open")
                check("keyboard-guide-open")
                keyboard_activate(page, tile, record["focus_trace"])
                expect(limits_group(page, limits)).to_have_count(0, timeout=10000)
                check("keyboard-guide-close")
            elif case == "keyboard-guide-links":
                for label, destination in ((gm, sensors), (gr, summary), (gp, languages)):
                    tile = control(page, guide)
                    keyboard_focus(page, tile, record["focus_trace"])
                    keyboard_activate(page, tile, record["focus_trace"])
                    expect(limits_group(page, limits)).to_be_visible(timeout=15000)
                    link = control(page, label)
                    keyboard_focus(page, link, record["focus_trace"])
                    expect(link).to_be_focused()
                    capture("focus-" + str(len(record["checks"])))
                    keyboard_activate(page, link, record["focus_trace"])
                    text_visible(page, destination)
                    check("keyboard-guide-" + str(len(record["checks"])))
                    if label != gp:
                        nav_home = navigation(page, home)
                        expect(nav_home).to_have_count(1)
                        keyboard_focus(page, nav_home, record["focus_trace"])
                        keyboard_activate(page, nav_home, record["focus_trace"])
                        expect(control(page, guide)).to_be_visible()
            elif case == "keyboard-language":
                nav_profile = navigation(page, profile)
                expect(nav_profile).to_have_count(1)
                keyboard_focus(page, nav_profile, record["focus_trace"])
                keyboard_activate(page, nav_profile, record["focus_trace"])
                text_visible(page, languages)
                labels = {"ar": "العربية", "en": "English", "fr": "Français"}
                for selected in ("ar", "en", "fr"):
                    chip = page.get_by_role("checkbox", name=labels[selected], exact=True)
                    expect(chip).to_have_count(1)
                    keyboard_focus(page, chip, record["focus_trace"])
                    expect(chip).to_be_focused()
                    capture("focus-" + selected)
                    keyboard_activate(page, chip, record["focus_trace"])
                    expect(chip).to_be_checked()
                    text_visible(page, COPY[selected][-1])
                    assert_direction(page, selected, w)
                    for other in labels:
                        if other != selected:
                            expect(page.get_by_role("checkbox", name=labels[other], exact=True)).not_to_be_checked()
                    check("keyboard-language-" + selected)
            else:
                raise AssertionError("Unknown case")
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
    # Retain the unchanged baseline. The product focus policy changed;
    # requalify all affected guest navigation, language and keyboard paths.
    root = Path(os.environ["D2_AFTER_WEB"]).resolve()
    build = hashlib.sha256((root/"main.dart.js").read_bytes()).hexdigest()
    results = []
    with sync_playwright() as pw, serve(root) as after:
        browser = pw.chromium.launch(headless=True)
        try:
            for viewport in ((390,844),(768,1024),(1280,900)):
                for lang in COPY:
                    for case in ("pointer-guide", "language-refresh", "keyboard", "keyboard-guide-links", "keyboard-language"):
                        record = visit_remaining(browser, after, case, lang, viewport)
                        record.update(source_sha=os.environ["EXPECTED_SHA"],
                                      build_sha256=build, browser_version=browser.version,
                                      baseline_artifact_id=16292602837,
                                      baseline_zip_sha256="bc4c6af47b51a39e516cc091e2946c3ea84cd276dfbd506201e32c63ab47ccb3",
                                      guide_artifact_id=16293354004,
                                      guide_zip_sha256="1f22c8646121dacb2cecdbdf26d07d13ce23bc92205949cf0969897f8da24cce",
                                      remaining_artifact_id=16295215199,
                                      remaining_zip_sha256="de04a50aa5fd94ca99a83aa8c89073899277d3ed8a4e66ebf8421cea5b3fa2e8",
                                      prior_keyboard_artifact_id=16296534939,
                                      prior_keyboard_zip_sha256="da0463bbf604661dc202f09de3ae097ee69b0b3ce78506b0fb704769fda5fa39")
                        results.append(record)
                        (PROOF/"matrix.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                        print("D2_FUE remaining", case, lang, viewport, record["result"], record.get("error",""), flush=True)
        finally:
            browser.close()
    assert len(results) == 45 and all(r["result"] == "PASS" for r in results), "Guest Web remaining FUE incomplete"
    print("D2_GUEST_WEB_FOCUS_POLICY_PASS 45/45", flush=True)


if __name__ == "__main__":
    main()
