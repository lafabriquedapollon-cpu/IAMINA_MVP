"""D6-A synthetic UI only: real taps; independent byte checks, zero downloads."""
import base64,csv,hashlib,http.server,io,json,os,re,threading,zipfile,tempfile,traceback
from pathlib import Path
from functools import partial
from datetime import datetime,timedelta
from PIL import Image
from openpyxl import load_workbook
from playwright.sync_api import sync_playwright
ENGINE=os.environ["D6_ENGINE"]
SOURCE=os.environ["EXPECTED_SHA"]
PROOF=Path(os.environ["RUNNER_TEMP"])/"d6-ui-proof"
PROOF.mkdir(parents=True,exist_ok=True)
VIEWPORTS=[(390,844),(430,932),(768,1024),(1280,900)]
END=datetime.fromisoformat("2026-11-29T12:00:00+00:00")
def iso(dt):return dt.isoformat(timespec="milliseconds").replace("+00:00","Z")
def expected(owner,days,dense=False):
    if dense and days==90:
        assert owner=='alpha'
        values=[(90,190),(82,182),(74,174),(66,166),(58,158),(50,150),(42,None),(34,134),(26,126),(18,118),(10,110)]
        return [[iso(END-timedelta(days=d)),v] for d,v in values]+[[iso(END-timedelta(hours=1)),None]]
    values=[(40,180),(10,140),(1,100)] if owner=="alpha" else [(40,210),(10,170),(1,130)]
    return [[iso(END-timedelta(days=d)),v] for d,v in values if d<=days]+[[iso(END-timedelta(hours=1)),None]]
