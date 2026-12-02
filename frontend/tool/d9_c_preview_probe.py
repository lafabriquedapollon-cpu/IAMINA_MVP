"""D9-B synthetic AFTER: actual browser actions, no patient data."""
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
VARIANT = os.environ["D9C_VARIANT"]
assert VARIANT in ("before","after")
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
        return page.evaluate("JSON.parse(d9bRead())")
    def wait(key, present=True):
        page.wait_for_function("([k,p])=>typeof d9bRead==='function'&&Boolean(JSON.parse(d9bRead())[k])===p",
                               arg=[key,present], timeout=20000)
    def frame_barrier():
        page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
    def stage(value):
        receipt['lastAction']='stage:'+value
        marker={'home':'home','browse':'browse','quantity':'quantity',
                'unknown':'unknown','review':'reviewing','done':'done','locked':'locked'}[value]
        page.wait_for_function("([v,k])=>{const s=JSON.parse(d9bRead());return s.stage===v&&Boolean(s[k])}",
                               arg=[value,marker],timeout=20000)
        frame_barrier()
        s=ui()
        assert s['stage']==value and marker in s,(value,marker)

    def shot(name):
        page.wait_for_load_state('networkidle')
        state=ui()
        assert state['errors']==0
        assert state['keyCollisions']==[]
        assert state['direction']==('rtl' if lang=='ar' else 'ltr')
        assert state['scale']==(2 if large else 1)
        for key,r in state.items():
            if isinstance(r,dict) and 'enabled' in r:
                assert r['h']>=48 and r['w']>=48,(key,r)
        for t in state['texts']:
            assert not t['exceeded'] and t['x']>=-1 and t['x']+t['w']<=w+1,t
        path=PROOF/f"{label}-{name}.png"
        page.screenshot(path=str(path),animations='disabled',timeout=15000)
        with Image.open(path) as img:
            assert img.size==(w,h)
            assert len(img.convert('RGB').getcolors(w*h) or [])>30
        receipt['frames'].append(dict(file=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),size=[w,h]))
        receipt['states'][name]=state
    def reveal(key):
        wait(key)
        for _ in range(30):
            r=ui()[key]
            x,y=r['x']+r['w']/2,r['y']+r['h']/2
            viewport=ui()['scroll']
            top=max(0,viewport['y'])
            bottom=min(h,viewport['y']+viewport['h'])
            if top+8<=r['y'] and r['y']+r['h']<=bottom-8:
                page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
                settled=ui().get(key)
                if settled and all(abs(settled[k]-r[k])<0.5 for k in ('x','y','w','h')):
                    break
                continue
            page.mouse.move(w/2,(top+bottom)/2)
            page.mouse.wheel(0,max(-420,min(420,y-(top+bottom)/2)))
            page.wait_for_timeout(150)
        assert 0<x<w and top+8<=r['y'] and r['y']+r['h']<=bottom-8,(key,r)
        return x,y
    def click(key):
        receipt['lastAction']='click:'+key
        x,y=reveal(key)
        assert ui()[key].get('enabled',True),key
        if w<600:
            page.touchscreen.tap(x,y)
        else:
            page.mouse.click(x,y)
    def fill(raw):
        fixtures=['أرز','riz','1,000','١٢٥٫٢٥','125,25',
                  '<invalid>','طبق مغربي','Plat maison','طبق مصحح','Plat corrigé',
                  '125,5','١٢٥٫٥','NaN','1٫125','1']
        expected=fixtures.index(raw)
        click('editor')
        receipt['lastAction']='input:'+str(expected)
        page.wait_for_function('JSON.parse(d9bRead()).inputFocused===true')
        native=page.locator('textarea:focus, input:focus, [contenteditable="true"]:focus')
        assert native.count()==1
        if ui()['fieldLength']!=0:
            native.press('ControlOrMeta+A')
            native.press('Backspace')
            page.wait_for_function("JSON.parse(d9bRead()).fieldLength===0",timeout=20000)
            frame_barrier()
        assert ui()['inputFocused'] and native.count()==1
        # Unicode input event through the real browser keyboard; no controller injection.
        page.keyboard.insert_text(raw)
        page.wait_for_function("i=>JSON.parse(d9bRead()).fieldFixture===i",arg=expected,timeout=20000)
        frame_barrier()
    def measure_visible_without_scroll():
        frame_barrier()
        state=ui()
        r=state['measure']
        viewport=state['scroll']
        top=max(0,viewport['y'])
        bottom=min(h,viewport['y']+viewport['h'])
        assert top<=r['y'] and r['y']+r['h']<=bottom,('measure-not-in-initial-viewport',r,viewport)
        assert not state['inputFocused'], 'unexpected autofocus'
    def empty(owner='a'):
        stage('home')
        wait('review')
        frame_barrier()
        s=ui()
        assert s['owner']==owner and s['rows']==[] and not s['hasReview']
        assert s['fieldLength']==0 and not s['review']['enabled']
    def add(food):
        click('add-food')
        stage('browse')
        click('add-'+food)
        stage('home')
        return next(r['id'] for r in ui()['rows'] if r['foodId']==food)
    def edit(line):
        click('edit-'+str(line))
        stage('quantity')
    def back():
        click('back-home')
        stage('home')
    def row(line):
        return next(r for r in ui()['rows'] if r['id']==line)
    def kind(line,value):
        page.wait_for_function("([id,k])=>JSON.parse(d9bRead()).rows.some(r=>r.id===id&&r.kind===k)",arg=[line,value])
    def storage():
        return page.evaluate("""async () => ({
          local:localStorage.length,session:sessionStorage.length,
          cookies:document.cookie.length,
          databases:typeof indexedDB.databases==='function'?(await indexedDB.databases()).length:null,
          caches:typeof caches==='undefined'?null:(await caches.keys()).length
        })""")
    try:
        fixture=scenario if scenario in ('empty','selected','favorite') else 'empty'
        page.goto(origin+'/?'+urlencode(dict(lang=lang,large=int(large),scenario=fixture)),wait_until='load')
        wait('fixture')
        stage('home')
        initial=storage()
        assert initial['local']==initial['session']==initial['cookies']==0
        if scenario in ('empty','selected','favorite'):
            state=ui()
            assert state['owner']=='a' and not state['hasReview']
            assert [r['foodId'] for r in state['rows']]==(['fries','rice'] if scenario=='selected' else [])
            assert all(r['kind']=='unset' for r in state['rows'])
            assert state['favorites']==(['rice'] if scenario=='favorite' else [])
            shot('settled')
        elif scenario=='journey':
            empty()
            shot('initial')
            f=add('fries')
            assert not ui()['review']['enabled']
            edit(f)
            click('mode-natural')
            click('portion-half_portion')
            kind(f,'natural')
            assert row(f)['portionId']=='half_portion'
            reveal('portion-half_portion')
            shot('natural')
            back()
            click('add-food')
            stage('browse')
            fill('أرز' if lang=='ar' else 'riz')
            wait('add-rice')
            click('add-rice')
            stage('home')
            r=next(x['id'] for x in ui()['rows'] if x['foodId']=='rice')
            edit(r)
            click('mode-grams')
            wait('measure')
            fill('1,000')
            wait('invalid')
            kind(r,'unset')
            reveal('invalid')
            shot('ambiguous')
            fill('١٢٥٫٢٥' if lang=='ar' else '125,25')
            wait('invalid',False)
            kind(r,'grams')
            assert row(r)['thousandths']==125250
            reveal('measure')
            shot('measured')
            back()
            click('add-unknown')
            stage('unknown')
            fill('<invalid>')
            click('unknown-apply')
            wait('invalid')
            assert len(ui()['rows'])==2
            reveal('invalid')
            shot('unknown-rejected')
            fill('طبق مغربي' if lang=='ar' else 'Plat maison')
            wait('invalid',False)
            click('unknown-apply')
            stage('home')
            u=next(x['id'] for x in ui()['rows'] if x['foodId'] is None)
            assert row(u)['fixtureName'] and not ui()['review']['enabled']
            edit(u)
            click('mode-unknown')
            kind(u,'unknown')
            back()
            click('review')
            stage('review')
            assert ui()['hasReview'] and len(ui()['rows'])==3
            shot('review-three')
            click('modify')
            stage('home')
            assert not ui()['hasReview']
            click('rename-'+str(u))
            stage('unknown')
            fill('طبق مصحح' if lang=='ar' else 'Plat corrigé')
            click('unknown-apply')
            stage('home')
            assert row(u)['fixtureName'] and row(u)['kind']=='unset'
            assert not ui()['review']['enabled']
            edit(u)
            click('mode-unknown')
            kind(u,'unknown')
            back()
            click('remove-'+str(r))
            page.wait_for_function("id=>!JSON.parse(d9bRead()).rows.some(r=>r.id===id)",arg=r)
            assert len(ui()['rows'])==2
            click('review')
            stage('review')
            reveal('confirm')
            shot('review-corrected')
            click('confirm')
            stage('done')
            assert ui()['rows']==[] and not ui()['hasReview']
            shot('simulated')
            back()
            empty()
        elif scenario=='catalogue':
            empty()
            cases=[('baghrir','Baghrir','بغرير','half_piece'),
                   ('harcha','Harcha','حرشة','one_piece'),
                   ('batbout','Batbout','بطبوط','two_pieces'),
                   ('krachel','Krachel','قراشل','small_piece'),
                   ('chebakia','Chebakia','شباكية','large_piece'),
                   ('bissara','Bissara','بيصارة','one_bowl')]
            for food,fr,ar,portion in cases:
                click('add-food')
                stage('browse')
                click('editor')
                page.wait_for_function('JSON.parse(d9bRead()).inputFocused===true')
                query=ar if lang=='ar' else fr
                receipt['lastAction']='catalogue-search:'+food
                native=page.locator('textarea:focus, input:focus, [contenteditable="true"]:focus')
                native.wait_for(state='attached',timeout=20000)
                frame_barrier()
                assert ui()['inputFocused'] and native.count()==1
                assert ui()['fieldLength']==0
                page.keyboard.insert_text(query)
                page.wait_for_function("n=>JSON.parse(d9bRead()).fieldLength===n",arg=len(query),timeout=20000)
                frame_barrier()
                wait('add-'+food)
                click('add-'+food)
                stage('home')
                line=next(r['id'] for r in ui()['rows'] if r['foodId']==food)
                edit(line)
                wait('mode-unknown')
                if VARIANT=='after':
                    wait('mode-natural')
                    click('mode-natural')
                    click('portion-'+portion)
                    kind(line,'natural')
                    assert row(line)['portionId']==portion and row(line)['thousandths'] is None
                    reveal('portion-'+portion)
                else:
                    assert 'mode-natural' not in ui()
                    click('mode-unknown')
                    kind(line,'unknown')
                    reveal('mode-unknown')
                shot(food)
                back()
            click('review')
            stage('review')
            assert ui()['hasReview'] and len(ui()['rows'])==6
            assert all(r['kind']==('natural' if VARIANT=='after' else 'unknown') and r['thousandths'] is None for r in ui()['rows'])
            shot('six-review')
            click('modify')
            stage('home')
            line=next(r['id'] for r in ui()['rows'] if r['foodId']=='bissara')
            edit(line)
            click('mode-ml')
            wait('measure')
            if VARIANT=='after':
                measure_visible_without_scroll()
                shot('decimal-initial')
            fill('1,000')
            wait('invalid')
            kind(line,'unset')
            if VARIANT=='after':
                fill('1')
                kind(line,'millilitres')
                click('decimal-separator')
                page.wait_for_function("JSON.parse(d9bRead()).fieldExactFixture===1")
                kind(line,'unset')
                click('editor')
                page.wait_for_function('JSON.parse(d9bRead()).inputFocused===true')
                page.keyboard.press('End')
                page.keyboard.insert_text('125')
                page.wait_for_function("JSON.parse(d9bRead()).fieldExactFixture===2")
                kind(line,'millilitres')
            else:
                fill('1٫125')
                kind(line,'millilitres')
            assert row(line)['thousandths']==1125
            reveal('measure')
            shot('decimal-input')
            back()
            click('review')
            stage('review')
            assert row(line)['thousandths']==1125
            if VARIANT=='after':
                assert ui()['renderedExact'][str(line)] is True
                reveal('observed-value-'+str(line))
            shot('decimal-review')
            click('modify')
            stage('home')
            edit(line)
            wait('measure')
            if VARIANT=='after':
                measure_visible_without_scroll()
                assert ui()['fieldExactFixture']==2
                assert ui()['renderedExact'][str(line)] is True
            assert row(line)['thousandths']==1125
            shot('decimal-reedit')
            click('owner-b')
            empty('b')
        elif scenario=='volume':
            empty()
            tea=add('mint_tea')
            edit(tea)
            wait('mode-ml')
            assert 'mode-grams' not in ui()
            click('mode-natural')
            click('portion-half_glass')
            kind(tea,'natural')
            assert row(tea)['portionId']=='half_glass' and row(tea)['thousandths'] is None
            shot('tea-household')
            click('mode-ml')
            wait('measure')
            kind(tea,'unset')
            assert row(tea)['portionId'] is None and row(tea)['thousandths'] is None
            fill('١٢٥٫٥' if lang=='ar' else '125,5')
            kind(tea,'millilitres')
            assert row(tea)['thousandths']==125500
            reveal('measure')
            shot('tea-ml')
            fill('1,000')
            wait('invalid')
            kind(tea,'unset')
            assert row(tea)['thousandths'] is None
            reveal('invalid')
            shot('tea-ambiguous')
            back()
            wait('review')
            assert not ui()['review']['enabled']
            edit(tea)
            click('mode-ml')
            wait('measure')
            fill('١٢٥٫٥' if lang=='ar' else '125,5')
            kind(tea,'millilitres')
            back()
            edit(tea)
            wait('measure')
            assert ui()['fieldLength']>0 and row(tea)['thousandths']==125500
            fill('NaN')
            wait('invalid')
            kind(tea,'unset')
            assert row(tea)['thousandths'] is None
            fill('١٢٥٫٥' if lang=='ar' else '125,5')
            kind(tea,'millilitres')
            back()
            click('add-unknown')
            stage('unknown')
            fill('طبق مغربي' if lang=='ar' else 'Plat maison')
            click('unknown-apply')
            stage('home')
            u=next(x['id'] for x in ui()['rows'] if x['foodId'] is None)
            assert row(u)['fixtureName']
            edit(u)
            wait('mode-ml')
            assert 'mode-natural' not in ui() and 'mode-grams' in ui()
            click('mode-ml')
            wait('measure')
            fill('1٫125')
            kind(u,'millilitres')
            assert row(u)['thousandths']==1125
            back()
            click('review')
            stage('review')
            assert ui()['hasReview'] and len(ui()['rows'])==2
            assert row(tea)['thousandths']==125500 and row(u)['thousandths']==1125
            assert all(r['kind']=='millilitres' and r['portionId'] is None for r in ui()['rows'])
            shot('volume-review')
            click('modify')
            stage('home')
            edit(u)
            wait('measure')
            assert ui()['fieldLength']>0
            click('mode-grams')
            wait('measure')
            kind(u,'unset')
            assert row(u)['thousandths'] is None and ui()['fieldLength']==0
            fill('١٢٥٫٥' if lang=='ar' else '125,5')
            kind(u,'grams')
            assert row(tea)['kind']=='millilitres' and row(tea)['thousandths']==125500
            assert row(u)['kind']=='grams' and row(u)['thousandths']==125500
            click('owner-b')
            empty('b')
            assert ui()['favorites']==[]
            shot('volume-owner-b')
            click('owner-a')
            empty()
            shot('volume-owner-a')
        elif scenario=='owner':
            empty()
            click('add-food')
            stage('browse')
            click('fav-rice')
            page.wait_for_function("JSON.parse(d9bRead()).favorites.includes('rice')")
            assert ui()['rows']==[]
            back()
            click('favorite-add-rice')
            page.wait_for_function("JSON.parse(d9bRead()).rows.length===1")
            r=ui()['rows'][0]['id']
            edit(r)
            click('mode-unknown')
            kind(r,'unknown')
            back()
            click('review')
            stage('review')
            click('owner-b')
            page.wait_for_function("JSON.parse(d9bRead()).owner==='b'")
            empty('b')
            assert ui()['favorites']==[]
            shot('owner-b')
            click('add-food')
            stage('browse')
            click('fav-fries')
            page.wait_for_function("JSON.parse(d9bRead()).favorites.includes('fries')")
            back()
            click('owner-a')
            page.wait_for_function("JSON.parse(d9bRead()).owner==='a'")
            empty()
            assert ui()['favorites']==['rice']
            shot('owner-a')
            click('lock')
            stage('locked')
            assert ui()['owner'] is None and ui()['rows']==[] and ui()['favorites']==[]
            assert 'add-food' not in ui()
            shot('locked')
            click('owner-a')
            empty()
            click('favorite-remove-rice')
            page.wait_for_function("JSON.parse(d9bRead()).favorites.length===0")
            click('owner-b')
            page.wait_for_function("JSON.parse(d9bRead()).owner==='b'")
            empty('b')
            assert ui()['favorites']==['fries']
            page.reload(wait_until='load')
            wait('fixture')
            empty()
            assert ui()['favorites']==[]
            shot('reload-empty')
        elif scenario=='keyboard':
            empty()
            for _ in range(12):
                page.keyboard.press('Tab')
                if ui()['add-food']['focused']:
                    break
            assert ui()['add-food']['focused']
            shot('keyboard-focus')
            page.keyboard.press('Enter')
            stage('browse')
            click('add-fries')
            stage('home')
            click('discard')
            page.wait_for_function("JSON.parse(d9bRead()).rows.length===0")
            empty()
            shot('discarded')
        else:
            raise AssertionError(scenario)
        page.wait_for_load_state('networkidle')
        final=storage()
        receipt['storageBefore']=initial
        receipt['storageAfter']=final
        assert initial==final and all(v==0 for v in final.values())
        assert not blocked and not errors and not downloads
        assert all(x['status']==200 and x['local'] and x['expected'] for x in local_fonts)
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
        print('D9C_UI_CASE',label,receipt['verdict'],flush=True)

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
        print("D9C_UI_FAILURE", records[-1]["case"], type(exc).__name__,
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
                        scenarios=('empty','selected','favorite','journey','volume','catalogue') if VARIANT=='after' else ('catalogue',)
                        for scenario in scenarios:
                            run_case(browser,origin,lang,w,h,large,scenario)
                    if VARIANT=='after':
                        run_case(browser,origin,lang,390,844,False,'owner')
                        run_case(browser,origin,lang,1280,900,False,'keyboard')
            finally:
                browser.close()
    finally:
        server.shutdown()
        thread.join()
assert len(records)==(52 if VARIANT=='after' else 8)
from collections import Counter
refusals=Counter((x.get('origin'),x.get('pathDigest')) if isinstance(x,dict) else ('other',x)
                 for r in records for x in r.get('blocked',[]))
print('D9C_UI_BLOCKED',json.dumps([dict(origin=k[0],pathDigest=k[1],count=v) for k,v in refusals.items()]),flush=True)
assert all(r['verdict']=='PASS' for r in records),(sum(r['verdict']=='PASS' for r in records),len(records))
print('D9C_UI_PASS',SOURCE,ENGINE,len(records),flush=True)
