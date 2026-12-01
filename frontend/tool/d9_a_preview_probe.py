"""Synthetic D9-A proof. No real patient input; no content logging."""
import hashlib
import http.server
import json
import os
import threading
from functools import partial
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit
from PIL import Image
from playwright.sync_api import sync_playwright

ENGINE = os.environ["D9A_ENGINE"]
SOURCE = os.environ["EXPECTED_SHA"]
ROOT = Path(os.environ["D9A_WEB"]).resolve()
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d9-a-proof"
PROOF.mkdir(exist_ok=True)
assert ENGINE in ("chromium", "webkit") and (ROOT / "index.html").is_file()
OPTIONS = {
    "fries": ("half_portion","one_portion","two_portions","small_portion","medium_portion","large_portion"),
    "rice": ("half_plate","one_plate","two_plates","small_plate","medium_plate","large_plate","half_bowl","one_bowl","two_bowls"),
    "mint_tea": ("half_glass","one_glass","two_glasses","small_glass","medium_glass","large_glass"),
}
records = []

class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

def exercise(browser, origin, lang, w, h, large, food, scenario):
    label = f"{ENGINE}-{lang}-{w}x{h}-scale{2 if large else 1}-{food}-{scenario}"
    receipt = dict(source_sha=SOURCE, engine=ENGINE, browser_version=browser.version,
                   case=label, frames=[], states={}, verdict="FAIL")
    ctx = browser.new_context(viewport={"width": w, "height": h},
        device_scale_factor=1, locale=lang, has_touch=w < 600, service_workers="block")
    blocked, errors, downloads, local_fonts = [], [], [], []
    font_receipt = json.loads((PROOF / "font-preparation.json").read_text())
    assert font_receipt["source_sha"] == SOURCE
    expected_fonts = {"/" + item["local_path"]: item["font_sha256"] for item in font_receipt["fonts"]}
    assert len(expected_fonts) == 4
    assert all(item["digest_pinned"] for item in font_receipt["fonts"])
    for path, digest in expected_fonts.items():
        assert hashlib.sha256((ROOT / path.lstrip('/')).read_bytes()).hexdigest() == digest
    def guard(route):
        req = route.request
        u = urlsplit(req.url)
        local = (u.scheme, u.netloc) == (urlsplit(origin).scheme, urlsplit(origin).netloc)
        # Resolve encoded asset names exactly as the static HTTP handler does.
        # Never permit a path outside the built fixture, even through a symlink.
        target = (ROOT / unquote(u.path).lstrip("/")).resolve()
        static = target.is_relative_to(ROOT) and (target == ROOT or target.is_file())
        if (local and req.method == "GET" and static) or req.url.startswith(("data:", "blob:")):
            route.continue_()
        else:
            host = u.hostname or ""
            blocked.append({
                "method": req.method,
                "resourceType": req.resource_type,
                "origin": "local" if local else "external",
                "hostClass": host if host in ("fonts.gstatic.com", "fonts.googleapis.com", "www.gstatic.com") else hashlib.sha256(host.encode()).hexdigest(),
                "pathDigest": hashlib.sha256(u.path.encode()).hexdigest(),
                "queryPresent": bool(u.query),
                "localStatic": static if local else False,
            })
            route.abort()
    ctx.route("**/*", guard)
    page = ctx.new_page()
    page.on("pageerror", lambda _: errors.append("pageerror"))
    page.on("download", lambda _: downloads.append("download"))
    page.on("websocket", lambda _: blocked.append("websocket"))
    def observe_font(response):
        u = urlsplit(response.url)
        if u.path.startswith("/qa-font-fallback/"):
            local_fonts.append({
                "status": response.status,
                "local": (u.scheme, u.netloc) == (urlsplit(origin).scheme, urlsplit(origin).netloc),
                "expected": u.path in expected_fonts,
                "pathDigest": hashlib.sha256(u.path.encode()).hexdigest(),
            })
    page.on("response", observe_font)
    def ui():
        return page.evaluate("JSON.parse(d9aRead())")
    def wait(key, present=True):
        page.wait_for_function("([k,p])=>typeof d9aRead==='function'&&Boolean(JSON.parse(d9aRead())[k])===p",
                               arg=[key,present], timeout=20000)
    def validate(state, expected_lang):
        assert state["errors"] == 0
        assert state["direction"] == ("rtl" if expected_lang == "ar" else "ltr")
        assert state["scale"] == (2 if large else 1)
        if scenario != 'before':
            for k, r in state.items():
                if k.startswith(('food-', 'mode-', 'portion-')) or k in ('review','confirm','modify','exit','back'):
                    assert r['h'] >= 48 and r['w'] >= 48, (k,r)
            for t in state["texts"]:
                assert not t["exceeded"], t
                assert t["x"] >= -1 and t["x"] + t["w"] <= w + 1, t
    current_lang = lang
    def shot(stage):
        state = ui()
        validate(state,current_lang)
        path = PROOF / f"{label}-{stage}.png"
        page.screenshot(path=str(path), animations="disabled", timeout=15000)
        with Image.open(path) as img:
            assert img.size == (w,h)
            assert len(img.convert("RGB").getcolors(w*h) or []) > 30
        receipt["frames"].append(dict(file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                                       size=[w,h]))
        receipt["states"][stage] = state
    def reveal(key):
        wait(key)
        for _ in range(20):
            r = ui()[key]
            x, y = r["x"]+r["w"]/2, r["y"]+r["h"]/2
            viewport = ui()["scroll"]
            top = max(0, viewport["y"])
            bottom = min(h, viewport["y"]+viewport["h"])
            if top+8 <= r["y"] and r["y"]+r["h"] <= bottom-8:
                break
            page.mouse.move(w/2,(top+bottom)/2)
            page.mouse.wheel(0, max(-400,min(400,y-(top+bottom)/2)))
            page.wait_for_timeout(150)
        assert 0 < x < w and top+8 <= r["y"] and r["y"]+r["h"] <= bottom-8, (key,r)
        return x, y
    def click(key):
        x,y = reveal(key)
        assert ui()[key].get("enabled",True), key
        if w < 600:
            page.touchscreen.tap(x,y)
        else:
            page.mouse.click(x,y)
    def empty():
        state=ui()
        assert not state['hasDraft'] and not state['hasReview']
        assert state['inputLength']==0
        assert 'confirm' not in state
        assert not state['review']['enabled']
    def fill(text):
        click('editor')
        page.wait_for_function('JSON.parse(d9aRead()).inputFocused===true')
        native=page.locator('textarea:focus, input:focus, [contenteditable="true"]:focus')
        assert native.count()==1
        native.fill(text)
    def observe_exact():
        expected='exact1255' if food=='mint_tea' else 'exact12525'
        page.wait_for_function('k=>JSON.parse(d9aRead())[k]===true',arg=expected)
        assert ui()['unit']==('millilitres' if food=='mint_tea' else 'grams')
    def verify_review(option=None):
        click('review')
        wait('reviewing')
        assert ui()['hasReview'] and ui()['reviewFood']==food
        if option is not None:
            assert ui()['reviewUnit']=='natural' and ui()['reviewPortion']==option
        else:
            expected='review1255' if food=='mint_tea' else 'review12525'
            assert ui()[expected]
            value=('125' + ('٫' if lang=='ar' else ',') +
                   ('5 mL' if food=='mint_tea' else '25 g'))
            assert ui()['review-value']['fixtureNumber']==value
            assert ui()['review-value']['direction']=='ltr'
        reveal('review-value')
        shot('review')
    def complete():
        reveal('confirm')
        shot('confirmation')
        click('confirm')
        wait('done')
        assert not ui()['hasDraft'] and not ui()['hasReview'] and ui()['food'] is None
        assert ui()['inputLength']==0 and 'confirm' not in ui()
        shot('simulated')
        click('back')
        wait('edit')
        empty()
        assert ui()['food'] is None
        shot('reset')
    def storage():
        return page.evaluate("""async () => ({
          local:localStorage.length,session:sessionStorage.length,
          cookies:document.cookie.length,
          databases:typeof indexedDB.databases==='function'?(await indexedDB.databases()).length:null,
          caches:typeof caches==='undefined'?null:(await caches.keys()).length
        })""")
    try:
        page.goto(origin + "/?" + urlencode(dict(lang=lang,large=int(large),
                   before=int(scenario=="before"),food=food)),wait_until="load")
        wait('fixture')
        initial=storage()
        assert initial['local']==initial['session']==initial['cookies']==0
        if scenario=='before':
            wait('before')
            assert 'mode-natural' not in ui() and 'confirm' not in ui()
            shot('existing')
            page.wait_for_load_state('networkidle')
            shot('existing-settled')
        else:
            wait('edit')
            empty()
            assert ui()['food']==food
            shot('initial')
            page.wait_for_load_state('networkidle')
            shot('initial-settled')
            if scenario=='natural':
                assert all('portion-'+option in ui() for option in OPTIONS[food])
                reveal('options')
                shot('options')
                if w==390 and not large:
                    for option in OPTIONS[food]:
                        click('portion-'+option)
                        assert ui()['portion']==option and ui()['unit']=='natural'
                        assert not ui()['hasReview']
                else:
                    click('portion-'+OPTIONS[food][0])
                option=OPTIONS[food][-1] if w==390 and not large else OPTIONS[food][0]
                reveal('review')
                shot('selected')
                verify_review(option)
                click('modify')
                wait('edit')
                assert ui()['portion']==option and not ui()['hasReview']
                replacement=OPTIONS[food][1]
                click('portion-'+replacement)
                click('review')
                wait('reviewing')
                assert ui()['reviewPortion']==replacement
                complete()
            elif scenario in ('measured','invalid'):
                # Choosing a new input mode must invalidate the old natural value.
                click('portion-'+OPTIONS[food][0])
                click('mode-measured')
                wait('editor')
                empty()
                raw=('١٢٥٫٥' if lang=='ar' else '125,5') if food=='mint_tea' else (
                    '١٢٥٫٢٥' if lang=='ar' else '125,25')
                fill(raw)
                observe_exact()
                reveal('quantity')
                shot('measured')
                if scenario=='invalid':
                    fill('NaN')
                    wait('invalid')
                    assert not ui()['hasDraft'] and not ui()['review']['enabled']
                    reveal('invalid')
                    shot('invalid')
                    fill(raw)
                    wait('invalid',False)
                    observe_exact()
                    reveal('quantity')
                    shot('recovered')
                verify_review()
                click('modify')
                wait('editor')
                observe_exact()
                click('mode-natural')
                # The model clears synchronously; the old EditableText is
                # removed on the following Flutter frame. Observe the actual
                # transition before checking the empty form.
                wait('editor',False)
                wait('options')
                empty()
                click('mode-measured')
                wait('editor')
                wait('options',False)
                empty()
                fill(raw)
                observe_exact()
                click('review')
                wait('reviewing')
                assert ui()['review1255' if food=='mint_tea' else 'review12525']
                complete()
            elif scenario=='scope':
                click('portion-'+OPTIONS[food][0])
                click('review')
                wait('reviewing')
                page.evaluate('d9aSwitch()')
                wait('edit')
                empty()
                assert ui()['owner']=='b' and ui()['epoch']==2 and ui()['food'] is None
                shot('owner-b')
                page.evaluate('d9aSwitch()')
                page.wait_for_function('JSON.parse(d9aRead()).epoch===3')
                empty()
                assert ui()['owner']=='a' and ui()['food'] is None
                shot('owner-a')
            elif scenario=='reload':
                click('portion-'+OPTIONS[food][0])
                click('review')
                wait('reviewing')
                page.reload(wait_until='load')
                wait('edit')
                empty()
                assert ui()['food']==food
                shot('reload-empty')
            elif scenario=='keyboard':
                for _ in range(10):
                    page.keyboard.press('Tab')
                    if ui()['food-fries']['focused']:
                        break
                assert ui()['food-fries']['focused']
                shot('keyboard-focus')
                page.keyboard.press('Enter')
                page.wait_for_function("JSON.parse(d9aRead()).food==='fries'")
                empty()
                shot('keyboard-selection')
                click('portion-half_portion')
                click('exit')
                wait('edit')
                empty()
                assert ui()['food'] is None
                shot('abandoned')
            else:
                raise AssertionError(scenario)
        page.wait_for_load_state("networkidle")
        final=storage()
        receipt['storageBefore']=initial
        receipt['storageAfter']=final
        assert final==initial, (initial,final)
        assert not blocked and not errors and not downloads, ('network/privacy gate', len(blocked), len(errors), len(downloads))
        assert all(x["status"] == 200 and x["local"] and x["expected"] for x in local_fonts), local_fonts
        receipt['verdict']='PASS'
    finally:
        if receipt['verdict']!='PASS':
            try:
                receipt['failureState']=ui()
            except Exception:
                receipt['failureStateUnavailable']=True
        receipt.update(blocked=blocked,pageErrors=errors,downloads=downloads,localFonts=local_fonts)
        records.append(receipt)
        (PROOF/'matrix.json').write_text(json.dumps(records,ensure_ascii=False,indent=2))
        ctx.close()
        print('D9A_UI_CASE',label,receipt['verdict'],flush=True)

