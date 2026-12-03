"""J3 account-only browser qualification; no live identity or clinical API."""
import hashlib,http.server,json,os,re,threading
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from h4_egress_guard import NoServiceWorkerScripts,static_request_allowed,attach_direct_transport_guard
from h4_websocket_guard import attach_websocket_guard
from d2_guest_browser_probe import enable_semantics,named,navigation
from PIL import Image

PROOF=Path(os.environ["J7_POLISH"])
WEB=PROOF/"account-web-r2"
OUT=Path(__file__).parent/"matrix"
OUT.mkdir(exist_ok=False)
class Handler(NoServiceWorkerScripts,http.server.SimpleHTTPRequestHandler):
    def __init__(self,*args,**kw): super().__init__(*args,directory=str(WEB),**kw)
    def do_GET(self):
        if self.path.startswith("/api/"): self.send_error(403);return
        super().do_GET()
    def log_message(self,*args): pass

COPY={
"fr-FR":("Ajouter une mesure","Se connecter","Retour","E-mail","Mot de passe","Identification non confirmée. Réessayez.","Identité vérifiée. Ouverture du coffre indisponible tant que la sécurité locale n’est pas validée.","Se déconnecter","Créer un compte"),
"ar-MA":("إضافة قياس","تسجيل الدخول","رجوع","البريد الإلكتروني","كلمة المرور","لم يتم تأكيد الهوية. حاول مجددًا.","تم التحقق من الهوية. فتح المخزن غير متاح قبل التحقق من الأمان المحلي.","تسجيل الخروج","إنشاء حساب")
}
def shot(page,name):
    p=OUT/(name+".png")
    page.screenshot(path=str(p),animations="disabled",timeout=15000)
    with Image.open(p) as im:
        assert im.size==(page.viewport_size["width"],page.viewport_size["height"])
        assert len(im.convert("RGB").getcolors(im.width*im.height) or [])>50
    return {"file":p.name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
def field(page,label,value):
    candidates=page.get_by_role("textbox",name=label,exact=True)
    expect(candidates).to_be_visible(timeout=10000)
    candidates.click(timeout=10000)
    editor=page.locator("input:focus, textarea:focus")
    expect(editor).to_have_count(1,timeout=10000)
    expect(editor).to_be_editable(timeout=10000)
    print("FIELD_FOCUS",label,editor.get_attribute("aria-label"),len(editor.input_value()),flush=True)
    assert editor.get_attribute("aria-label")==label
    if editor.input_value() != value:
        editor.press("ControlOrMeta+a")
        editor.press("Backspace")
        expect(editor).to_have_value("",timeout=10000)
        page.keyboard.type(value,delay=80)
        print("FIELD_TYPED",label,len(editor.input_value()),flush=True)
    expect(editor).to_have_value(value,timeout=10000)

def run():
    assert (WEB/"main.dart.js").stat().st_size>1000
    assert (PROOF/"reconstruction-r2-build.exit").read_text().strip()=="0"
    build=hashlib.sha256((WEB/"main.dart.js").read_bytes()).hexdigest()
    assert build == os.environ["J7_EXPECTED_BUILD_SHA256"]
    records=[]
    with http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        origin=f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as pw:
                for engine in (os.environ["V1_ENGINE"],):
                    browser=getattr(pw,engine).launch(headless=True)
                    try:
                        for w,h in ((390,844),(1180,860)):
                            for locale,copy in COPY.items():

                                name=f"{engine}-{locale}-{w}"
                                ctx=browser.new_context(locale=locale,viewport={"width":w,"height":h},device_scale_factor=1,service_workers="block")
                                blocked=[];errors=[];calls=[];frames=[];page=None
                                record={"engine":engine,"version":browser.version,"locale":locale,"viewport":[w,h],"build_sha256":build,"transport":"synthetic intercepted same-origin HTTP; no upstream"}
                                try:
                                    def route(r):
                                        req=r.request
                                        if req.url==origin+"/api/v1/auth/login" and req.method=="POST":
                                            # Interception, never forwarded; only these fixed test credentials accepted.
                                            try: data=req.post_data_json
                                            except Exception: data=None
                                            if data=={"email":"j3-fixture@example.invalid","password":"synthetic-only-secret"}:
                                                calls.append("login")
                                                if calls.count("login")==1:
                                                    r.fulfill(status=401,json={"detail":"Invalid authentication credential"})
                                                else:
                                                    r.fulfill(status=200,json={"access_token":"iamina.fixture_900001:abc123:signature_900001","user":{"id":900001}})
                                            else:
                                                blocked.append("unexpected login payload");r.abort()
                                        elif req.url==origin+"/api/v1/auth/logout" and req.method=="POST":
                                            if req.headers.get("authorization")=="Bearer iamina.fixture_900001:abc123:signature_900001":
                                                calls.append("logout");r.fulfill(status=200,json={})
                                            else: blocked.append("unexpected logout");r.abort()
                                        elif static_request_allowed(req,(origin,)):
                                            if any(req.url.split("?")[0].endswith("/"+f) for f in ("sqlite3.wasm","drift_worker.js")):
                                                blocked.append("legacy storage asset");r.abort()
                                            else:r.continue_()
                                        else:blocked.append("unexpected network request");r.abort()
                                    ctx.route("**/*",route)
                                    attach_websocket_guard(ctx,blocked)
                                    attach_direct_transport_guard(ctx,blocked)
                                    ctx.add_init_script("""(() => {
                                      window.__j3StorageAttempts=[];
                                      const deny=(p,n)=>{if(typeof p?.[n]==='function')p[n]=function(){window.__j3StorageAttempts.push(n);throw new Error('Storage denied')};};
                                      deny(IDBFactory.prototype,'open');deny(IDBFactory.prototype,'deleteDatabase');
                                      deny(globalThis.StorageManager?.prototype,'getDirectory');deny(Storage.prototype,'setItem');
                                    })()""")
                                    page=ctx.new_page()
                                    page.on("pageerror",lambda e:errors.append(type(e).__name__))
                                    page.goto(origin,wait_until="domcontentloaded",timeout=30000)
                                    enable_semantics(page)
                                    add,sign,back,email,password,failed,verified,logout,register=copy
                                    expect(named(page,add)).to_be_visible(timeout=30000)
                                    assert calls==[]
                                    frames.append(shot(page,name+"-guest"))
                                    named(page,add).click(timeout=10000)
                                    expect(page.get_by_role("textbox",name=email,exact=True)).to_be_visible(timeout=10000)
                                    expect(named(page,register)).to_have_count(0)
                                    assert calls==[]
                                    frames.append(shot(page,name+"-gate"))
                                    page.get_by_role("button",name=back,exact=True).click(timeout=10000)
                                    expect(named(page,add)).to_be_visible(timeout=10000)
                                    assert calls==[]
                                    named(page,add).click(timeout=10000)
                                    for attempt in (1,2):
                                        field(page,email,"j3-fixture@example.invalid")
                                        field(page,password,"synthetic-only-secret")
                                        page.get_by_role("button",name=sign,exact=True).click(timeout=10000)
                                        expect(named(page,failed if attempt==1 else verified)).to_be_visible(timeout=15000)
                                        assert calls==["login"]*attempt, f"attempt {attempt}: expected login request, got {calls}"
                                    expect(named(page,add)).to_be_visible(timeout=10000)
                                    frames.append(shot(page,name+"-identity"))
                                    page.get_by_role("button",name=logout,exact=True).click(timeout=10000)
                                    expect(named(page,add)).to_be_visible(timeout=10000)
                                    page.wait_for_timeout(500)
                                    assert calls==["login","login","logout"]
                                    storage=page.evaluate("""async()=>({attempts:window.__j3StorageAttempts,databases:(await indexedDB.databases()).map(d=>d.name),local:localStorage.length,session:sessionStorage.length,caches:await caches.keys()})""")
                                    assert storage=={"attempts":[],"databases":[],"local":0,"session":0,"caches":[]},storage
                                    expect(named(page,verified)).to_have_count(0)
                                    expect(page.get_by_role("button",name=logout,exact=True)).to_have_count(0)
                                    frames.append(shot(page,name+"-signed-out"))
                                    page.reload(wait_until="domcontentloaded",timeout=30000)
                                    enable_semantics(page)
                                    expect(named(page,add)).to_be_visible(timeout=30000)
                                    expect(named(page,verified)).to_have_count(0)
                                    expect(page.get_by_role("button",name=logout,exact=True)).to_have_count(0)
                                    assert calls==["login","login","logout"]
                                    after_reload=page.evaluate("""async()=>({attempts:window.__j3StorageAttempts,databases:(await indexedDB.databases()).map(d=>d.name),local:localStorage.length,session:sessionStorage.length,caches:await caches.keys()})""")
                                    assert after_reload==storage,after_reload
                                    frames.append(shot(page,name+"-reloaded"))
                                    assert not blocked and not errors
                                    record.update(result="PASS",storage=storage)
                                except Exception as exc:
                                    import traceback
                                    record.update(result="FAIL",error=traceback.format_exc()[-1800:])
                                finally:
                                    record.update(calls=calls,blocked=blocked,page_errors=errors,screenshots=frames)
                                    ctx.close()
                                records.append(record)
                                (OUT/"matrix.json").write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding="utf8")
                                print("J6_BROWSER",engine,locale,w,record["result"],flush=True)
                    finally:browser.close()
        finally:server.shutdown()
    assert len(records)==4 and all(r["result"]=="PASS" for r in records)
    print("J6_BROWSER_PASS",len(records),flush=True)
if __name__=="__main__":run()
