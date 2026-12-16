"""Qualify the exact synthetic candidate under a simulated HTTPS origin.
All requests are fulfilled locally or blocked. This is not Vercel evidence."""
import contextlib
import io
import json
import mimetypes
import os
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

def run_case(browser, name, url, locale, fn, fail_boot=False, cpu=False):
    external, requests, errors, denied, console, font_errors, missing = [], [], [], [], [], [], []
    ctx = browser.new_context(viewport={"width":390,"height":844}, device_scale_factor=3,
        is_mobile=True, has_touch=True, locale=locale, service_workers="allow",
        user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1")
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
        if cpu and u.path=="/flutter_bootstrap.js":
            assert body.count(b"canvasKitForceCpuOnly: false")==1
            body=body.replace(b"canvasKitForceCpuOnly: false",b"canvasKitForceCpuOnly: true")
        route.fulfill(status=200, headers={**headers,"content-type":mime}, body=body)
    ctx.route("**/*",guard)
    page = ctx.new_page()
    page.add_init_script("""(() => {
      window.__bootLocalErrors=[];
      const add=(kind,e) => {
        const message=String(e?.message ?? e?.reason?.message ?? e?.reason ?? '');
        const stack=String(e?.error?.stack ?? e?.reason?.stack ?? '');
        if(window.__bootLocalErrors.length<12)
          window.__bootLocalErrors.push({kind,message:message.slice(0,300),stack:stack.slice(0,800),
             line:e?.lineno??null,column:e?.colno??null});
      };
      window.addEventListener('error',e=>add('error',e));
      window.addEventListener('unhandledrejection',e=>add('rejection',e));
    })()""")
    page.on("pageerror",lambda exc:errors.append(repr(exc)[:500]))
    def capture_console(msg):
        text = msg.text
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
        assert all(x["status"]=="PASS" for x in record["state"]), "One or more navigation attempts failed"
        assert not external and not errors and not denied and not font_errors and not missing,(external,errors,denied,font_errors,missing)
        record["status"]="PASS"
    except Exception as exc:
        record["error"]=str(exc)[:1500]
        with contextlib.suppress(Exception):
            record["partial"]=diagnostic(page)
        record["phase"]=phase[0]
        with contextlib.suppress(Exception):
            page.screenshot(path=str(proof/(name+"-failure.png")))
    finally:
        record.update(external=external,errors=errors,requests=requests,denied=denied,console=console,font_errors=font_errors,missing=missing)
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
      webgl2:typeof WebGL2RenderingContext!=='undefined',
      localErrors:window.__bootLocalErrors??[],
      canvases:Array.from(document.querySelectorAll('canvas')).map(c=>({width:c.width,height:c.height})).slice(0,8)
    })""")

def pixels(data):
    img=Image.open(io.BytesIO(data)).convert("RGB")
    crop=img.crop((int(img.width*.03),int(img.height*.08),int(img.width*.97),int(img.height*.93))).resize((100,150))
    colors=crop.getcolors(15001) or []
    near_white=sum(n for n,(r,g,b) in colors if min(r,g,b)>245)/15000
    return {"near_white":round(near_white,4),"colors":len(colors)}

def trial(lang,name):
    def f(page,requests,phase):
        result=[]
        for i in range(4):
            kind="initial" if i==0 else "reload-"+str(i)
            phase[0]=kind
            record={"phase":kind,"status":"FAIL"}
            try:
                if i:
                    page.reload(wait_until="domcontentloaded",timeout=35000)
                page.wait_for_function("() => performance.getEntriesByName('iamina-boot-overlay-removed').length===1",timeout=35000)
                s=wait_screen(page,"add")
                assert_safe(s)
                assert s["locale"]==lang and rows(page)["count"]==63,s
                receipt=diagnostic(page)
                assert not receipt["overlay"] and "first-frame" in receipt["marks"],receipt
                data=page.screenshot(path=str(proof/(name+"-"+kind+".png")),timeout=8000)
                record.update(status="PASS",diagnostic=receipt,pixels=pixels(data))
            except Exception as exc:
                record["error"]=str(exc)[:1200]
                with contextlib.suppress(Exception):
                    record["diagnostic"]=diagnostic(page)
                    record["widgets"]=state(page)
                with contextlib.suppress(Exception):
                    data=page.screenshot(path=str(proof/(name+"-"+kind+"-failure.png")),timeout=8000)
                    record["overlay_pixels"]=pixels(data)
                # Inspect the existing compositor surface, ONLY in this local
                # isolated test after timeout. Never remove the production gate.
                overlay=page.locator("#recette-refusal")
                with contextlib.suppress(Exception):
                    if overlay.count()==1:
                        old=overlay.evaluate("(e)=>e.style.opacity")
                        try:
                            overlay.evaluate("(e)=>e.style.opacity='0'")
                            page.wait_for_timeout(500)
                            data=page.screenshot(path=str(proof/(name+"-"+kind+"-under-overlay.png")),timeout=8000)
                            record["under_overlay_pixels"]=pixels(data)
                            record["after_probe"]=diagnostic(page)
                        finally:
                            overlay.evaluate("(e,v)=>e.style.opacity=v",old)
            result.append(record)
            print("D22_RASTER_ATTEMPT",name,json.dumps(record,ensure_ascii=False),flush=True)
        return result
    return f

try:
    with sync_playwright() as pw:
        browser=pw.webkit.launch(headless=True)
        for i in range(1,4):
            lang="ar" if i==2 else "fr"
            for cpu in ((False,True) if i!=2 else (True,False)):
                name="webkit-stall-"+str(i)+"-"+lang+("-cpu" if cpu else "-exact")
                run_case(browser,name,origin+"/?recette=synthetic&lang="+lang+"#/ajouter",
                         lang+"-MA",trial(lang,name),cpu=cpu)
        browser.close()
finally:
    (proof/"matrix.json").write_text(json.dumps(results,indent=2,ensure_ascii=False))
attempts=[a for r in results for a in r.get("state",[])]
print("D22_RASTER_STALL_MATRIX",len(attempts),sum(a["status"]=="PASS" for a in attempts),flush=True)
assert len(results)==6 and len(attempts)==24 and all(r["status"]=="PASS" for r in results), "Inspect individual failed navigation receipts"
