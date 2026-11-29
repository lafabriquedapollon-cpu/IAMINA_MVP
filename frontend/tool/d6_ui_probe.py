"""D6-A synthetic UI only: real taps; independent byte checks, zero downloads."""
import base64,csv,hashlib,http.server,io,json,os,re,threading,zipfile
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
        page.evaluate("args=>d6UiMount(args[0],args[1])",[locale=="ar",dense])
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
                for _ in range(20):
                    if state()["focusConfirm"]:break
                    page.keyboard.press("Tab");page.wait_for_timeout(100)
                assert state()["focusConfirm"]
                page.keyboard.press("Shift+Tab");page.wait_for_timeout(150)
                assert not state()["focusConfirm"]
                page.keyboard.press("Tab");page.wait_for_timeout(150)
                assert state()["focusConfirm"]
                page.keyboard.press("Space");wait("u.state.agreed===true")
                page.keyboard.press("Tab");page.wait_for_timeout(150)
                assert state()["focusGenerate"]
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
        result.update(result="FAIL",stage=stage,error=repr(e),blocked=blocked,pageErrors=errors)
        try:shot("failure")
        except Exception:pass
    finally:ctx.close()
    return result
def main():
    results=[]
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
        finally:server.shutdown();thread.join()
    (PROOF/"report.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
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
