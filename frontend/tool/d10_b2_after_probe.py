"""AFTER: actual MealCapturePanel, synthetic admission, real browser input."""
import hashlib
import http.server
import json
import os
import struct
import threading
import traceback
from functools import partial
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit
from playwright.sync_api import sync_playwright

ROOT = (Path(os.environ["RUNNER_TEMP"]) / "d10-b1-web").resolve()
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d10-b1-proof"
ENGINE = os.environ["D10_ENGINE"]
SHA = os.environ["EXPECTED_SHA"]
BASE = SHA
PREVIOUS = "0ca144f47fd1a1653f8d71345b3d757bd379b70f"
BEFORE = "7ddb058b352a3f1b42eec8c0e7873ac3a7947cab"
TARGET = "073279754a79a13b6e388a67997f56100815d6c2a315d02bc8fefa4fc9d4b548"
PROOF.mkdir(exist_ok=True)
receipt = {"sha": SHA, "componentBase": BASE, "engine": ENGINE,
           "kind": "AFTER product component synthetic admission", "beforeSha": BEFORE,
           "referenceSha256": TARGET, "previousAfterSha": PREVIOUS,
           "cases": [], "adversarial": [], "verdict": "FAIL"}

class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=ROOT))
threading.Thread(target=server.serve_forever, daemon=True).start()
origin = f"http://127.0.0.1:{server.server_port}"

