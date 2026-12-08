"""Real desktop Safari fixture only. Never an iOS or product admission."""
import base64
import hashlib
import io
import json
import os
import platform
import time
import traceback
import threading
import http.server
from functools import partial
from pathlib import Path

from PIL import Image
from selenium import webdriver
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(os.environ["RUNNER_TEMP"])
PROOF = ROOT / "d4-ac-browser-proof" / "safari-control"
PROOF.mkdir(parents=True, exist_ok=True)
BUILD = ROOT / "d22-minimal"
REPORTS = []
# Restrict the synthetic fixture to local assets. Record CSP failures instead
# of relaxing the policy. No patient data or application services.
CSP = ("default-src 'none'; script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' blob:; "
       "style-src 'self' 'unsafe-inline'; connect-src 'self' blob: data:; "
       "img-src 'self' blob: data:; font-src 'self' data:; worker-src 'self' blob:; "
       "object-src 'none'; base-uri 'self'; form-action 'none'; frame-src 'none'")
BOOT = """<script>
window.d22Events=[];
for(const t of ['error','unhandledrejection','securitypolicyviolation','webglcontextlost','webglcontextrestored','webglcontextcreationerror']){
 window.addEventListener(t,e=>window.d22Events.push({type:t,message:String(e.message??e.reason??e.statusMessage??''),blocked:e.blockedURI??null}),true);
}
</script>"""
class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Security-Policy",CSP)
        super().end_headers()

def persist():
    (PROOF/"matrix.json").write_text(json.dumps(REPORTS,ensure_ascii=False,indent=2))

def inspect(data,filename):
    (PROOF/filename).write_bytes(data)
    with Image.open(io.BytesIO(data)) as im:
        rgb=im.convert("RGB")
        hist=rgb.getcolors(maxcolors=rgb.width*rgb.height)
        assert hist is not None
        count=rgb.width*rgb.height
        teal=sum(n for n,c in hist if all(abs(a-b)<=3 for a,b in zip(c,(25,117,110))))
        amber=sum(n for n,c in hist if all(abs(a-b)<=3 for a,b in zip(c,(240,180,62))))
        dark=sum(n for n,c in hist if max(c)<190)/count
        buckets=len({tuple(v//32 for v in c) for _,c in hist})
        return dict(file=filename,sha256=hashlib.sha256(data).hexdigest(),size=list(rgb.size),
                    extrema=rgb.getextrema(),teal=teal,amber=amber,dark=dark,buckets=buckets,
                    meaningful=teal>=100 and amber>=100 and dark>=.005 and buckets>=8)

def case(origin,lang,large,effects):
    name=f'{lang}-{2 if large else 1}-{"effects" if effects else "solid"}'
    r=dict(case=name,locale=lang,textScale=2 if large else 1,effects=effects,frames=[],verdict="FAIL")
    REPORTS.append(r)
    driver=None
    try:
        driver=webdriver.Safari()
        driver.set_page_load_timeout(30)
        driver.set_script_timeout(15)
        r["capabilities"]=driver.capabilities
        # Safari is desktop. Record actual viewport rather than claim iPhone.
        driver.set_window_rect(width=430,height=950)
        driver.get(origin)
        wait=WebDriverWait(driver,20)
        wait.until(lambda d:d.execute_script("return typeof d22Mount==='function' && Array.isArray(window.d22Events)"))
        r["viewport"]=driver.execute_script("return {width:innerWidth,height:innerHeight,dpr:devicePixelRatio,ua:navigator.userAgent}")
        driver.execute_script("d22Mount(arguments[0],arguments[1],arguments[2])",lang=="ar",large,effects)
        wait.until(lambda d:d.execute_script("return d22Ready()===true"))
        r["frames"].append(inspect(driver.get_screenshot_as_png(),name+"-initial.png"))
        deadline=time.monotonic()+12
        consecutive=0
        for i in range(16):
            f=inspect(driver.get_screenshot_as_png(),name+f"-readiness-{i:02d}.png")
            r["frames"].append(f)
            consecutive=consecutive+1 if f["meaningful"] else 0
            if consecutive>=2 or time.monotonic()>=deadline:break
            time.sleep(.5)
        r["ready"]=consecutive>=2
        time.sleep(2)
        r["frames"].append(inspect(driver.get_screenshot_as_png(),name+"-settled.png"))
        r["settled"]=r["frames"][-1]["meaningful"]
        try:
            response=driver.execute_async_script("""const done=arguments[arguments.length-1];
                Promise.resolve().then(()=>d22Raster()).then(value=>done({value}),e=>done({error:String(e)}));""")
            assert "value" in response,response
            r["internalRaster"]=inspect(base64.b64decode(response["value"],validate=True),name+"-engine-raster.png")
        except Exception as e:r["internalRaster"]={"error":repr(e)}
        r["events"]=driver.execute_script("return window.d22Events")
        assert isinstance(r["events"],list)
        assert r["capabilities"].get("browserName","").lower()=="safari"
        if r["ready"] and r["settled"] and r["internalRaster"].get("meaningful") and not r["events"]:
            r["verdict"]="PASS"
    except Exception as e:
        r["exception"]=repr(e)
        r["traceback"]=traceback.format_exc()
    finally:
        if driver:
            try:driver.quit()
            except Exception as e:r["quitError"]=repr(e); r["verdict"]="FAIL"
        persist()
        print("D22_SAFARI",name,r["verdict"],r.get("viewport"),r.get("exception"),flush=True)

def main():
    index=BUILD/"index.html"
    original=index.read_text()
    assert original.count("<head>")==1
    instrumented=original.replace("<head>","<head>"+BOOT)
    index.write_text(instrumented)
    (PROOF/"environment.json").write_text(json.dumps(dict(platform=platform.platform(),
        machine=platform.machine(),runnerOS=os.getenv("RUNNER_OS"),runnerArch=os.getenv("RUNNER_ARCH"),
        indexBefore=hashlib.sha256(original.encode()).hexdigest(),
        indexAfter=hashlib.sha256(instrumented.encode()).hexdigest(),csp=CSP)))
    with http.server.ThreadingHTTPServer(("127.0.0.1",0),partial(Handler,directory=str(BUILD))) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            origin=f"http://127.0.0.1:{server.server_port}/"
            # Stop after first failure to create a session; no repeated auth attempts.
            for lang in ("fr","ar"):
                for large in (False,True):
                    for effects in (False,True):
                        case(origin,lang,large,effects)
                        if "capabilities" not in REPORTS[-1]:
                            raise RuntimeError("Safari session unavailable; inspect evidence")
        finally:
            server.shutdown()
            thread.join()
    assert len(REPORTS)==8,len(REPORTS)
    passed=sum(r["verdict"]=="PASS" for r in REPORTS)
    print("D22_SAFARI_TOTAL",passed,"/8",flush=True)
    assert passed==8,(passed,8)
if __name__=="__main__":main()
