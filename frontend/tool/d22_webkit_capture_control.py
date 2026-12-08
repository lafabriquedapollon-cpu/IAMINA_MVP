"""Independent browser compositor control, no Flutter, fonts or application."""
import hashlib
import io
import json
import os
import platform
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

PROOF = Path(os.environ["RUNNER_TEMP"]) / "d22-capture-control"
PROOF.mkdir(parents=True, exist_ok=True)
REPORTS = []
CASES = [(390,844,True),(768,1024,True),(1280,900,False)]
HTML = """<!doctype html><meta charset=utf-8><style>
*{box-sizing:border-box}body{margin:0;background:white}
#dom{position:absolute;left:16px;top:16px;width:100px;height:100px;background:#dc2828}
canvas{position:absolute;left:16px;width:100px;height:100px}
#two{top:132px}#gl{top:248px}
</style><div id=dom></div><canvas id=two width=100 height=100></canvas>
<canvas id=gl width=100 height=100></canvas>"""
def save():
    (PROOF/"matrix.json").write_text(json.dumps(REPORTS,indent=2))
def case(engine, headed, preserve, spec):
    w,h,touch=spec
    name=f'{"headed" if headed else "headless"}-preserve{int(preserve)}-{w}x{h}'
    r=dict(case=name,headed=headed,preserveDrawingBuffer=preserve,viewport=[w,h],blocked=[],
           consoleErrors=[],pageErrors=[],frames=[],verdict="FAIL")
    REPORTS.append(r)
    try:
        with engine.launch(headless=not headed) as browser:
            r["version"]=browser.version
            ctx=browser.new_context(viewport={"width":w,"height":h},device_scale_factor=1,
                                    has_touch=touch,service_workers="block")
            def block(route):
                r["blocked"].append(route.request.url); route.abort()
            ctx.route("**/*",block)
            page=ctx.new_page()
            page.on("pageerror",lambda e:r["pageErrors"].append(str(e)))
            page.on("console",lambda m:r["consoleErrors"].append(m.text) if m.type=="error" else None)
            page.set_content(HTML,wait_until="load")
            r["gpu"]=page.evaluate("""preserve => {
              const canvas=document.getElementById('gl');
              const two=document.getElementById('two').getContext('2d');
              two.fillStyle='#28c850'; two.fillRect(0,0,100,100);
              const gl=canvas.getContext('webgl2',{preserveDrawingBuffer:preserve,alpha:false});
              const state={frames:0,events:[],sample:null,errors:[],two:[...two.getImageData(50,50,1,1).data]};
              window.captureControl=state;
              if(!gl)return {available:false};
              for(const type of ['webglcontextlost','webglcontextrestored','webglcontextcreationerror'])
                canvas.addEventListener(type,e=>state.events.push({type,message:e.statusMessage??null}));
              function draw(){
                gl.clearColor(40/255,80/255,220/255,1);
                gl.clear(gl.COLOR_BUFFER_BIT);
                const data=new Uint8Array(4);
                gl.readPixels(50,50,1,1,gl.RGBA,gl.UNSIGNED_BYTE,data);
                state.sample=[...data]; state.frames++;
                const error=gl.getError(); if(error!==gl.NO_ERROR)state.errors.push(error);
                requestAnimationFrame(draw);
              }
              draw();
              const ext=gl.getExtension('WEBGL_debug_renderer_info');
              return {available:true,version:gl.getParameter(gl.VERSION),
                vendor:ext?gl.getParameter(ext.UNMASKED_VENDOR_WEBGL):null,
                renderer:ext?gl.getParameter(ext.UNMASKED_RENDERER_WEBGL):null,
                attributes:gl.getContextAttributes()};
            }""",preserve)
            assert r["gpu"]["available"],"WebGL2 unavailable"
            page.wait_for_function("window.captureControl.frames>=3")
            expected=[[220,40,40],[40,200,80],[40,80,220]]
            def close_rgb(actual,target): return len(actual)>=3 and all(abs(a-b)<=3 for a,b in zip(actual[:3],target))
            for i in range(3):
                data=page.screenshot(timeout=10000,animations="allow")
                f=name+f"-{i}.png"; (PROOF/f).write_bytes(data)
                with Image.open(io.BytesIO(data)) as im:
                    rgb=im.convert("RGB")
                    assert rgb.size==(w,h)
                    samples=[list(rgb.getpixel((66,y))) for y in (66,182,298)]
                state=page.evaluate("JSON.parse(JSON.stringify(window.captureControl))")
                r["frames"].append(dict(file=f,sha256=hashlib.sha256(data).hexdigest(),size=[w,h],
                    samples=samples,state=state,domMatch=close_rgb(samples[0],expected[0]),
                    canvasMatch=close_rgb(samples[1],expected[1]),glMatch=close_rgb(samples[2],expected[2]),
                    readPixelsMatch=close_rgb(state["sample"] or [],expected[2]),
                    canvasReadMatch=close_rgb(state["two"],expected[1])))
                page.wait_for_timeout(300)
            ctx.close()
            assert len(r["frames"])==3
            assert not any(r[k] for k in ("blocked","consoleErrors","pageErrors"))
            assert all(all(f[k] for k in ("domMatch","canvasMatch","glMatch","readPixelsMatch","canvasReadMatch"))
                      and not f["state"]["events"] and not f["state"]["errors"] for f in r["frames"])
            r["verdict"]="PASS"
    except Exception as e:
        import traceback
        r["exception"]=repr(e); r["traceback"]=traceback.format_exc()
    finally:
        save()
        print("D22_CAPTURE_CONTROL",name,r["verdict"],flush=True)

def main():
    (PROOF/"environment.json").write_text(json.dumps(dict(platform=platform.platform(),
       machine=platform.machine(),runnerOS=os.getenv("RUNNER_OS"),runnerArch=os.getenv("RUNNER_ARCH"),
       display=os.getenv("DISPLAY"))))
    with sync_playwright() as pw:
        for headed in (False,True):
            for preserve in (False,True):
                for spec in CASES: case(pw.webkit,headed,preserve,spec)
    assert len(REPORTS)==12
    passed=sum(r["verdict"]=="PASS" for r in REPORTS)
    print("D22_CAPTURE_CONTROL_TOTAL",passed,"/12",flush=True)
    assert passed==12,(passed,12)
if __name__=="__main__":main()