def run_case(*args):
    # Each failing case must emit its own receipt, never mask setup failures.
    previous = len(records)
    try:
        exercise(*args)
    except Exception as exc:
        if len(records) != previous + 1 or records[-1]["verdict"] != "FAIL":
            raise
        records[-1]["failureType"] = type(exc).__name__
        import traceback
        frames = traceback.extract_tb(exc.__traceback__)
        own = [x.lineno for x in frames if Path(x.filename).name == Path(__file__).name]
        records[-1]["failureLine"] = own[-1] if own else None
        (PROOF / "matrix.json").write_text(json.dumps(records, ensure_ascii=False, indent=2))
        print("D9A_CASE_FAILURE", records[-1]["case"], type(exc).__name__,
              records[-1]["failureLine"], flush=True)

with http.server.ThreadingHTTPServer(('127.0.0.1',0),partial(Handler,directory=str(ROOT))) as server:
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser=getattr(pw,ENGINE).launch()
            try:
                origin=f'http://127.0.0.1:{server.server_port}'
                for lang in ('fr','ar'):
                    for i,(w,h,large) in enumerate(((390,844,False),(768,1024,False),
                                                    (1280,900,False),(390,844,True))):
                        for food in OPTIONS:
                            for scenario in ('before','natural'):
                                run_case(browser,origin,lang,w,h,large,food,scenario)
                        food=('mint_tea','rice','fries','mint_tea')[i]
                        run_case(browser,origin,lang,w,h,large,food,'measured')
                    for scenario,food in (('invalid','rice'),('scope','mint_tea'),('reload','fries')):
                        run_case(browser,origin,lang,390,844,False,food,scenario)
                    run_case(browser,origin,lang,1280,900,False,'rice','keyboard')
            finally:
                browser.close()
    finally:
        server.shutdown()
        thread.join()
assert len(records)==64
from collections import Counter
refusals = Counter((x.get('origin'), x.get('pathDigest')) if isinstance(x, dict) else ('other', x)
                   for r in records for x in r.get('blocked', []))
print('D9A_BLOCKED_SUMMARY', json.dumps([{'origin': k[0], 'pathDigest': k[1], 'count': v}
                                        for k,v in refusals.items()]), flush=True)
assert all(r['verdict']=='PASS' for r in records), (sum(r['verdict']=='PASS' for r in records), len(records))
print('D9A_UI_PASS',SOURCE,ENGINE,len(records),flush=True)