def exercise(browser,origin,locale,w,h,adversarial,dense=False):
    case=f"{ENGINE}-{locale}-{w}x{h}-{'dense' if dense else ('adversarial' if adversarial else 'nominal')}"
    result=dict(caseId=case,engine=ENGINE,source=SOURCE,locale=locale,viewport=[w,h],frames=[],verified=[])
    ctx=browser.new_context(viewport={"width":w,"height":h},device_scale_factor=1,
        has_touch=w<700,locale=locale,service_workers="block")
    blocked,errors,downloads=[],[],[]
    def guard(route):
        u=route.request.url
        if (u.startswith(origin+"/") and route.request.method=="GET") or u.startswith(("blob:","data:")):route.continue_()
        else:blocked.append(u);route.abort()
    ctx.route("**/*",guard)
    page=ctx.new_page()
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("download",lambda d:downloads.append(d.suggested_filename))
    stage="boot"
    def ui():return page.evaluate("JSON.parse(d6UiInspect())")
    def state():return ui()["state"]
    def wait(expr):page.wait_for_function("()=>{const u=JSON.parse(d6UiInspect());return "+expr+"}",timeout=15000)
    def visible(key):
        page.wait_for_function("key=>Boolean(JSON.parse(d6UiInspect()).controls[key])",arg=key,timeout=15000)
        for _ in range(30):
            u=ui();r=u["controls"][key];vp=u["controls"]["d6-scroll"]
            x,y=r["x"]+r["w"]/2,r["y"]+r["h"]/2
            top,bottom=max(0,vp["y"]),min(h,vp["y"]+vp["h"])
            if 1<x<w-1 and top+1<y<bottom-1:return r
            page.mouse.move(w/2,(top+bottom)/2)
            page.mouse.wheel(0,max(-400,min(400,y-(top+bottom)/2)))
            page.wait_for_timeout(160)
        raise AssertionError(f"unreachable {key}")
    def tap(key):
        r=visible(key);x,y=r["x"]+r["w"]/2,r["y"]+r["h"]/2
        if w<700:page.touchscreen.tap(x,y)
        else:page.mouse.click(x,y)
        page.wait_for_timeout(300)
    def shot(name,key=None):
        if key:visible(key)
        p=PROOF/f"{case}-{name}.png"
        assert re.fullmatch(r"[a-z0-9-]+\.png",p.name) and not p.exists()
        page.screenshot(path=str(p),animations="disabled",timeout=15000)
        with Image.open(p) as im:
            assert im.size==(w,h) and len(im.convert("RGB").getcolors(w*h) or [])>50
        result["frames"].append(dict(file=p.name,sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
    def preview(owner,days,fmt):
        tap("d6-preview")
        wait("u.state.preview!==null")
        p=state()["preview"]
        assert p["owner"]==owner and p["format"]==fmt and p["rows"]==expected(owner,days,dense),p
        assert p["start"]==iso(END-timedelta(days=days)) and p["end"]==iso(END)
        count=len(p["rows"]);missing=sum(v is None for _,v in p["rows"])
        label=(f"Lignes : {count} · Mesures absentes : {missing}" if locale=="fr" else
               f"عدد السطور: {count} · عدد القياسات غير المتوفرة: {missing}")
        assert label in ui()["texts"],ui()["texts"]
        assert state()["agreed"] is False and not ui()["controls"]["d6-generate"]["enabled"]
        return p
    def check_result(owner,days,fmt):
        r=state()["result"];assert r and r["format"]==fmt
        raw=base64.b64decode(r["base64"],validate=True)
        assert hashlib.sha256(raw).hexdigest()==r["digest"]
        rows=expected(owner,days,dense)
        if fmt=="csv":
            records=list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
            assert records[0]["value"]==iso(END-timedelta(days=days)) and records[1]["value"]==iso(END)
            assert [[a["label"],None if a["value"]=="not_available" else int(a["value"])] for a in records[2:]]==rows
            assert all(a["fixture_scope"]=="synthetic_only" for a in records)
        elif fmt=="xlsx":
            with zipfile.ZipFile(io.BytesIO(raw)) as z:assert z.testzip() is None
            wb=load_workbook(io.BytesIO(raw));ws=wb["Synthetic"]
            assert [[ws.cell(i,1).value,ws.cell(i,2).value] for i in range(6,6+len(rows))]==rows
            assert ws.sheet_view.rightToLeft==(locale=="ar") and not any(c.data_type=="f" for row in ws for c in row)
            wb.close()
        else:
            html=raw.decode("utf-8");assert html.startswith("<!doctype html>") and f'lang="{locale}"' in html
            assert "N/A" in html and all(at in html and (v is None or f"{v} mg/dL" in html) for at,v in rows)
            assert ("بيانات تجريبية فقط" if locale=="ar" else "DONNÉES SYNTHÉTIQUES") in html
        result["verified"].append(dict(owner=owner,days=days,format=fmt,digest=r["digest"]))
    def generate(owner,days,fmt):
        n=state()["renders"]
        tap("d6-confirm")
        wait("u.state.agreed===true && u.controls['d6-generate'].enabled")
        tap("d6-generate")
        wait("u.state.result!==null")
        assert state()["renders"]==n+1 and state()["preview"] is None and not state()["agreed"]
        assert "d6-generate" not in ui()["controls"]
        check_result(owner,days,fmt)
    try:
        page.goto(origin,wait_until="load")
        page.wait_for_function("typeof d6UiMount==='function'",timeout=60000)
        page.evaluate("args=>d6UiMount(args[0],args[1],false)",[locale=="ar",dense])
        wait("u.state!==null && !!u.controls['d6-preview']")
        assert ui()["direction"]==("rtl" if locale=="ar" else "ltr")
        shot("initial")
        if dense:
            stage="dense-summary"
            tap("d6-days-90");tap("d6-format-xlsx")
            p=preview("alpha",90,"xlsx")
            assert len(p["rows"])==12 and sum(v is None for _,v in p["rows"])==2
            assert state()["dense"] and not state()["details"]
            assert not any(k.startswith("d6-value-") for k in ui()["controls"])
            shot("summary","d6-confirm")
            tap("d6-detail")
            stage="dense-pages"
            keys=["d6-value-"+str(int(datetime.fromisoformat(at.replace("Z","+00:00")).timestamp()*1000)) for at,_ in p["rows"]]
            for i in range(3):
                assert state()["detailPage"]==i
                assert set(k for k in ui()["controls"] if k.startswith("d6-value-"))==set(keys[i*4:(i+1)*4])
                shot("detail-"+str(i+1),keys[i*4])
                if i<2:tap("d6-page-next")
            tap("d6-page-prev");assert state()["detailPage"]==1
            tap("d6-detail");assert not state()["details"]
            stage="dense-confirm"
            if w==1280:
                stage="keyboard-confirm"
                for _ in range(30):
                    if state()["focusConfirm"]:break
                    page.keyboard.press("Tab");page.wait_for_timeout(250)
                assert state()["focusConfirm"],"Tab never reached confirmation"
                stage="keyboard-reverse"
                page.keyboard.press("Shift+Tab")
                wait("!u.state.focusConfirm")
                page.keyboard.press("Tab")
                wait("u.state.focusConfirm")
                stage="keyboard-space"
                page.keyboard.press("Space")
                wait("u.state.agreed===true && u.state.focusConfirm && u.state.generateCanRequestFocus")
                page.wait_for_timeout(300)
                def focus_sample(action):
                    s=state()
                    result.setdefault("keyboardTrace",[]).append(dict(action=action,
                        primary=s["primaryFocus"],confirm=s["focusConfirm"],
                        generate=s["focusGenerate"],cancel=s["focusCancel"],
                        agreed=s["agreed"],canGenerateFocus=s["generateCanRequestFocus"]))
                focus_sample("space")
                stage="keyboard-generate"
                page.keyboard.press("Tab")
                try:wait("u.state.focusGenerate")
                finally:focus_sample("tab")
                stage="keyboard-reverse-generate"
                page.keyboard.press("Shift+Tab")
                wait("u.state.focusConfirm");focus_sample("shift-tab")
                page.keyboard.press("Tab")
                wait("u.state.focusGenerate");focus_sample("tab-again")
                stage="keyboard-activate"
                page.keyboard.press("Enter");wait("u.state.result!==null")
                assert state()["renders"]==1 and state()["preview"] is None and not state()["agreed"]
                check_result("alpha",90,"xlsx")
            else:
                generate("alpha",90,"xlsx")
            shot("result","d6-result")
        elif not adversarial:
            for fmt,days in [("pdf",7),("csv",21),("xlsx",90)]:
                stage=fmt
                tap("d6-days-"+str(days));tap("d6-format-"+fmt)
                preview("alpha",days,fmt)
                shot(fmt+"-preview","d6-confirm")
                generate("alpha",days,fmt)
                shot(fmt+"-result","d6-result")
            assert state()["renders"]==3
        else:
            stage="invalidate-period"
            a=preview("alpha",21,"pdf")
            tap("d6-confirm");wait("u.state.agreed===true")
            tap("d6-days-7")
            assert state()["preview"] is None and not state()["agreed"] and state()["renders"]==0
            stage="invalidate-owner"
            preview("alpha",7,"pdf");tap("d6-confirm")
            tap("d6-lab-controls")
            tap("d6-owner-beta")
            assert state()["preview"] is None and not state()["agreed"] and state()["result"] is None
            tap("d6-format-xlsx");preview("beta",7,"xlsx")
            shot("beta-preview","d6-confirm")
            generate("beta",7,"xlsx")
            tap("d6-owner-alpha")
            assert state()["result"] is None and state()["preview"] is None
            stage="lock"
            preview("alpha",7,"xlsx");tap("d6-confirm");tap("d6-lock")
            assert state()["locked"] and state()["preview"] is None and not state()["agreed"]
            assert "d6-preview" not in ui()["controls"] and "d6-generate" not in ui()["controls"]
            shot("locked")
            tap("d6-lock");preview("alpha",7,"xlsx");tap("d6-confirm");tap("d6-cancel")
            assert state()["preview"] is None and not state()["agreed"]
            stage="fresh-confirmation"
            tap("d6-format-csv");tap("d6-days-21");p=preview("alpha",21,"csv")
            assert p["digest"]==a["digest"]
            generate("alpha",21,"csv")
            shot("fresh-result","d6-result")
            assert state()["renders"]==2
        assert not blocked and not errors and not downloads and not ui()["errors"],(blocked,errors,downloads,ui()["errors"])
        result["result"]="PASS"
    except Exception as e:
        result.update(result="FAIL",stage=stage,error=repr(e),trace=traceback.format_exc(),blocked=blocked,pageErrors=errors)
        try:shot("failure")
        except Exception:pass
    finally:ctx.close()
    return result
def access_probe(pw,origin,locale,zoom=False):
    # Separate evidence: native Chromium tab zoom, not CSS/pinch/text scaling.
    # WebKit runs the browser accessibility-tree check at normal zoom only.
    case=f"{ENGINE}-{locale}-{'browser-zoom' if zoom else 'aria'}"
    folder=PROOF/"access";folder.mkdir(exist_ok=True)
    result=dict(caseId=case,source=SOURCE,engine=ENGINE,locale=locale,frames=[])
    blocked,errors,downloads=[],[],[]
    ctx=None;browser=None
    with tempfile.TemporaryDirectory(prefix="d6-access-") as tmp:
        try:
            if zoom:
                ext=Path(tmp)/"extension";ext.mkdir()
                (ext/"manifest.json").write_text(json.dumps({
                    "manifest_version":3,"name":"D6 local CI zoom oracle","version":"1.0",
                    "permissions":["tabs"],"background":{"service_worker":"worker.js"}
                }))
                (ext/"worker.js").write_text("// Local ephemeral CI oracle; no host access or network.\n")
                ctx=pw.chromium.launch_persistent_context(str(Path(tmp)/"profile"),
                    channel="chromium",headless=True,no_viewport=True,
                    args=["--window-size=1280,900","--disable-background-networking",
                          f"--disable-extensions-except={ext}",f"--load-extension={ext}"])
                worker=next((w for w in ctx.service_workers if w.url.startswith("chrome-extension://")),None)
                if worker is None:worker=ctx.wait_for_event("serviceworker",timeout=15000)
                assert worker.url.startswith("chrome-extension://")
            else:
                browser=pw.chromium.launch() if ENGINE=="chromium" else pw.webkit.launch()
                ctx=browser.new_context(viewport={"width":390,"height":844},locale=locale,service_workers="block")
            def guard(route):
                u=route.request.url
                if (u.startswith(origin+"/") and route.request.method=="GET") or u.startswith(("blob:","data:")):route.continue_()
                else:blocked.append(u);route.abort()
            ctx.route("**/*",guard)
            page=ctx.new_page()
            if zoom:
                # The existing product bootstrap registers a local PWA worker.
                # This isolated probe disallows it before navigation; the MV3
                # extension worker remains available for the native zoom API.
                page.add_init_script("""(() => {
                  if (location.origin === '"""+origin+"""' && 'serviceWorker' in navigator) {
                    Object.defineProperty(navigator.serviceWorker, 'register', {
                      value: () => Promise.reject(new Error('D6 isolated fixture: worker disabled'))
                    });
                  }
                })();""")
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.on("download",lambda d:downloads.append(d.suggested_filename))
            page.goto(origin,wait_until="load")
            page.wait_for_function("typeof d6UiMount==='function'",timeout=60000)
            page.evaluate("ar=>d6UiMount(ar,false,true)",locale=="ar")
            page.wait_for_function("()=>JSON.parse(d6UiInspect()).controls['d6-preview']")
            def metrics():return page.evaluate("()=>({width:innerWidth,height:innerHeight,dpr:devicePixelRatio})")
            def state():return page.evaluate("JSON.parse(d6UiInspect()).state")
            cdp=ctx.new_cdp_session(page) if zoom else None
            def record_frame(path,method,**extra):
                with Image.open(path) as im:
                    im.verify()
                with Image.open(path) as im:
                    size=list(im.size)
                result["frames"].append(dict(file=path.name,method=method,size=size,
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest(),**extra))
                return size
            def geometry():
                dom=page.evaluate("""()=>({
                    width:innerWidth,height:innerHeight,dpr:devicePixelRatio,
                    documentWidth:document.documentElement.scrollWidth,
                    visualWidth:visualViewport.width,visualHeight:visualViewport.height,
                    visualScale:visualViewport.scale,
                    views:[...document.querySelectorAll('flutter-view')].map(e=>{
                        const r=e.getBoundingClientRect();
                        return {x:r.x,y:r.y,w:r.width,h:r.height};
                    })
                })""")
                u=page.evaluate("JSON.parse(d6UiInspect())")
                controls=u["controls"]
                assert dom["documentWidth"]<=dom["width"]+2,dom
                assert dom["views"],dom
                for view in dom["views"]:
                    assert view["x"]>=-2 and view["x"]+view["w"]<=dom["width"]+2,view
                    assert abs(view["w"]-dom["width"])<=2,view
                for key,b in controls.items():
                    assert b["x"]>=-2 and b["x"]+b["w"]<=dom["width"]+2,(key,b,dom)
                return dict(dom=dom,controls=controls,cdp=cdp.send("Page.getLayoutMetrics"))
            def capture(name,target=None):
                if zoom:
                    if target:visible(target)
                    page.wait_for_timeout(250)
                    g=geometry()
                    result.setdefault("geometry",{})[name]=g
                    if target:
                        b=g["controls"][target];vp=g["controls"]["d6-scroll"];d=g["dom"]
                        assert b["y"]>=max(0,vp["y"])-2 and b["y"]+b["h"]<=min(d["height"],vp["y"]+vp["h"])+2,(target,b,vp,d)
                    native=folder/f"{case}-{name}-native.png"
                    native.write_bytes(base64.b64decode(cdp.send("Page.captureScreenshot",{
                        "format":"png","fromSurface":True,"captureBeyondViewport":False
                    })["data"],validate=True))
                    size=record_frame(native,"cdp-surface")
                    d=g["dom"]
                    expected_size=[round(d["width"]*d["dpr"]),round(d["height"]*d["dpr"])]
                    assert all(abs(a-b)<=2 for a,b in zip(size,expected_size)),(size,expected_size,g)
                path=folder/f"{case}-{name}.png"
                page.screenshot(path=str(path),animations="disabled",timeout=15000)
                record_frame(path,"playwright")
                if zoom:
                    # Preserve both raw captures; dimensions and pixels are evidence,
                    # not a resized or stitched substitute for the native surface.
                    from PIL import ImageChops
                    with Image.open(native) as ni, Image.open(path) as pi:
                        n=ni.convert("RGB");p=pi.convert("RGB")
                        result.setdefault("captureComparison",{})[name]=dict(
                            native=list(n.size),playwright=list(p.size),
                            exactTopLeft=(p.width<=n.width and p.height<=n.height and
                                ImageChops.difference(n.crop((0,0,p.width,p.height)),p).getbbox() is None))
                    assert metrics()=={k:g["dom"][k] for k in ("width","height","dpr")}
            result["before"]=metrics()
            if zoom:
                capture("100")
                observed=worker.evaluate("""async origin=>{
                  const tabs=await chrome.tabs.query({});
                  const matches=tabs.filter(t=>t.url===origin+'/');
                  if(matches.length!==1)throw Error('fixture tab not unique');
                  const id=matches[0].id;
                  const before=await chrome.tabs.getZoom(id);
                  await chrome.tabs.setZoom(id,2);
                  return {before,after:await chrome.tabs.getZoom(id)};
                }""",origin)
                assert observed=={"before":1,"after":2},observed
                page.wait_for_function("b=>Math.abs(innerWidth*2-b.width)<=8 && Math.abs(devicePixelRatio/b.dpr-2)<0.05",arg=result["before"],timeout=15000)
                result["tabZoom"]=observed
                result["after"]=metrics()
                result["siteWorkers"]=[w.url for w in ctx.service_workers if not w.url.startswith("chrome-extension://")]
                assert not result["siteWorkers"],result["siteWorkers"]
                assert page.evaluate("async()=> (await navigator.serviceWorker.getRegistrations()).length")==0
            result["after"]=metrics()
            if zoom:capture("200-initial")
            names=({"preview":"Prévisualiser","generate":"Générer le prototype","confirm":"Je confirme toutes les lignes",
                    "result":"Prototype généré en mémoire"} if locale=="fr" else
                   {"preview":"معاينة","generate":"إنشاء النموذج","confirm":"أؤكد جميع سطور",
                    "result":"تم إنشاء النموذج في الذاكرة"})
            def button(label):return page.get_by_role("button",name=label,exact=True)
            def visible(key):
                # Use actual CSS-pixel pointer coordinates from the rendered Flutter surface.
                for _ in range(40):
                    u=page.evaluate("JSON.parse(d6UiInspect())")
                    r=u["controls"].get(key)
                    if r:
                        vp=u["controls"]["d6-scroll"];m=metrics()
                        x,y=r["x"]+r["w"]/2,r["y"]+r["h"]/2
                        top,bottom=max(0,vp["y"]),min(m["height"],vp["y"]+vp["h"])
                        if 1<x<m["width"]-1 and top+1<y<bottom-1:
                            if not zoom or (r["y"]>=top-2 and r["y"]+r["h"]<=bottom+2):
                                return x,y
                        page.mouse.move(m["width"]/2,(top+bottom)/2)
                        page.mouse.wheel(0,max(-300,min(300,y-(top+bottom)/2)))
                    page.wait_for_timeout(150)
                raise AssertionError("unreachable "+key)
            def tap(key):
                x,y=visible(key)
                page.mouse.click(x,y);page.wait_for_timeout(300)
            button(names["preview"]).wait_for(state="attached",timeout=15000)
            tap("d6-format-xlsx");tap("d6-preview")
            page.wait_for_function("()=>JSON.parse(d6UiInspect()).state.preview!==null")
            # Browser role/name evidence, separate from the Flutter debug snapshot.
            confirm=page.get_by_role("checkbox",name=re.compile(re.escape(names["confirm"])))
            generate=button(names["generate"])
            confirm.wait_for(state="attached",timeout=15000)
            generate.wait_for(state="attached",timeout=15000)
            assert not confirm.is_checked() and generate.is_disabled()
            result["ariaBefore"]=page.locator("body").aria_snapshot(timeout=15000)
            capture("preview","d6-summary")
            if zoom:capture("confirmation","d6-confirm")
            tap("d6-confirm")
            page.wait_for_function("()=>JSON.parse(d6UiInspect()).state.agreed===true")
            assert confirm.is_checked() and generate.is_enabled()
            result["ariaConfirmed"]=page.locator("body").aria_snapshot(timeout=15000)
            tap("d6-generate")
            page.wait_for_function("()=>JSON.parse(d6UiInspect()).state.result!==null")
            assert state()["renders"]==1 and state()["preview"] is None and not state()["agreed"]
            raw=base64.b64decode(state()["result"]["base64"],validate=True)
            assert hashlib.sha256(raw).hexdigest()==state()["result"]["digest"]
            wb=load_workbook(io.BytesIO(raw));ws=wb["Synthetic"]
            assert [[ws.cell(i,1).value,ws.cell(i,2).value] for i in range(6,6+len(expected("alpha",21)))]==expected("alpha",21)
            wb.close()
            visible("d6-result")
            capture("result","d6-result")
            result["ariaResult"]=page.locator("body").aria_snapshot(timeout=15000)
            page.get_by_role("heading",name=names["result"],exact=True).wait_for(state="attached",timeout=15000)
            assert not page.get_by_role("checkbox",name=re.compile(re.escape(names["confirm"]))).count()
            assert not button(names["generate"]).count()
            assert not blocked and not errors and not downloads and not page.evaluate("JSON.parse(d6UiInspect()).errors")
            result["result"]="PASS"
        except Exception as e:
            result.update(result="FAIL",error=repr(e),trace=traceback.format_exc(),blocked=blocked,pageErrors=errors)
        finally:
            if ctx:ctx.close()
            if browser:browser.close()
    return result

def main():
    results=[];access=[]
    handler=partial(http.server.SimpleHTTPRequestHandler,directory=os.environ["D6_WEB"])
    with http.server.ThreadingHTTPServer(("127.0.0.1",0),handler) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            origin=f"http://127.0.0.1:{server.server_port}"
            with sync_playwright() as pw:
                browser=pw.chromium.launch() if ENGINE=="chromium" else pw.webkit.launch()
                try:
                    for w,h in VIEWPORTS:
                        for locale in ("fr","ar"):
                            for adversarial,dense in ((False,False),(True,False),(False,True)):
                                r=exercise(browser,origin,locale,w,h,adversarial,dense)
                                results.append(r);print(r["caseId"],r["result"],r.get("error",""),flush=True)
                finally:browser.close()
                for locale in ("fr","ar"):
                    access.append(access_probe(pw,origin,locale))
                    if ENGINE=="chromium":access.append(access_probe(pw,origin,locale,zoom=True))
        finally:server.shutdown();thread.join()
    (PROOF/"report.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
    (PROOF/"access"/"report.json").write_text(json.dumps(access,ensure_ascii=False,indent=2),encoding="utf-8")
    for a in access:print("D6_ACCESS",a["caseId"],a["result"],a.get("error",""),flush=True)
    assert len(access)==(4 if ENGINE=="chromium" else 2) and all(a["result"]=="PASS" for a in access),access
    print(f"D6_ACCESS_PASS source={SOURCE} engine={ENGINE} cases={len(access)}/{len(access)}")
    if ENGINE=="chromium":
        zooms=[a for a in access if a["caseId"].endswith("browser-zoom")]
        assert len(zooms)==2 and all(len(a["geometry"])==5 and len(a["captureComparison"])==5
            and len(a["frames"])==10 for a in zooms)
        print(f"D6_NATIVE_ZOOM_EVIDENCE_PASS source={SOURCE} cases=2/2 native=10/10 paired=10/10")
    assert len(results)==24 and all(r["result"]=="PASS" for r in results)
    seen=set()
    for r in results:
        n=6 if r["caseId"].endswith("dense") else (4 if r["caseId"].endswith("adversarial") else 7)
        assert len(r["frames"])==n
        for f in r["frames"]:
            assert f["file"] not in seen
            seen.add(f["file"])
            assert hashlib.sha256((PROOF/f["file"]).read_bytes()).hexdigest()==f["sha256"]
    assert len(seen)==136 and seen=={p.name for p in PROOF.glob("*.png")}
    assert sum(len(r["verified"]) for r in results)==48
    print(f"D6_UI_FIXTURE_PASS source={SOURCE} engine={ENGINE} cases=24/24 frames=136/136 outputs=48/48")
if __name__=="__main__":main()
