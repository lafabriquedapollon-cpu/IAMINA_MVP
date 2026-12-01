"""D9-B actual BEFORE, injected synthetic dependencies, no patient data."""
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

ENGINE = os.environ["D9B_ENGINE"]
SOURCE = os.environ["EXPECTED_SHA"]
ROOT = Path(os.environ["D9A_WEB"]).resolve()
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d9-a-proof"
PROOF.mkdir(exist_ok=True)
assert ENGINE in ("chromium", "webkit") and (ROOT / "index.html").is_file()
records = []

class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

def exercise(browser, origin, lang, w, h, large, scenario):
    label = f"{ENGINE}-{lang}-{w}x{h}-scale{2 if large else 1}-{scenario}"
    receipt = dict(source_sha=SOURCE, engine=ENGINE, browser_version=browser.version,
                   case=label, frames=[], states={}, verdict="FAIL")
    ctx = browser.new_context(viewport={"width": w, "height": h},
        device_scale_factor=1, locale=lang, has_touch=w < 600, service_workers="block")
    blocked, errors, downloads, local_fonts = [], [], [], []
    font_receipt = json.loads((PROOF / "font-preparation.json").read_text())
    assert font_receipt["source_sha"] == SOURCE
    expected_fonts = {"/" + item["local_path"]: item["font_sha256"] for item in font_receipt["fonts"]}
    assert len(expected_fonts) == 6
    assert sum(item["digest_pinned"] for item in font_receipt["fonts"]) == 4
    assert {item["observed_path_sha256"] for item in font_receipt["fonts"] if not item["digest_pinned"]} == {
        "433e5fdd5ffd993a78ce7b5895118216e5dcc4c2825d69bceac1b4166a86d17e",
        "67e864200c640522db7faa639756473c84566ad2ffe6208b414ba5e9ec817e3e",
    }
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
        return page.evaluate("JSON.parse(d9bRead())")
    def wait(key, present=True):
        page.wait_for_function("([k,p])=>typeof d9bRead==='function'&&Boolean(JSON.parse(d9bRead())[k])===p",
                               arg=[key,present], timeout=20000)
    def shot(stage):
        state = ui()
        assert state['direction'] == ('rtl' if lang == 'ar' else 'ltr')
        assert state['scale'] == (2 if large else 1)
        assert state['forbiddenCalls'] == 0 and state['historyReads'] == 1
        assert state['selected'] == (['fries','rice'] if scenario == 'selected' else [])
        assert state['favorites'] == (['rice'] if scenario == 'favorite' else [])
        assert state['portionCount'] == 0
        assert 'meal-food-search' in state and 'meal-photo-button' in state
        if scenario == 'selected':
            assert 'meal-selected-fries' in state and 'meal-selected-rice' in state
        if scenario == 'favorite':
            assert 'meal-favorite-row-rice' in state
        path = PROOF / f"{label}-{stage}.png"
        page.screenshot(path=str(path), animations='disabled', timeout=15000)
        with Image.open(path) as img:
            assert img.size == (w,h)
            assert len(img.convert('RGB').getcolors(w*h) or []) > 30
        receipt['frames'].append(dict(file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), size=[w,h]))
        receipt['states'][stage] = state
    def storage():
        return page.evaluate("""async () => ({
          local:localStorage.length,session:sessionStorage.length,
          cookies:document.cookie.length,
          databases:typeof indexedDB.databases==='function'?(await indexedDB.databases()).length:null,
          caches:typeof caches==='undefined'?null:(await caches.keys()).length
        })""")
    try:
        page.goto(origin + '/?' + urlencode(dict(lang=lang,large=int(large),scenario=scenario)),wait_until='load')
        wait('fixture')
        initial=storage()
        assert initial['local']==initial['session']==initial['cookies']==0
        if scenario == 'favorite':
            wait('meal-favorite-row-rice')
        shot('initial')
        page.wait_for_load_state('networkidle')
        shot('settled')
        final=storage()
        receipt['storageBefore']=initial
        receipt['storageAfter']=final
        assert initial==final
        assert not blocked and not errors and not downloads
        assert all(x['status']==200 and x['local'] and x['expected'] for x in local_fonts)
        # Existing layout defects are evidence, not hidden by the BEFORE gate.
        receipt['baselineLayoutErrors']=ui()['errors']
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
        print('D9B_BEFORE_CASE',label,receipt['verdict'],flush=True)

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
        print("D9B_BEFORE_FAILURE", records[-1]["case"], type(exc).__name__,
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
                    for w,h,large in ((390,844,False),(390,844,True),(768,1024,False),(1280,900,False)):
                        for scenario in ('empty','selected','favorite'):
                            run_case(browser,origin,lang,w,h,large,scenario)
            finally:
                browser.close()
    finally:
        server.shutdown()
        thread.join()
assert len(records)==24
from collections import Counter
refusals=Counter((x.get('origin'),x.get('pathDigest')) if isinstance(x,dict) else ('other',x)
                 for r in records for x in r.get('blocked',[]))
print('D9B_BEFORE_BLOCKED',json.dumps([dict(origin=k[0],pathDigest=k[1],count=v) for k,v in refusals.items()]),flush=True)
assert all(r['verdict']=='PASS' for r in records), (sum(r['verdict']=='PASS' for r in records),len(records))
print('D9B_BEFORE_PASS',SOURCE,ENGINE,len(records),flush=True)
