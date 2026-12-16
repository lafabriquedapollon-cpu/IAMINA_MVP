"""Qualify the exact synthetic candidate under a simulated HTTPS origin.
All requests are fulfilled locally or blocked. This is not Vercel evidence."""
import contextlib
import io
import json
import mimetypes
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit
from PIL import Image
from playwright.sync_api import sync_playwright

root = Path(os.environ["RECETTE_WEB"]).resolve()
proof = Path(os.environ["RECETTE_PROOF"])
proof.mkdir(parents=True, exist_ok=True)
engine = os.environ["RECETTE_ENGINE"]
origin = os.environ["RECETTE_ORIGIN"]
headers = json.loads(Path(os.environ["RECETTE_HEADERS"]).read_text())
results = []
routes = [
    ("/dashboard", "dashboard"), ("/journal", "journal"),
    ("/summary", "reports"), ("/settings", "settings"),
    ("/ajouter?focus=meal", "add"), ("/onboarding", "onboarding"),
    ("/companion", "companion"), ("/companion/chat", "unavailable"),
    ("/importer", "unavailable"), ("/cgm", "unavailable"),
    ("/login", "unavailable"),
]

def state(page):
    return page.evaluate("JSON.parse(window.iaminaHostedState())")

def wait_screen(page, name):
    page.wait_for_function(
        """name => typeof window.iaminaHostedState === 'function' &&
        JSON.parse(window.iaminaHostedState()).screens.includes(name)""",
        arg=name, timeout=45000)
    page.wait_for_timeout(600)
    return state(page)

def assert_safe(s):
    assert s["syntheticDb"] and not s["audit"] and not s["remote"], s
    assert not s["clinicalTransport"] and not s["realUnlock"], s
    assert not s["authRequests"] and not s["errors"], s

def snap(page, name):
    data = page.screenshot(path=str(proof / (name + ".png")))
    assert len(Image.open(io.BytesIO(data)).convert("RGB").resize((100,100)).getcolors(10001) or []) >= 12

def click_key(page, key):
    page.wait_for_function(
        "key => !!JSON.parse(window.iaminaHostedState()).boxes[key]", arg=key, timeout=12000)
    for _ in range(16):
        x,y,w,h = state(page)["boxes"][key]
        cx,cy = x+w/2,y+h/2
        viewport = page.viewport_size
        if 4 < cx < viewport["width"] - 4 and 4 < cy < viewport["height"] - 4:
            page.mouse.click(cx,cy)
            page.wait_for_timeout(300)
            return
        page.mouse.move(195, 410)
        page.mouse.wheel(0, 430 if cy >= viewport["height"] - 4 else -430)
        page.wait_for_timeout(300)
    raise AssertionError("Control not visible: " + key + " bounds=" + str(state(page)["boxes"].get(key)) + " viewport=" + str(page.viewport_size))

def fill_key(page, key, text):
    click_key(page,key)
    page.keyboard.press("Control+a")
    page.keyboard.insert_text(text)
    page.wait_for_timeout(300)

def rows(page):
    return page.evaluate("async () => JSON.parse(await window.iaminaHostedRows())")

