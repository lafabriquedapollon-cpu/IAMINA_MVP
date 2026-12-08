"""D22 render isolation, never a product admission oracle.
Same pinned SDK and browser. Fresh browser per case; crossed language/text scale and engine readback.
"""
import base64
import hashlib
import io
import json
import os
import platform
import time
from pathlib import Path
from contextlib import ExitStack

from PIL import Image
from playwright.sync_api import sync_playwright
from contextlib import contextmanager
from functools import partial
import http.server
import threading

class LocalHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

@contextmanager
def serve(root):
    with http.server.ThreadingHTTPServer(("127.0.0.1",0),
        partial(LocalHandler,directory=str(root))) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try: yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()

PROOF = Path(os.environ["RUNNER_TEMP"]) / "d4-ac-browser-proof" / "render-isolation"
PROOF.mkdir(parents=True, exist_ok=True)
CASES = [(lang, 390, 844, large) for lang in ("fr", "ar") for large in (False, True)]
VARIANTS = ("minimal-solid", "minimal-effects")
REPORTS = []

def persist():
    (PROOF / "matrix.json").write_text(json.dumps(REPORTS, ensure_ascii=False, indent=2))

def pixels(data, size, minimal):
    with Image.open(io.BytesIO(data)) as im:
        rgb = im.convert("RGB")
        assert rgb.size == size, (rgb.size, size)
        hist = rgb.getcolors(maxcolors=size[0]*size[1])
        assert hist is not None
        count = size[0]*size[1]
        white = sum(n for n,c in hist if min(c)>=250)
        dark = sum(n for n,c in hist if max(c)<190)
        buckets = len({tuple(v//32 for v in c) for n,c in hist})
        teal = sum(n for n,c in hist if all(abs(a-b)<=3 for a,b in zip(c,(25,117,110))))
        amber = sum(n for n,c in hist if all(abs(a-b)<=3 for a,b in zip(c,(240,180,62))))
        meaningful = (dark/count>=.005 and buckets>=8)
        if minimal:
            meaningful = meaningful and teal>=100 and amber>=100
        return dict(nonwhite=1-white/count, dark=dark/count, buckets=buckets,
                    teal=teal, amber=amber, meaningful=meaningful,
                    extrema=rgb.getextrema())

def case(browser, origin, variant, spec, mode):
    lang,w,h,large = spec
    minimal = variant.startswith("minimal-")
    name = f"{mode}-{variant}-{lang}-{w}x{h}-{2 if large else 1}"
    r = dict(case=name, variant=variant, processMode=mode, viewport=[w,h],
             locale=lang, textScale=2 if large else 1, frames=[],
             blocked=[], pageErrors=[], consoleErrors=[], warnings=[],
             crashes=[], webglEvents=[], downloads=[], verdict="FAIL")
    REPORTS.append(r)
    ctx = None
    try:
        ctx = browser.new_context(viewport={"width":w,"height":h},
            device_scale_factor=1, has_touch=w<1000, locale=lang,
            service_workers="block")
        def guard(route):
            u = route.request.url
            if (u.startswith(origin+"/") and route.request.method=="GET") or u.startswith(("blob:","data:")):
                route.continue_()
            else:
                r["blocked"].append(u.split("?",1)[0]); route.abort()
        ctx.route("**/*", guard)
        page = ctx.new_page()
        page.set_default_timeout(15000)
        page.on("pageerror", lambda e: r["pageErrors"].append(str(e)))
        page.on("console", lambda m: r["consoleErrors"].append(m.text) if m.type=="error" else
                r["warnings"].append(m.text) if m.type=="warning" else None)
        page.on("crash", lambda _: r["crashes"].append("crash"))
        page.on("download", lambda _: r["downloads"].append("download"))
        page.add_init_script("""(() => {
          window.__d22GlEvents=[];
          for (const type of ['webglcontextlost','webglcontextrestored','webglcontextcreationerror']) {
            window.addEventListener(type,e=>window.__d22GlEvents.push({
              type, at:performance.now(), message:e.statusMessage??null
            }),true);
          }
        })();""")
        page.goto(origin, wait_until="load")
        assert page.evaluate("Array.isArray(window.__d22GlEvents)") is True, "WebGL observer not initialized"
        r["ua"] = page.evaluate("navigator.userAgent")
        t0 = time.monotonic()
        def shot(stage):
            # Both capture modes are retained; do not accept one as a substitute.
            # Reverse the sampling order on alternating pairs.
            modes=("allow","disabled") if len(r["frames"])%4==0 else ("disabled","allow")
            pair=[]
            for animation in modes:
                data = page.screenshot(animations=animation, timeout=10000)
                stats = pixels(data, (w,h), minimal)
                filename = name+"-"+stage+"-"+animation+".png"
                (PROOF/filename).write_bytes(data)
                record = dict(stage=stage,animation=animation,file=filename,
                              sha256=hashlib.sha256(data).hexdigest(),
                              elapsedMs=round((time.monotonic()-t0)*1000),size=[w,h],**stats)
                r["frames"].append(record)
                pair.append(record["meaningful"])
            return all(pair)
        if minimal:
            page.wait_for_function("typeof d22Mount==='function'")
            page.evaluate("([ar,large,effects])=>d22Mount(ar,large,effects)",
                          [lang=="ar",large,variant=="minimal-effects"])
            page.wait_for_function("d22Ready()===true")
        else:
            page.wait_for_function("typeof d4Mount==='function'")
            page.evaluate("([ar,large])=>d4Mount(ar,false,large,true)",[lang=="ar",large])
            page.wait_for_function("JSON.parse(d4Ui())['glucose-input']?.text===''")
        shot("initial")
        # Observation, not a replacement for the final product readiness gate.
        # Require two consecutive meaningful screenshots within a finite budget.
        consecutive = 0
        deadline = time.monotonic()+12
        for i in range(16):
            ok = shot(f"readiness-{i:02d}")
            consecutive = consecutive+1 if ok else 0
            if consecutive>=2 or time.monotonic()>=deadline: break
            page.wait_for_timeout(500)
        r["ready"] = consecutive>=2
        if r["ready"] and not minimal:
            # One real input action to exercise low-warning rendering.
            for _ in range(12):
                u=page.evaluate("JSON.parse(d4Ui())")
                field=u["glucose-input"]
                view=u.get("scrollViewport",{"x":0,"y":0,"w":w,"h":h})
                top=max(0,view["y"]); bottom=min(h,view["y"]+view["h"])
                x=field["x"]+field["w"]/2; y=field["y"]+field["h"]/2
                if 0<=x<w and top+3<=y<=bottom-3: break
                page.mouse.move(view["x"]+view["w"]/2,(top+bottom)/2)
                page.mouse.wheel(0,max(-300,min(300,y-(top+bottom)/2)))
                page.wait_for_timeout(200)
            else: raise AssertionError("field not visible")
            if w<1000: page.touchscreen.tap(x,y)
            else: page.mouse.click(x,y)
            page.wait_for_function("JSON.parse(d4Ui()).glucoseFocus===true")
            page.keyboard.press("6")
            page.keyboard.press("9")
            page.wait_for_function("JSON.parse(d4Ui())['glucose-input']?.text==='69'")
            r["input"]="69"
            db=page.evaluate("d4Read().then(JSON.parse)")
            assert db["a"]["calls"]==db["b"]["calls"]==0 and not db["a"]["rows"] and not db["b"]["rows"],db
        page.wait_for_timeout(2000)
        r["settled"]=shot("settled")
        # Record browser verdict first. Internal raster is independent evidence.
        if minimal:
            try:
                encoded=page.evaluate("""() => Promise.race([
                  d22Raster(), new Promise((_,reject)=>setTimeout(()=>reject(new Error('raster timeout')),10000))
                ])""")
                data=base64.b64decode(encoded, validate=True)
                f=name+"-engine-raster.png"
                (PROOF/f).write_bytes(data)
                with Image.open(io.BytesIO(data)) as im:
                    size=im.size
                stats=pixels(data,size,True)
                r["internalRaster"]=dict(file=f,sha256=hashlib.sha256(data).hexdigest(),
                    size=list(size),**stats)
            except Exception as exc:
                r["internalRaster"]={"exception":repr(exc)}
        r["webglEvents"]=page.evaluate("window.__d22GlEvents")
        assert isinstance(r["webglEvents"], list), "WebGL observer lost"
        if not minimal: r["flutterErrors"]=page.evaluate("JSON.parse(d4Ui()).errors")
        badgl=any(e["type"]!="webglcontextrestored" for e in r["webglEvents"])
        raster_ok = not minimal or r.get("internalRaster",{}).get("meaningful") is True
        if r["ready"] and r["settled"] and raster_ok and not badgl and not any(r.get(k) for k in
            ("blocked","pageErrors","consoleErrors","crashes","downloads","flutterErrors")):
            r["verdict"]="PASS"
    except Exception as exc:
        r["exception"]=repr(exc)
        import traceback
        r["traceback"]=traceback.format_exc()
    finally:
        if ctx is not None:
            try: ctx.close()
            except Exception as exc: r["closeError"]=repr(exc); r["verdict"]="FAIL"
        persist()
        print("D22_RENDER_CASE", name, r["verdict"], "ready",r.get("ready"),
              "settled",r.get("settled"),"errors",len(r["pageErrors"]),len(r["consoleErrors"]),
              "exception",r.get("exception"),flush=True)

def main():
    root=Path(os.environ["RUNNER_TEMP"])
    with sync_playwright() as pw, ExitStack() as stack:
        engine=pw.webkit
        origins={"minimal":stack.enter_context(serve(root/"d22-minimal"))}
        # Separate GPU probe; does not create extra contexts in the app cases.
        with engine.launch() as browser:
            page=browser.new_page()
            gpu=page.evaluate("""() => {
              const c=document.createElement('canvas'); const gl=c.getContext('webgl2');
              if(!gl)return {webgl2:false};
              const ext=gl.getExtension('WEBGL_debug_renderer_info');
              return {webgl2:true,version:gl.getParameter(gl.VERSION),
                shading:gl.getParameter(gl.SHADING_LANGUAGE_VERSION),
                vendor:ext?gl.getParameter(ext.UNMASKED_VENDOR_WEBGL):null,
                renderer:ext?gl.getParameter(ext.UNMASKED_RENDERER_WEBGL):null};
            }""")
            (PROOF/"gpu.json").write_text(json.dumps({"browser":browser.version,"gpu":gpu,"platform":platform.platform(),"machine":platform.machine(),"runnerOS":os.getenv("RUNNER_OS"),"runnerArch":os.getenv("RUNNER_ARCH")}))
        for variant in VARIANTS:
            origin=origins["minimal" if variant.startswith("minimal-") else variant]
            for spec in CASES:
                with engine.launch(headless=True) as browser:
                    case(browser,origin,variant,spec,"headless")
    persist()
    assert len(REPORTS)==8, len(REPORTS)
    passed=sum(r["verdict"]=="PASS" for r in REPORTS)
    print("D22_RENDER_DIAGNOSTIC",passed,"/8",flush=True)
    # No admission: diagnostic stays RED if even one rendering case fails.
    assert passed==8, (passed,8)

if __name__=="__main__":
    main()
