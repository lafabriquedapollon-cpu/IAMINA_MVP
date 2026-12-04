"""D10 synthetic Flutter browser qualification. No runtime patient surface."""
import hashlib
import io
import http.server
import json
import os
import re
import traceback
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit
from functools import partial
from threading import Thread
from PIL import Image
from playwright.sync_api import sync_playwright, expect as expect_locator

ROOT = Path(os.environ["RUNNER_TEMP"]) / "d9-a-web"
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d9-a-proof"
ENGINE = os.environ["D10_ENGINE"]
SHA = os.environ["EXPECTED_SHA"]
PROOF.mkdir(exist_ok=True)
records = []
REFERENCE = json.loads((Path(__file__).resolve().parents[1] / "test/tool/d10_a/r3_visual_reference.json").read_text(encoding="utf-8"))
assert REFERENCE["sourceSha"] == "8093ac6d5067a7e9a073d52b1de49ee20d16b027"
assert len(REFERENCE["frames"]) == 120


class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

def exercise(browser, origin, locale, width, height, scale):
    case = f"{ENGINE}-{locale}-{width}x{height}-scale{scale}"
    receipt = dict(case=case, sha=SHA, engine=ENGINE,
                   browser=browser.version, frames=[], verdict="FAIL")
    records.append(receipt)
    ctx = browser.new_context(viewport={"width": width, "height": height},
                              device_scale_factor=1, locale=locale,
                              has_touch=width < 600, service_workers="block")
    blocked, page_errors, downloads = [], [], []
    def guard(route):
        req = route.request
        u = urlsplit(req.url)
        target = (ROOT / unquote(u.path).lstrip("/")).resolve()
        local = (u.scheme, u.netloc) == (urlsplit(origin).scheme, urlsplit(origin).netloc)
        if local and req.method == "GET" and target.is_relative_to(ROOT.resolve()) and (target == ROOT or target.is_file()):
            route.continue_()
        elif req.url.startswith(("data:", "blob:")):
            route.continue_()
        else:
            blocked.append({"method": req.method, "resource": req.resource_type})
            route.abort()
    ctx.route("**/*", guard)
    page = ctx.new_page()
    page.on("pageerror", lambda _: page_errors.append("pageerror"))
    page.on("download", lambda _: downloads.append("download"))
    page.on("websocket", lambda _: blocked.append({"resource": "websocket"}))
    def read():
        return page.evaluate("JSON.parse(d10Read())")
    def expect(**values):
        page.wait_for_function(
            """v => typeof d10Read === 'function' &&
                Object.entries(v).every(([k,x]) =>
                  JSON.stringify(JSON.parse(d10Read())[k]) === JSON.stringify(x))""",
            arg=values, timeout=20000)
        # Model changes may precede Flutter layout; inspect only after a rendered frame.
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        state = read()
        assert all(state[k] == v for k, v in values.items()), (values, state)
        return state
    def ready(variant):
        page.goto(origin + "/?" + urlencode(dict(lang=locale, large=int(scale==2), variant=variant)))
        page.wait_for_function("""() => typeof d10Read === 'function' &&
            Boolean(JSON.parse(d10Read()).rects.reset)""", timeout=60000)
        expect(direction="rtl" if locale == "ar" else "ltr", scale=scale)
    def luminance(argb):
        assert isinstance(argb, int) and ((argb >> 24) & 255) == 255, argb
        rgb = [((argb >> shift) & 255) / 255 for shift in (16, 8, 0)]
        linear = [c / 12.92 if c <= .04045 else ((c + .055)/1.055)**2.4 for c in rgb]
        return sum(c*w for c,w in zip(linear,(.2126,.7152,.0722)))
    def measures(state, name):
        keys = [f"favorite-{id}" for id in ("rice","harira","baghrir","msemen")] + ["reset"]
        if not state["before"]:
            keys += ["history","habits"]
        sizes = {k: [state["rects"][k]["w"],state["rects"][k]["h"]] for k in keys}
        assert all(min(size) >= 47.9 for size in sizes.values()), ("tap targets",sizes)
        contrasts = []
        for t in state["texts"]:
            if t["foreground"] is None:
                continue
            a,b = sorted([luminance(t["foreground"]),luminance(t["background"])])
            contrasts.append((b+.05)/(a+.05))
        assert contrasts, "no text colour measurements"
        assert min(contrasts) >= 4.5, ("theme contrast",min(contrasts))
        assert state["headingText"] == ("التخصيص" if locale == "ar" else "Personnalisation")
        expected_heading_size = 21 if locale == "fr" and not state["before"] and width < 480 else 25
        assert state["headingBaseFontSize"] == expected_heading_size, state["headingBaseFontSize"]
        assert state["headingScaledFontSize"] == expected_heading_size * scale
        if locale == "fr" and not state["before"]:
            assert state["headingLineCount"] == 1, ("heading wraps", state["headingLineCount"])
        if not state["before"]:
            assert state["headingColor"] == 0xFF0D1A17
            assert state["cardBorderColor"] == 0xFFF0F3F2
            for key, style in state["favoriteStyles"].items():
                selected = key.removeprefix("favorite-") in state["favorites"]
                assert style["border"] == (0xFF0B735F if selected else 0xFFC5CECC), (key, style)
                assert style["background"] == 0xFFE4F7F2
                assert style["weight"] == (700 if selected else 600)
            assert len(state["favoriteStyles"]) == 4
        receipt.setdefault("measurements",{})[name] = {
            # Preserve exact homologous control rectangles for visual audit.
            # Read-only evidence: no layout, focus or scroll mutation.
            "anchorRects": {k: state["rects"][k] for k in ["page-heading"] + keys},
            "targets": sizes, "themeTextContrastMin": min(contrasts),
            "textPairs": len(contrasts), "unresolvedTextPairs": sum(t["foreground"] is None for t in state["texts"]),
            "headingY": state["rects"]["page-heading"]["y"],
            "headingColor": state.get("headingColor"),
            "cardBorderColor": state.get("cardBorderColor"),
            "favoriteStyles": state.get("favoriteStyles"),
            "scrollOffset": 24 - state["rects"]["page-heading"]["y"],
            "headingLineCount": state["headingLineCount"],
            "headingBaseFontSize": state["headingBaseFontSize"],
            "headingScaledFontSize": state["headingScaledFontSize"],
        }
        if name in ("before-modeled","after-default"):
            assert abs(state["rects"]["page-heading"]["y"] - 24) <= 1, ("top anchor",state["rects"]["page-heading"])
    def shot(name):
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        state = read()
        assert state["errors"] == 0, state["errors"]
        assert not any(t["exceeded"] for t in state["texts"]), "text truncation"
        assert all(t["x"] >= -1 and t["x"]+t["w"] <= width+1 for t in state["texts"]), "horizontal overflow"
        measures(state, name)
        path = PROOF / f"{case}-{name}.png"
        # Flutter canvas animations are not necessarily CSS animations. Require
        # three consecutive equal decoded frames; fail rather than save a transient.
        page.wait_for_timeout(400)
        previous, streak = None, 0
        for attempt in range(1, 16):
            png = page.screenshot()
            with Image.open(io.BytesIO(png)) as im:
                assert im.size == (width,height), im.size
                pixels = hashlib.sha256(im.convert("RGBA").tobytes()).hexdigest()
            streak = streak + 1 if pixels == previous else 1
            previous = pixels
            if streak == 3:
                break
            page.wait_for_timeout(150)
        assert streak == 3, ("unstable capture", case, name)
        assert read() == state, ("state changed during capture", case, name)
        path.write_bytes(png)
        receipt["frames"].append(dict(name=name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                                      width=width,height=height,path=path.name,
                                      stableSamples=streak, stabilityAttempts=attempt,
                                      pixelSha256=pixels))
    def click(key):
        for _ in range(18):
            rect = read()["rects"][key]
            x, y, w, h = (rect[k] for k in ("x","y","w","h"))
            if x >= -1 and x+w <= width+1 and y >= 0 and y+h <= height:
                if width < 600:
                    page.touchscreen.tap(x+w/2,y+h/2)
                else:
                    page.mouse.click(x+w/2,y+h/2)
                return
            page.mouse.move(width/2,height/2)
            page.mouse.wheel(0, round(y+h/2-height/2))
            page.wait_for_timeout(220)
        raise AssertionError("control not reachable: "+key)
    try:
        ready("before")
        expect(before=True, enabled=False, historyOpen=True, habitual=["harira","rice"])
        shot("before-modeled")
        ready("after")
        state = expect(before=False, enabled=False, historyOpen=False, habitual=[], recent=[],favorites=["rice"])
        assert "habitual-harira" not in state["rects"] and "recent-harira" not in state["rects"]
        shot("after-default")
        click("favorite-baghrir")
        state = expect(favorites=["baghrir","rice"],enabled=False,habitual=[])
        assert "manual-baghrir" in state["rects"]
        assert abs(state["rects"]["page-heading"]["y"] - 24) <= 1, "heading shifted after favorite"
        click("history")
        state = expect(historyOpen=True, recent=["rice","harira","baghrir","msemen"],habitual=[])
        assert "recent-harira" in state["rects"]
        shot("after-history")
        click("history")
        expect(historyOpen=False,recent=[])
        click("habits")
        state = expect(enabled=True,habitual=["harira","rice"])
        assert "habitual-harira" in state["rects"]
        shot("after-on")
        click("habits")
        state = expect(enabled=False,habitual=[],favorites=["baghrir","rice"])
        assert "habitual-harira" not in state["rects"], "OFF still renders habitual-harira"
        shot("after-off")
        click("reset")
        expect(enabled=False,historyOpen=False,habitual=[],favorites=["rice"])
        if width == 1280 and scale == 1:
            ready("after")
            for _ in range(20):
                page.keyboard.press("Tab")
                if read()["focus"] == "history":
                    break
            assert read()["focus"] == "history", "keyboard history focus"
            page.keyboard.press("Enter")
            expect(historyOpen=True)
            page.keyboard.press("Shift+Tab")
            page.keyboard.press("Tab")
            expect(focus="history")
            page.keyboard.press("Enter")
            expect(historyOpen=False)
            # Verify each distinct control can receive keyboard focus, not merely one button.
            ready("after")
            seen = set()
            for _ in range(30):
                page.keyboard.press("Tab")
                current = read()["focus"]
                if current:
                    seen.add(current)
                if len(seen) == 7:
                    break
            required = {"favorite-rice","favorite-harira","favorite-baghrir","favorite-msemen","history","habits","reset"}
            assert required <= seen, ("missing keyboard targets",sorted(required-seen))
            def focus_key(key):
                for _ in range(30):
                    if read()["focus"] == key:
                        return
                    page.keyboard.press("Tab")
                raise AssertionError("keyboard cannot focus "+key)
            focus_key("favorite-baghrir")
            page.keyboard.press("Enter")
            expect(favorites=["baghrir","rice"],enabled=False)
            focus_key("habits")
            page.keyboard.press("Space")
            expect(enabled=True,habitual=["harira","rice"])
            page.keyboard.press("Space")
            expect(enabled=False,habitual=[])
            focus_key("reset")
            page.keyboard.press("Enter")
            expect(enabled=False,historyOpen=False,favorites=["rice"])
            receipt["keyboardTargets"] = sorted(seen)
            receipt["keyboard"] = "PASS"
            # Actual browser accessibility tree, not a source-code-only assertion.
            snapshot = page.locator("body").aria_snapshot()
            title = "Personnalisation" if locale == "fr" else "\u0627\u0644\u062a\u062e\u0635\u064a\u0635"
            assert title in snapshot, ("accessible page title",snapshot)
            assert page.get_by_role("heading").count() >= 4, ("accessible headings",snapshot)
            expected_titles = (
                ["Personnalisation", "Favoris manuels", "Historique r\u00e9cent", "Habitudes calcul\u00e9es"]
                if locale == "fr" else
                ["\u0627\u0644\u062a\u062e\u0635\u064a\u0635", "\u0627\u0644\u0645\u0641\u0636\u0644\u0629 \u0627\u0644\u064a\u062f\u0648\u064a\u0629",
                 "\u0627\u0644\u0633\u062c\u0644 \u0627\u0644\u062d\u062f\u064a\u062b", "\u0627\u0644\u0639\u0627\u062f\u0627\u062a \u0627\u0644\u0645\u062d\u0633\u0648\u0628\u0629"])
            for index, title in enumerate(expected_titles):
                assert page.get_by_role("heading", name=title, exact=True, level=1 if index == 0 else 2).count() == 1, (title,snapshot)
            assert page.get_by_role("banner").count() == 0, ("spurious banners",snapshot)
            assert page.get_by_role("checkbox").count() == 4, ("summary items must not be interactive",snapshot)
            rice = "Riz" if locale == "fr" else "\u0623\u0631\u0632"
            assert page.get_by_role("checkbox", name=rice, exact=True, checked=True).count() == 1, ("selected favorite",snapshot)
            receipt["ariaSnapshot"] = snapshot
            receipt["accessibleCheckboxes"] = page.get_by_role("checkbox").count()
            receipt["accessibleHeadings"] = page.get_by_role("heading").count()
        page.reload()
        expect(before=False,enabled=False,historyOpen=False,habitual=[],favorites=["rice"])
        # Residual Perfection Pass scenarios. All previous assertions remain.
        click("favorite-rice")
        state = expect(favorites=[], enabled=False, habitual=[], recent=[])
        assert "manual-empty" in state["rects"] and "manual-rice" not in state["rects"]
        shot("r3-empty")
        click("habits")
        state = expect(favorites=[],enabled=True,habitual=["harira","rice"])
        assert "manual-empty" in state["rects"] and "habitual-harira" in state["rects"]
        shot("r3-empty-on")
        desktop = width == 1280 and scale == 1
        if desktop:
            expect_locator(page.get_by_role("switch",checked=True)).to_have_count(1)
            expect_locator(page.get_by_role("checkbox",checked=True)).to_have_count(0)
            receipt["ariaDynamicOn"] = page.locator("body").aria_snapshot()
        click("favorite-harira")
        state = expect(favorites=["harira"],enabled=True,habitual=["harira","rice"])
        assert "manual-harira" in state["rects"] and "manual-empty" not in state["rects"]
        click("habits")
        state = expect(favorites=["harira"],enabled=False,habitual=[])
        assert "habitual-harira" not in state["rects"] and "manual-harira" in state["rects"]
        shot("r3-reselected-off")
        if desktop:
            expect_locator(page.get_by_role("switch",checked=False)).to_have_count(1)
            expect_locator(page.get_by_role("checkbox",checked=True)).to_have_count(1)
            receipt["ariaDynamicOff"] = page.locator("body").aria_snapshot()
        click("history")
        expect(historyOpen=True,recent=["rice","harira","baghrir","msemen"])
        click("habits")
        expect(favorites=["harira"],enabled=True,historyOpen=True,habitual=["harira","rice"])
        shot("r3-before-reload")
        # No reset here: reload a genuinely non-default state.
        page.reload()
        state = expect(before=False,enabled=False,historyOpen=False,habitual=[],recent=[],favorites=["rice"])
        assert "manual-rice" in state["rects"] and "manual-harira" not in state["rects"]
        assert "habitual-harira" not in state["rects"] and "recent-harira" not in state["rects"]
        shot("r3-after-reload")
        receipt["perfection"] = {"emptyFavorites":"PASS","independentHabits":"PASS","reselect":"PASS","reloadNonDefault":"PASS","dynamicAria":"PASS" if desktop else "N/A: desktop-specific tree check"}
        receipt["storage"] = page.evaluate("""async () => ({
            local:localStorage.length, session:sessionStorage.length, cookies:document.cookie.length,
            databases: typeof indexedDB.databases==='function' ? (await indexedDB.databases()).length : null,
            caches:typeof caches==='undefined'?null:(await caches.keys()).length,
            workers: navigator.serviceWorker ? (await navigator.serviceWorker.getRegistrations()).length : null
        })""")
        assert all(v in (0,None) for v in receipt["storage"].values()), receipt["storage"]
        assert not blocked and not page_errors and not downloads, (blocked,page_errors,downloads)
        assert read()["errors"] == 0
        prior = {f["frame"]:f for f in REFERENCE["frames"] if f["case"]==case}
        assert len(prior)==5
        compared = []
        for f in receipt["frames"]:
            if f["name"] in prior:
                ref = prior[f["name"]]
                assert (f["width"],f["height"]) == (ref["width"],ref["height"])
                compared.append({"frame":f["name"],"referenceSha256":ref["sha256"],"actualSha256":f["sha256"],"byteIdentical":ref["sha256"]==f["sha256"]})
        assert len(compared)==5
        # Image bytes can differ due to browser/renderer timing; retain differences for
        # visual review, never treat a nonidentical hash as a visual PASS.
        receipt["referenceComparisons"] = compared
        receipt["verdict"]="PASS"
        print("D10_CASE_PASS",case,flush=True)
    except Exception as exc:
        receipt["failure"] = traceback.format_exc()
        try:
            receipt["failureState"] = read()
        except Exception:
            pass
        raise
    finally:
        receipt.update(blocked=blocked,pageErrors=page_errors,downloads=downloads)
        (PROOF / "matrix.json").write_text(json.dumps(records,indent=2),encoding="utf-8")
        ctx.close()

server=http.server.ThreadingHTTPServer(("127.0.0.1",0),partial(Handler,directory=str(ROOT)))
Thread(target=server.serve_forever,daemon=True).start()
origin=f"http://127.0.0.1:{server.server_port}"
failures=[]
try:
    with sync_playwright() as p:
        browser=getattr(p,ENGINE).launch()
        target = os.environ.get("D10_TARGET", "full")
        assert target in ("full", "fr-390")
        if target == "fr-390":
            assert ENGINE == "chromium"
        for locale in (("fr",) if target == "fr-390" else ("fr","ar")):
            for width,height,scale in (((390,844,1),) if target == "fr-390" else ((390,844,1),(430,932,1),(768,1024,1),
                                       (1280,900,1),(390,844,2),(430,932,2))):
                try:
                    exercise(browser,origin,locale,width,height,scale)
                except Exception as exc:
                    failures.append(traceback.format_exc())
                    print("D10_CASE_FAIL",locale,width,height,scale,str(exc),flush=True)
        browser.close()
finally:
    server.shutdown()
expected_count = 1 if target == "fr-390" else 12
assert len(records)==expected_count and not failures, failures
print("D10_BROWSER_PASS", ENGINE, f"{expected_count}/{expected_count}",flush=True)