def run_case(browser, lang, width, height, scale, theme, scenario, mode="matrix"):
    label = f"{lang}-{width}x{height}-s{scale}-{theme}-{scenario}"
    item = {"id": label, "viewport": [width, height], "lang": lang, "scale": scale,
            "theme": theme, "scenario": scenario, "blocked": [], "errors": [], "frames": [],
            "verdict": "FAIL"}
    item["mode"] = mode
    receipt["cases" if mode == "matrix" else "adversarial"].append(item)
    ctx = browser.new_context(viewport={"width": width, "height": height},
                              device_scale_factor=1, locale=lang,
                              has_touch=width < 600, service_workers="block")
    def guard(route):
        req = route.request
        u = urlsplit(req.url)
        target = (ROOT / unquote(u.path).lstrip("/")).resolve()
        if ((u.scheme, u.netloc) == ("http", urlsplit(origin).netloc)
                and req.method == "GET" and target.is_relative_to(ROOT)
                and (target == ROOT or target.is_file())) or req.url.startswith(("data:", "blob:")):
            route.continue_()
        else:
            item["blocked"].append({"method": req.method, "host": u.netloc, "path": u.path})
            route.abort()
    ctx.route("**/*", guard)
    pending = set()
    item["requestFailures"] = []
    item["manifestCancellations"] = []
    item["manifestAttestations"] = {}
    page_names = {}
    manifest_path = "/assets/FontManifest.json"
    manifest_sha = hashlib.sha256((ROOT / manifest_path.lstrip("/")).read_bytes()).hexdigest()
    ctx.on("request", lambda req: pending.add(req))
    ctx.on("requestfinished", lambda req: pending.discard(req))
    def request_failed(req):
        pending.discard(req)
        failure = {"path": urlsplit(req.url).path, "reason": req.failure}
        # A canceled browser read of this exact public static asset is not
        # proof that the asset is missing. Preserve the event, and require
        # a successful byte-for-byte read from the same page below.
        if (ENGINE == "chromium" and req.url == origin + manifest_path
                and req.method == "GET" and req.failure == "net::ERR_ABORTED"):
            try:
                name = page_names.get(req.frame.page)
            except Exception:
                name = None
            if name is not None:
                item["manifestCancellations"].append({**failure, "page": name})
                return
        item["requestFailures"].append(failure)
    ctx.on("requestfailed", request_failed)
    ctx.on("response", lambda res: item["requestFailures"].append(
        {"path": urlsplit(res.url).path, "status": res.status}) if res.status >= 400 else None)
    def pending_paths():
        return sorted(urlsplit(req.url).path for req in pending)
    peer = None
    def new_page(name):
        p = ctx.new_page()
        page_names[p] = name
        p.on("pageerror", lambda e: item["errors"].append(str(e)[:1000]))
        p.on("websocket", lambda _: item["blocked"].append({"type": "websocket"}))
        return p
    def attest_manifest(p, name):
        result = p.evaluate("""async path => {
          const response = await fetch(path, {cache:'no-store'});
          const bytes = await response.arrayBuffer();
          const digest = await crypto.subtle.digest('SHA-256', bytes);
          return {status:response.status, sha256:Array.from(new Uint8Array(digest),
            b=>b.toString(16).padStart(2,'0')).join(''), bytes:bytes.byteLength};
        }""", manifest_path)
        assert result["status"] == 200 and result["sha256"] == manifest_sha and result["bytes"] > 0, result
        item["manifestAttestations"][name] = result

    def check_requests():
        assert not item["blocked"] and not item["errors"] and not item["requestFailures"], item
        for event in item["manifestCancellations"]:
            attestation = item["manifestAttestations"].get(event["page"], {})
            assert attestation.get("status") == 200 and attestation.get("sha256") == manifest_sha, event

    page = new_page("panel")
    try:
        if mode in ("peer", "missed"):
            peer = new_page("peer")
            peer.goto(origin + "/?peer=1")
            peer.wait_for_function("typeof d10AfterPeerRevoke === 'function'", timeout=90000)
            attest_manifest(peer, "peer")
            if mode == "missed":
                page.add_init_script("""(() => {
                  const Native = window.BroadcastChannel;
                  window.__d10Dropped = 0;
                  window.BroadcastChannel = class extends Native {
                    set onmessage(callback) {
                      const drop = this.name.startsWith('iamina.d10.stop.v1.');
                      super.onmessage = callback == null ? null : drop
                        ? event => { window.__d10Dropped++; } : callback;
                    }
                    get onmessage() { return super.onmessage; }
                  };
                })()""")
        page.bring_to_front()
        page.goto(origin + "/?" + urlencode(dict(lang=lang, scale=scale, theme=theme, scenario=scenario)))
        page.wait_for_function("typeof d10PanelRead === 'function' || typeof d10PanelStartupError === 'string'", timeout=90000)
        assert not page.evaluate("typeof d10PanelStartupError === 'string'"), page.evaluate("window.d10PanelStartupError")
        assert page.evaluate("window.isSecureContext && !!crypto.subtle && !!navigator.locks")
        attest_manifest(page, "panel")
        seeded = scenario != "empty"
        labels = {
            "fr": {"off":"Désactivées", "on":"Activées", "pending":"Arrêt en cours…", "error":"Arrêt non confirmé", "unavailable":"Désactivées"},
            "en": {"off":"Off", "on":"On", "pending":"Stopping…", "error":"Stop not confirmed", "unavailable":"Off"},
            "ar": {"off":"متوقفة", "on":"مفعّلة", "pending":"جارٍ الإيقاف…", "error":"الإيقاف غير مؤكد", "unavailable":"متوقفة"},
        }[lang]
        retry_label = {"fr":"Réessayer la vérification", "en":"Retry checking", "ar":"إعادة محاولة التحقق"}[lang]
        predicate = """({phase,seeded,status,selection,top,retryLabel}) => {
          const s=JSON.parse(d10PanelRead()); const k=s.keys;
          const locked=phase==='locked', on=phase==='on';
          const card=!!k['meal-habits-card'];
          const habitRows=Object.keys(k).filter(x=>x.startsWith('meal-habitual-')&&!x.startsWith('meal-habitual-add-'));
          const rice=!!k['meal-habitual-rice'];
          const favorite=!!k['meal-favorite-row-egg'];
          const recent=Object.keys(k).some(x=>x.startsWith('meal-history-'));
          const heading=!!k['meal-habits-heading'];
          const action=k['meal-habits-action']?.[0];
          if(s.errors || s.admitted===locked || !k['meal-food-search'] ||
             JSON.stringify(s.selected)!==JSON.stringify(selection) ||
             (top && Math.abs(s.scrollOffset)>0.5)) return false;
          if(locked) return !card&&!heading&&!habitRows.length&&!favorite&&!recent&&!s.enabledHint;
          if(!card || s.phase!==phase || !s.controllerVisible ||
             s.enabledHint!==on || heading!==on ||
             rice!==(on&&seeded&&!selection.includes('rice')) ||
             habitRows.length!==(rice?1:0)) return false;
          if(!selection.length && (favorite!==seeded || recent!==seeded)) return false;
          if(k['meal-habits-status']?.[0]?.text!==status) return false;
          if(!action || action.enabled!==(phase!=='stopping')) return false;
          if(phase==='unavailable' && !s.cardTexts.some(t=>t.text===retryLabel)) return false;
          if(on && !seeded && !k['meal-habits-empty']) return false;
          if(phase==='stopping' && (!s.writeWaiting || !s.withdrawalUnconfirmed)) return false;
          if(phase==='stopUnconfirmed' && (s.writeWaiting || !s.withdrawalUnconfirmed)) return false;
          return true;
        }"""
        def args(name, selection=None, top=False):
            phase = {"pending":"stopping", "error":"stopUnconfirmed"}.get(name, name)
            status = "" if name == "locked" else labels[name]
            return dict(phase=phase, seeded=seeded, status=status,
                        selection=selection or [], top=top, retryLabel=retry_label)
        def state():
            return page.evaluate("JSON.parse(d10PanelRead())")
        def frame():
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
        def wait(name, selection=None, top=False, timeout=20000):
            page.wait_for_function(predicate, arg=args(name, selection, top), timeout=timeout)
        def check(name, s, selection=None, top=False):
            # The stable sample was checked against the predicate on both
            # sides of capture. Do not race the next periodic revalidation.
            assert s["errors"] == 0
            assert s["direction"] == ("rtl" if lang == "ar" else "ltr") and s["scale"] == scale
            check_requests()
            for key in ("meal-habits-action", "meal-habitual-add-rice"):
                if key in s["keys"]:
                    assert len(s["keys"][key]) == 1
                    r = s["keys"][key][0]
                    assert r["w"] >= 48 and r["h"] >= 48, (name, key, r)
                    assert r["x"] >= -1 and r["x"] + r["w"] <= width+1, (name,key,r)
            if name != "locked":
                card = s["keys"]["meal-habits-card"][0]
                assert s["cardTexts"], "no text geometry observed"
                for r in s["cardTexts"]:
                    assert not r["exceeded"] and r["w"]>0 and r["h"]>0, (name,r)
                    assert r["x"]>=card["x"]-1 and r["x"]+r["w"]<=card["x"]+card["w"]+1, (name,r,card)
                    assert r["y"]>=card["y"]-1 and r["y"]+r["h"]<=card["y"]+card["h"]+1, (name,r,card)
            else:
                assert not s["cardTexts"], s
            # Check every observed existing meal-control target, including
            # locked/manual-only cases. Horizontal rail clipping of the
            # next chip is intentional scroll, not text truncation.
            keys = s["keys"]
            for key, rows in keys.items():
                touch = key in ("meal-food-search", "meal-photo-button",
                                "meal-food-search-clear", "meal-category-all") or (
                    key.startswith("meal-favorite-") and
                    any("enabled" in r for r in rows)) or (
                    key.startswith("meal-category-") and key != "meal-category-rail"
                    and not key.startswith("meal-category-label-"))
                if touch:
                    for r in rows:
                        assert r["w"]>=48 and r["h"]>=48, (name,key,r)
                if key.startswith("meal-category-label-"):
                    for r in rows:
                        assert r["exceeded"] is False, (name,key,r)
                        rail = keys["meal-category-rail"][0]
                        assert r["y"]>=rail["y"]-1 and r["y"]+r["h"]<=rail["y"]+rail["h"]+1,(key,r,rail)
            search = keys["meal-food-search-label"][0]
            assert search["exceeded"] is False and search["semanticsLabel"], (name,search)
            if scale==2:
                assert search["text"]=={"fr":"Rechercher","en":"Search","ar":"بحث"}[lang],search
            if "meal-habitual-add-rice" in keys:
                row=keys["meal-habitual-rice"][0]
                button=keys["meal-habitual-add-rice"][0]
                end_gap=(button["x"]-row["x"]) if lang=="ar" else (
                    row["x"]+row["w"]-button["x"]-button["w"])
                assert abs(end_gap-13)<=1, (name,end_gap,row,button)
        def top():
            if abs(state()["scrollOffset"]) > 0.5:
                page.mouse.move(width-12, height/2)
                page.mouse.wheel(0, -max(1500, state()["scrollOffset"]+300))
                page.wait_for_function("Math.abs(JSON.parse(d10PanelRead()).scrollOffset)<0.5", timeout=5000)
                frame()
        def reveal(key):
            for _ in range(25):
                page.wait_for_function("k=>!!JSON.parse(d10PanelRead()).keys[k]", arg=key, timeout=5000)
                r = state()["keys"][key][0]
                if r["y"]>=8 and r["y"]+r["h"]<=height-8:
                    frame()
                    found = state()["keys"].get(key)
                    if found and all(abs(found[0][x]-r[x])<0.5 for x in ("x","y","w","h")):
                        return found[0]
                page.mouse.move(width-12,height/2)
                page.mouse.wheel(0, max(-450,min(450,r["y"]+r["h"]/2-height/2)))
                page.wait_for_timeout(120)
            raise AssertionError(("not reachable",key,state()))
        def click(key, name, selection=None):
            wait(name,selection)
            reveal(key)
            wait(name,selection)
            found = state()["keys"][key][0]
            assert found.get("enabled",True) and found["w"]>=48 and found["h"]>=48, found
            x,y=found["x"]+found["w"]/2, found["y"]+found["h"]/2
            assert 0<x<width and found["y"]>=0 and found["y"]+found["h"]<=height,found
            item.setdefault("actions",[]).append({"key":key,"from":name,"x":x,"y":y,"phase":state()["phase"]})
            if width<600:
                page.touchscreen.tap(x,y)
            else:
                page.mouse.click(x,y)
        def shot(name, selection=None, at_top=True):
            if at_top: top()
            previous = None
            stable = 0
            samples = []
            for attempt in range(12):
                wait(name,selection,at_top)
                frame()
                before = state()
                raw = page.screenshot(animations="disabled", timeout=10000)
                s = state()
                digest = hashlib.sha256(raw).hexdigest()
                same = before == s and page.evaluate(predicate,args(name,selection,at_top))
                signature = (digest, json.dumps(s,sort_keys=True))
                stable = (stable+1 if signature==previous else 1) if same else 0
                previous = signature if same else None
                samples.append({"sha256":digest,"sameState":same,"consecutive":stable,"pendingPaths":pending_paths()})
                if stable>=3: break
                page.wait_for_timeout(180)
            item.setdefault("stability",{})[name] = samples
            assert stable>=3,("unstable render",name,samples)
            check(name,s,selection,at_top)
            file_label = label if mode=="matrix" else label+"-"+mode
            path = PROOF / f"{file_label}-{name}.png"
            assert raw[:8] == b"\x89PNG\r\n\x1a\n"
            assert struct.unpack(">II",raw[16:24]) == (width,height)
            path.write_bytes(raw)
            item["frames"].append({"file":path.name,"sha256":hashlib.sha256(raw).hexdigest(),"state":name,"observation":s})
        def fault(op):
            assert page.evaluate("op=>d10AfterFault(op)",op),op
        def revoke_peer():
            assert peer is not None
            assert peer.evaluate("d10AfterPeerRevoke()")
        action="meal-habits-action"
        wait("off")
        if mode == "matrix":
            shot("off")
            click(action,"off")
            shot("on")
            fault("hold-write")
            click(action,"on")
            shot("pending")
            assert state()["writeHits"]==1 and state()["writeWaiting"]
            fault("release-fail")
            shot("error")
            click(action,"error")
            wait("off")
            assert not state()["withdrawalUnconfirmed"]
            assert state()["selected"]==[]
            # Lock while active, not merely while already OFF.
            click(action,"off")
            wait("on")
            assert page.evaluate("d10PanelAdmission(false)")
            shot("locked")
            assert page.evaluate("d10PanelAdmission(true)")
            wait("off")
            assert not state()["enabledHint"]
        elif mode == "selection":
            click(action,"off")
            wait("on")
            click("meal-habitual-add-rice","on")
            wait("on",["rice"])
            assert state()["selected"]==["rice"]
            click(action,"on",["rice"])
            wait("off",["rice"])
            assert state()["selected"]==["rice"]
            item["selection"]={"explicit":["rice"],"automatic":[],"withdrawalRetainsDeclaredSelection":True}
        elif mode == "read-failure":
            fault("fail-read")
            click(action,"off")
            wait("unavailable")
            assert state()["readHits"]==1 and not state()["enabledHint"]
            click(action,"unavailable")
            wait("off")
            click(action,"off")
            wait("on")
            fault("fail-read")
            page.wait_for_function("JSON.parse(d10PanelRead()).readHits===2",timeout=15000)
            # Revalidation failure can transition directly into preparing/OFF.
            page.wait_for_function("""()=>{const s=JSON.parse(d10PanelRead());return !s.enabledHint&&!s.keys['meal-habitual-rice']&&!s.keys['meal-habits-heading']}""",timeout=15000)
            item["readFailure"]={"activationDenied":True,"revalidationDenied":True,"hits":state()["readHits"]}
        elif mode in ("peer","missed"):
            if mode=="missed":
                # The OFF offer is already prepared. Drop the actual message,
                # not the durable write: the stale UI click must be denied.
                revoke_peer()
                page.wait_for_function("window.__d10Dropped>=1",timeout=10000)
                assert state()["phase"]=="off",state()
                click(action,"off")
                wait("unavailable")
                assert not state()["enabledHint"] and state()["selected"]==[]
                click(action,"unavailable")
                wait("off")
                item["staleOfferDenied"]=True
            click(action,"off")
            wait("on")
            dropped_before=page.evaluate("window.__d10Dropped||0")
            revoke_peer()
            if mode=="missed":
                page.wait_for_function("n=>window.__d10Dropped>n",arg=dropped_before,timeout=10000)
            page.wait_for_function("""()=>{const s=JSON.parse(d10PanelRead());return !s.enabledHint&&!s.keys['meal-habitual-rice']&&!s.keys['meal-habits-heading']}""",timeout=15000)
            item["peerRevocation"]={"dropped":page.evaluate("window.__d10Dropped||0"),
                "panelOff":True,"lifecycle":state()["lifecycle"],"selected":state()["selected"]}
            assert state()["selected"]==[] and state()["lifecycle"]=="resumed"
        elif mode == "late-lock":
            # Delay the first generation write of a fresh activation.
            fault("hold-write")
            click(action,"off")
            page.wait_for_function("JSON.parse(d10PanelRead()).writeWaiting",timeout=10000)
            assert not state()["keys"].get("meal-habits-heading")
            assert page.evaluate("d10PanelAdmission(false)")
            wait("locked")
            fault("release-pass")
            page.wait_for_function("!JSON.parse(d10PanelRead()).writeWaiting",timeout=10000)
            assert page.evaluate("d10PanelAdmission(true)")
            wait("off")
            assert not state()["enabledHint"] and state()["selected"]==[]
            item["lateActivationDenied"]=True
        else:
            raise AssertionError(mode)
        check_requests()
        item["finalObservation"]=state()
        item["verdict"]="PASS"
        print("PASS",label,mode,flush=True)
    except Exception:
        item["failure"] = traceback.format_exc()
        try:
            item["failureObservation"]=page.evaluate("typeof d10PanelRead==='function'?JSON.parse(d10PanelRead()):null")
            path=PROOF/f"{label}-{mode}-failure.png"
            page.screenshot(path=str(path),animations="disabled",timeout=5000)
            item["failureFrame"]={"file":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
        except Exception:
            pass
        print(item["failure"], flush=True)
    finally:
        ctx.close()

try:
    with sync_playwright() as p:
        browser = getattr(p, ENGINE).launch()
        receipt["browserVersion"] = browser.version
        cases = [(lang,w,h,1,"light","history")
                 for lang in ("fr","en","ar") for w,h in ((390,844),(768,1024),(1280,900))]
        cases += [(lang,390,844,1,"dark","history") for lang in ("fr","en","ar")]
        cases += [(lang,390,844,2,"light","history") for lang in ("fr","en","ar")]
        cases += [(lang,390,844,1,"light","empty") for lang in ("fr","en","ar")]
        for case in cases:
            run_case(browser,*case)
        for mode in ("selection","read-failure","peer","missed","late-lock"):
            run_case(browser,"fr",390,844,1,"light","history",mode)
        browser.close()
        assert len(receipt["cases"]) == 18 and all(c["verdict"]=="PASS" for c in receipt["cases"])
        assert sum(len(c["frames"]) for c in receipt["cases"]) == 90
        assert len(receipt["adversarial"])==5 and all(c["verdict"]=="PASS" for c in receipt["adversarial"])
        receipt["verdict"] = "PASS"
finally:
    server.shutdown()
    (PROOF/"receipt.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")
print("VERDICT",receipt["verdict"],flush=True)
