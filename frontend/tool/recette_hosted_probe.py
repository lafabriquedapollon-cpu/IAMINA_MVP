"""Qualify the exact synthetic candidate under a simulated HTTPS origin.
All requests are fulfilled locally or blocked. This is not Vercel evidence."""
import base64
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

def run_case(browser, name, url, locale, fn, fail_boot=False, visual_witness=False, alternate_js=False):
    external, requests, errors, denied, console, font_errors, missing = [], [], [], [], [], [], []
    ctx = browser.new_context(viewport={"width":390,"height":844},
        locale=locale, service_workers="allow")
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
        content = Path(os.environ["RECETTE_AB_JS"]) if alternate_js and u.path=="/main.dart.js" else p
        route.fulfill(status=200, headers={**headers,"content-type":mime}, body=content.read_bytes())
    ctx.route("**/*",guard)
    page = ctx.new_page()
    frames = []
    cdp = None
    if visual_witness:
        # Observe the app's actual pixels under the overlay in this local test
        # only. The normal overlay gate and deployed source are not modified.
        page.add_init_script("""(() => {
          if (location.origin !== ORIGIN || location.pathname !== '/' ||
              new URLSearchParams(location.search).getAll('recette').join(',') !== 'synthetic') return;
          new MutationObserver(() => {
            const el = document.getElementById('recette-refusal');
            if (el && el.style.opacity !== '0') el.style.opacity = '0';
          }).observe(document, {childList:true,subtree:true});
        })()""".replace("ORIGIN", json.dumps(origin)))
        cdp = ctx.new_cdp_session(page)
        def on_frame(event):
            cdp.send("Page.screencastFrameAck", {"sessionId":event["sessionId"]})
            if len(frames)<300 and event["metadata"].get("timestamp") is not None:
                frames.append((event["metadata"]["timestamp"],event["data"]))
        cdp.on("Page.screencastFrame", on_frame)
        cdp.send("Page.startScreencast", {"format":"png","maxWidth":390,"maxHeight":844,"everyNthFrame":1})
    page.on("pageerror",lambda exc:errors.append(str(exc)[:300]))
    def capture_console(msg):
        text = msg.text
        if msg.type in ("error","warning") and len(console)<30:
            console.append(text[:500])
        if ("fonts.gstatic.com" in text or "Failed to load font" in text or
                "engine-font-fallback/" in text and msg.type == "error"):
            font_errors.append(text[:700])
    page.on("console",capture_console)
    record={"case":name,"status":"FAIL"}
    try:
        response=page.goto(url,wait_until="domcontentloaded",timeout=30000)
        assert response and response.status == 200
        record["state"]=fn(page,requests)
        if visual_witness:
            cdp.send("Page.stopScreencast")
            origin_ms = page.evaluate("performance.timeOrigin")
            # Require a broadly nonblank screen, not just a single colored pixel.
            # The app overlay is transparent only in this isolated diagnostic.
            samples = []
            for timestamp,data in frames:
                ms = timestamp*1000-origin_ms
                if ms < 0: continue
                img=Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
                crop=img.crop((0, int(img.height*.12), img.width, int(img.height*.88))).resize((80,120))
                colors=crop.getcolors(9601) or []
                nonwhite=sum(n for n,rgb in colors if min(rgb)<225)/9600
                diverse=len(colors)
                samples.append({"ms":round(ms,1),"nonwhite":round(nonwhite,4),"colors":diverse})
                if nonwhite>.025 and diverse>=50 and "first_visible_ms" not in record:
                    record["first_visible_ms"]=round(ms,1)
                    img.save(proof/(name+"-first-visible.png"))
            assert samples and "first_visible_ms" in record, samples
            record["visual_samples"]=samples
            record["visual_limit"]="CDP sampled compositor frames; first diverse nonwhite content, not proof of full interactive screen"
        assert not external and not errors and not denied and not font_errors and not missing,(external,errors,denied,font_errors,missing)
        record["status"]="PASS"
    except Exception as exc:
        record["error"]=str(exc)[:1500]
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

def boot_receipt(page, lang, screen="add"):
    assert_safe(wait_screen(page, screen))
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

def visible_route(lang, screen, name):
    def f(page,requests):
        receipt=boot_receipt(page,lang,screen)
        snap(page,name+"-settled")
        return receipt
    return f

try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        for trial in range(1,5):
            lang="fr" if trial in (1,3) else "ar"
            variants=(False,True) if trial in (1,4) else (True,False)
            for alt in variants:
                label="no-card-blur" if alt else "baseline"
                name=engine+"-ab-"+str(trial)+"-"+lang+"-"+label
                run_case(browser,name,origin+"/?recette=synthetic&lang="+lang+"#/ajouter",
                         lang+"-MA",visible_route(lang,"add",name),alternate_js=alt)
        browser.close()
finally:
    (proof/"matrix.json").write_text(json.dumps(results,indent=2,ensure_ascii=False))
assert len(results)==8 and all(r["status"]=="PASS" for r in results),results
print("D22_BOOT_BLUR_AB_PASS",engine,len(results),flush=True)