def run_case(browser, name, url, locale, fn, fail_boot=False, cpu=False, stall_reload=False):
    external, requests, errors, denied, console, font_errors, missing = [], [], [], [], [], [], []
    ctx = browser.new_context(viewport={"width":390,"height":844}, device_scale_factor=3,
        is_mobile=True, has_touch=True, locale=locale, service_workers="allow",
        user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1")
    document_count=[0]
    baseline_html=(root/"index.html").read_bytes()
    stall_html=None
    if stall_reload:
        anchor=b"window.iaminaHostedBootMark = stage => {"
        assert baseline_html.count(anchor)==1, "Unique boot callback missing"
        guard=b"if (stage === 'first-frame') return;"
        assert guard not in baseline_html
        stall_html=baseline_html.replace(anchor,anchor+guard,1)
        assert stall_html.replace(anchor+guard,anchor,1)==baseline_html
        with tempfile.TemporaryDirectory() as temp:
            scripts=re.findall(rb"<script(?:\s[^>]*)?>(.*?)</script>",stall_html,re.S|re.I)
            assert sum(guard in script for script in scripts)==1
            for i,script in enumerate(scripts):
                js=Path(temp)/f"fault-{i}.js"
                js.write_bytes(script)
                subprocess.run(["node","--check",str(js)],check=True)
        print("D22_STALL_INJECTION_PREFLIGHT_PASS",flush=True)
    def guard(route):
        u = urlsplit(route.request.url)
        host_origin = u.scheme + "://" + u.netloc
        if u.scheme == "blob":
            inner = urlsplit(u.path)
            blob_origin = inner.scheme + "://" + inner.netloc
            if (blob_origin == origin and inner.username is None and inner.password is None
                    and route.request.method == "GET"):
                requests.append("blob:local")
                route.continue_()
                return
            external.append("blocked-blob:" + blob_origin)
            route.abort()
            return
        requests.append(u.path)
        if host_origin not in (origin, "https://recette-refused.invalid"):
            external.append(u.hostname)
            route.abort()
            return
        if route.request.method not in ("GET", "HEAD") or u.path.startswith(("/api","/auth")):
            denied.append(u.path)
            route.fulfill(status=403, headers=headers, body="Denied")
            return
        p = (root / (u.path.lstrip("/") or "index.html")).resolve()
        if not p.is_relative_to(root) or not p.is_file():
            missing.append(u.path)
            route.fulfill(status=404, headers=headers, body="Not found")
            return
        if fail_boot and u.path == '/flutter_bootstrap.js':
            route.fulfill(status=503, headers=headers, body='Synthetic boot failure')
            return
        mime = "application/wasm" if p.suffix == ".wasm" else (mimetypes.guess_type(str(p))[0] or "application/octet-stream")
        body=p.read_bytes()
        if route.request.is_navigation_request() and u.path=="/":
            document_count[0]+=1
            if stall_reload and document_count[0]==2:
                # Fault injection only in intercepted second HTML response.
                if body != baseline_html:
                    errors.append("Controlled reload response is not the exact baseline HTML")
                    route.abort()
                    return
                body=stall_html
        if cpu and u.path=="/flutter_bootstrap.js":
            assert body.count(b"canvasKitForceCpuOnly: false")==1
            body=body.replace(b"canvasKitForceCpuOnly: false",b"canvasKitForceCpuOnly: true")
        route.fulfill(status=200, headers={**headers,"content-type":mime}, body=body)
    ctx.route("**/*",guard)
    page = ctx.new_page()
    live_marks=[]
    page.add_init_script("""(() => {
      if (!globalThis.PerformanceObserver) return;
      const origin=performance.timeOrigin;
      console.log('D22_LOCAL_DOCUMENT '+JSON.stringify({origin,visibility:document.visibilityState}));
      const observer=new PerformanceObserver(list=>{
        for(const e of list.getEntries()){
          if(e.name.startsWith('iamina-boot-'))
            console.log('D22_LOCAL_MARK '+JSON.stringify({origin,name:e.name,start:e.startTime,seen:performance.now()}));
        }
      });
      observer.observe({type:'mark',buffered:true});
    })()""")
    page.on("pageerror",lambda exc:errors.append(repr(exc)[:500]))
    def capture_console(msg):
        text = msg.text
        if text.startswith(("D22_LOCAL_MARK ","D22_LOCAL_DOCUMENT ")):
            live_marks.append(text)
            print("D22_LIVE",name,text,flush=True)
            return
        if msg.type in ("error","warning") and len(console)<30:
            console.append(text[:500])
        if ("fonts.gstatic.com" in text or "Failed to load font" in text or
                "engine-font-fallback/" in text and msg.type == "error"):
            font_errors.append(text[:700])
    page.on("console",capture_console)
    record={"case":name,"status":"FAIL","cpu_only":cpu}
    phase=["initial"]
    try:
        response=page.goto(url,wait_until="domcontentloaded",timeout=30000)
        assert response and response.status == 200
        record["state"]=fn(page,requests,phase)
        assert not external and not errors and not denied and not font_errors and not missing,(external,errors,denied,font_errors,missing)
        record["status"]="PASS"
    except Exception as exc:
        record["error"]=str(exc)[:1500]
        with contextlib.suppress(Exception):
            record["partial"]=diagnostic(page)
        record["phase"]=phase[0]
        with contextlib.suppress(Exception):
            page.screenshot(path=str(proof/(name+"-failure.png")),timeout=5000)
    finally:
        record.update(external=external,errors=errors,requests=requests,denied=denied,console=console,font_errors=font_errors,missing=missing,live_marks=live_marks)
        results.append(record)
        ctx.close()
        print(name,record["status"],json.dumps(record,ensure_ascii=False),flush=True)

def route_check(expected,language,path,name):
    def f(page,requests):
        s=wait_screen(page,expected)
        assert_safe(s)
        assert s["locale"] == language and s["route"] == path.split("?")[0],s
        if expected=="dashboard":
            assert "assets/images/iamina_logo_horizontal.png" in s["logos"],s
        if expected=="add":
            assert "meal-section" in s["keys"],s
            assert s["mealSynthetic"],s
        snap(page,name)
        return s
    return f

def refuse(page,requests):
    label=page.locator("#recette-refusal-label")
    label.wait_for(state="visible",timeout=10000)
    assert label.inner_text()=="RECETTE_REFUSEE"
    page.wait_for_timeout(700)
    assert page.evaluate("typeof window.iaminaHostedState")=="undefined"
    assert not [p for p in requests if p.endswith((".js",".wasm"))],requests
    return {"refused":True}

def wait_observed(page, predicate, label, seconds=15):
    # Poll read-only witnesses through DevTools; no in-page string eval or
    # changes to the tested application's CSP.
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        last = predicate()
        if last:
            return last
        page.wait_for_timeout(250)
    raise AssertionError(label + " timeout; state=" + str(state(page))[:3500])

def meal_flow(page,requests):
    s=wait_screen(page,"add")
    assert_safe(s)
    assert s["mealSynthetic"],s
    before=rows(page)
    assert before["count"]==63,before
    def stage(label):
        print("MEAL_STAGE",engine,label,json.dumps({
            "rows":rows(page),"keys":state(page)["keys"],
            "saveBox":state(page)["boxes"].get("save-log-button"),
        },ensure_ascii=False),flush=True)
        page.screenshot(path=str(proof/(engine+"-meal-"+label+".png")))
    fill_key(page,"glucose-input","137")
    stage("glucose")
    for query,food in (("pomme","apple"),("banane","banana")):
        fill_key(page,"meal-food-search",query)
        click_key(page,"meal-search-"+food)
        wait_observed(page,lambda: "meal-selected-"+food in state(page)["keys"],"selected "+food)
    stage("selected")
    for food in ("apple","banana"):
        fill_key(page,"nutrition-grams-"+food,"100")
    # Finish the current edit before touching the fixed action bar.
    page.keyboard.press("Tab")
    page.wait_for_timeout(600)
    stage("before-save")
    click_key(page,"save-log-button")
    stage("after-click")
    wait_observed(page,lambda: "post-save-receipt" in state(page)["keys"],"receipt")
    after=rows(page)
    assert after["count"]==64 and after["lastGlucose"]==137 and after["withMeal"]==1 and after["withPortions"]==1,after
    assert_safe(state(page))
    stage("receipt")
    click_key(page,"post-save-view-journal")
    assert_safe(wait_screen(page,"journal"))
    snap(page,engine+"-meal-saved")
    page.reload(wait_until="domcontentloaded")
    wait_observed(page,lambda: page.evaluate("() => typeof window.iaminaHostedRows === 'function'"),"reload",45)
    assert rows(page)["count"]==63,"Memory reset failed"
    return {"before":before,"after":after,"reload":rows(page)}

def d10_flow(page,requests):
    assert_safe(wait_screen(page,'d10-habits'))
    wait_observed(page,lambda: 'd10-hosted-enable' in state(page)['keys'],'D10 ready',45)
    assert 'd10-hosted-results' not in state(page)['keys']
    snap(page,engine+'-d10-off-'+state(page)['locale'])
    click_key(page,'d10-hosted-accept')
    click_key(page,'d10-hosted-decline')
    click_key(page,'d10-hosted-enable')
    assert 'd10-hosted-results' not in state(page)['keys']
    click_key(page,'d10-hosted-accept')
    click_key(page,'d10-hosted-enable')
    wait_observed(page,lambda: all('d10-hosted-pattern-'+k in state(page)['keys'] for k in ('measurement:08','meal:12','sleep:good')),'D10 three patterns',30)
    snap(page,engine+'-d10-on-'+state(page)['locale'])
    click_key(page,'d10-hosted-correct')
    wait_observed(page,lambda: 'd10-hosted-pattern-measurement:08' in state(page)['keys'] and 'd10-hosted-pattern-meal:12' not in state(page)['keys'],'D10 corrected',30)
    click_key(page,'d10-hosted-hide-sleep:good')
    wait_observed(page,lambda: 'd10-hosted-pattern-measurement:08' in state(page)['keys'] and 'd10-hosted-pattern-sleep:good' not in state(page)['keys'],'D10 hidden',30)
    click_key(page,'d10-hosted-delete')
    wait_observed(page,lambda: 'd10-hosted-empty' in state(page)['keys'],'D10 removed',30)
    click_key(page,'d10-hosted-stop')
    wait_observed(page,lambda: 'd10-hosted-enable' in state(page)['keys'] and 'd10-hosted-results' not in state(page)['keys'],'D10 stopped',30)
    assert_safe(state(page))
    page.reload(wait_until='domcontentloaded')
    # Reload replaces the JS realm; wait for the actual D10 screen witness
    # before polling its controls, as on initial navigation.
    assert_safe(wait_screen(page,'d10-habits'))
    wait_observed(page,lambda: 'd10-hosted-enable' in state(page)['keys'],'D10 reload OFF',45)
    assert 'd10-hosted-results' not in state(page)['keys']
    assert_safe(state(page))
    return {'d10':'PASS','state':state(page)}

def boot_receipt(page, lang):
    assert_safe(wait_screen(page, "add"))
    page.wait_for_function(
        "() => performance.getEntriesByName('iamina-boot-overlay-removed').length === 1",
        timeout=45000)
    assert page.locator("#recette-refusal").count() == 0
    marks = page.evaluate("""() => Object.fromEntries(
        performance.getEntriesByType('mark').filter(e=>e.name.startsWith('iamina-boot-'))
        .map(e=>[e.name.replace('iamina-boot-',''),e.startTime]))""")
    order = ['overlay-visible','script-requested','dart-entry','auth-ready',
             'sqlite-ready','seed-ready','services-ready','run-app',
             'first-frame','overlay-removed']
    assert all(k in marks for k in order), marks
    assert all(marks[a] <= marks[b] for a,b in zip(order, order[1:])), marks
    assert 'script-loaded' in marks and 'load-error' not in marks, marks
    assert 'slow-start' not in marks, marks
    stages = ['light-theme-start','light-theme-end','dark-theme-start','dark-theme-end','post-frame']
    assert all(k in marks for k in stages), marks
    assert marks['run-app'] <= marks['light-theme-start'] <= marks['light-theme-end'] <= marks['dark-theme-start'] <= marks['dark-theme-end'] <= marks['post-frame'] <= marks['overlay-removed'], marks
    assert state(page)['locale'] == lang and rows(page)['count'] == 63
    timings = page.evaluate("""() => performance.getEntriesByType('resource')
       .filter(e=>new URL(e.name).origin===location.origin)
       .map(e=>({path:new URL(e.name).pathname,start:e.startTime,duration:e.duration,
          decodedBytes:e.decodedBodySize,transferBytes:e.transferSize}))""")
    return {'marks':marks,'resources':timings}

def startup_flow(lang):
    def f(page,requests):
        initial=boot_receipt(page,lang)
        snap(page,engine+"-boot-"+lang+"-initial")
        page.reload(wait_until="domcontentloaded")
        reload=boot_receipt(page,lang)
        snap(page,engine+"-boot-"+lang+"-reload")
        return {'initial':initial,'reload':reload}
    return f

def bootstrap_failure(lang):
    def f(page,requests):
        page.locator("#recette-retry").wait_for(state="visible",timeout=10000)
        assert page.locator("#recette-refusal").is_visible()
        assert page.locator("#recette-refusal-label").inner_text() == (
            "تعذر التحميل. أعد المحاولة." if lang=="ar" else "Chargement interrompu. Réessayer.")
        assert page.evaluate("typeof window.iaminaHostedState")=="undefined"
        assert page.evaluate("performance.getEntriesByName('iamina-boot-overlay-removed').length")==0
        page.screenshot(path=str(proof/(engine+"-boot-failure-"+lang+".png")))
        return {'failure_visible':True,'retry_visible':True}
    return f

def diagnostic(page):
    return page.evaluate("""() => ({
      marks: Object.fromEntries(performance.getEntriesByType('mark')
        .filter(e=>e.name.startsWith('iamina-boot-'))
        .map(e=>[e.name.replace('iamina-boot-',''),e.startTime])),
      resources:performance.getEntriesByType('resource').filter(e=>new URL(e.name).origin===location.origin)
        .map(e=>({path:new URL(e.name).pathname,start:e.startTime,duration:e.duration,
          decodedBytes:e.decodedBodySize,transferBytes:e.transferSize})),
      overlay:!!document.getElementById('recette-refusal'),
      screenWitness:typeof window.iaminaHostedState==='function',
      elapsed:performance.now(),
      visibility:document.visibilityState,
      webgl2:typeof WebGL2RenderingContext!=='undefined'
    })""")

def trial(lang,name,enabled):
    def f(page,requests,phase):
        result={}
        for kind in ("initial","reload","reload-2","reload-3"):
            phase[0]=kind
            if kind!="initial":
                page.reload(wait_until="domcontentloaded",timeout=45000)
            page.wait_for_function("() => performance.getEntriesByName('iamina-boot-overlay-removed').length===1",timeout=55000)
            s=wait_screen(page,"add")
            assert_safe(s)
            assert s["locale"]==lang and rows(page)["count"]==63,s
            marks=diagnostic(page)["marks"]
            kicks=[marks[k] for k in marks if k.startswith("raster-kick-")]
            assert len(kicks)<=5 and all(marks["post-frame"] <= t <= marks["first-frame"] for t in kicks),marks
            assert marks["post-frame"] <= marks["first-frame"] <= marks["overlay-removed"],marks
            if "raster-finished" in marks:
                assert marks["raster-finished"] <= marks["raster-report"] <= marks["first-frame"],marks
            result[kind]={"marks":marks}
            panel=page.locator("#iamina-boot-diagnostic")
            if enabled:
                page.wait_for_function("() => document.getElementById('iamina-boot-diagnostic')?.textContent.includes('overlay-removed:')",timeout=5000)
                receipt=panel.inner_text()
                assert all(k in receipt for k in ("IAMINA BOOT / LOCAL","dart-entry:","first-frame:","main.dart.js","overlay-removed:")),receipt
                assert "synthetic" not in receipt and "https://" not in receipt,receipt
                assert " / kicks " in receipt,receipt
                result[kind]["receipt"]=receipt
            else:
                assert panel.count()==0
            snap(page,name+"-"+kind)
            print("D22_NAVIGATION_PASS",name,kind,json.dumps(marks),flush=True)
        return result
    return f

def refused(page,requests,phase):
    r=refuse(page,requests)
    assert page.locator("#iamina-boot-diagnostic").count()==0
    return r

def stalled_reload(page,requests,phase):
    page.wait_for_function("() => performance.getEntriesByName('iamina-boot-overlay-removed').length===1",timeout=55000)
    assert_safe(wait_screen(page,"add"))
    phase[0]="injected-reload"
    page.reload(wait_until="domcontentloaded",timeout=45000)
    page.wait_for_function("() => performance.getEntriesByName('iamina-boot-post-frame').length===1",timeout=45000)
    retry=page.locator("#recette-retry")
    retry.wait_for(state="visible",timeout=40000)
    panel=page.locator("#iamina-boot-diagnostic")
    page.wait_for_function("() => document.getElementById('iamina-boot-diagnostic')?.textContent.includes('slow-start:')",timeout=4000)
    receipt=panel.inner_text()
    assert all(k in receipt for k in ("dart-entry:","sqlite-ready:","post-frame:","slow-start:","main.dart.js")),receipt
    assert "first-frame:" not in receipt and "overlay-removed:" not in receipt,receipt
    assert page.locator("#recette-refusal").is_visible()
    assert_safe(state(page))
    assert rows(page)["count"]==63
    page.screenshot(path=str(proof/(engine+"-injected-reload-stall.png")))
    phase[0]="retry"
    retry.click(timeout=5000)
    page.wait_for_function("() => performance.getEntriesByName('iamina-boot-overlay-removed').length===1",timeout=55000)
    assert_safe(wait_screen(page,"add"))
    assert rows(page)["count"]==63
    assert page.locator("#recette-refusal").count()==0
    page.wait_for_function("() => document.getElementById('iamina-boot-diagnostic')?.textContent.includes('overlay-removed:')",timeout=5000)
    snap(page,engine+"-retry-recovered")
    return {"injected":receipt,"recovered":panel.inner_text()}

try:
    with sync_playwright() as pw:
        browser=getattr(pw,engine).launch(headless=True)
        run_case(browser,engine+"-controlled-reload-stall",origin+"/?recette=synthetic&lang=fr&bootdiag=1#/ajouter",
                 "fr-MA",stalled_reload,stall_reload=True)
        for lang in ("fr","ar"):
            name=engine+"-diagnostic-"+lang
            run_case(browser,name,origin+"/?recette=synthetic&lang="+lang+"&bootdiag=1#/ajouter",
                     lang+"-MA",trial(lang,name,True))
        name=engine+"-ordinary-fr"
        run_case(browser,name,origin+"/?recette=synthetic&lang=fr#/ajouter","fr-MA",trial("fr",name,False))
        for i,url in enumerate((origin+"/?bootdiag=1",origin+"/?recette=synthetic&recette=synthetic&bootdiag=1",
                                "https://recette-refused.invalid/?recette=synthetic&bootdiag=1")):
            run_case(browser,engine+"-refuse-"+str(i),url,"fr-MA",refused)
        browser.close()
finally:
    (proof/"matrix.json").write_text(json.dumps(results,indent=2,ensure_ascii=False))
assert len(results)==7 and all(r["status"]=="PASS" for r in results),results
print("D22_BOUNDED_RASTER_WAKEUP_PASS",engine,len(results),flush=True)
