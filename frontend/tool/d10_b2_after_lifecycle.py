#!/usr/bin/env python3
"""B1-B.2 AFTER: real product panel, raw CDP visibility/freeze, synthetic admission."""
import argparse
import base64
import hashlib
import http.server
import json
import os
import pathlib
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import websocket

parser = argparse.ArgumentParser()
parser.add_argument("--chromium", required=True)
parser.add_argument("--out", required=True)
args = parser.parse_args()
lock = threading.Lock()
hits = []
ROOT = (pathlib.Path(os.environ["RUNNER_TEMP"]) / "d10-b1-web").resolve()
PROOF = pathlib.Path(args.out).parent
PROOF.mkdir(exist_ok=True)
blocked = []
active_trial = 0

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self' data: blob:; connect-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; style-src 'self' 'unsafe-inline'; worker-src 'self' blob:; object-src 'none'; form-action 'none'; base-uri 'self'")
        super().end_headers()

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path)
        if path.path == "/heartbeat":
            q = urllib.parse.parse_qs(path.query)
            trial, tick = int(q["trial"][0]), int(q["n"][0])
            if trial != active_trial:
                self.send_error(400)
                return
            with lock:
                hits.append((time.monotonic(), tick))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
            return
        if path.path == "/favicon.ico" and not (ROOT / "favicon.ico").is_file():
            # Chrome's automatic icon lookup is not fixture traffic.
            self.send_response(204)
            self.end_headers()
            return
        target = (ROOT / urllib.parse.unquote(path.path).lstrip("/")).resolve()
        if not target.is_relative_to(ROOT) or (target != ROOT and not target.is_file()):
            blocked.append({"path": path.path, "method": "GET"})
            self.send_error(403)
            return
        super().do_GET()

    def do_POST(self):
        blocked.append({"method": "POST", "path": self.path})
        self.send_error(403)

    def log_message(self, *args):
        pass

class CDP:
    def __init__(self, address):
        self.ws = websocket.create_connection(address, timeout=10, suppress_origin=True)
        self.seq = 0
        self.errors = []
        self.external = []
    def send(self, method, params=None):
        self.seq += 1
        self.ws.send(json.dumps({"id": self.seq, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("method") == "Runtime.exceptionThrown":
                self.errors.append(msg.get("params", {}).get("exceptionDetails", {}).get("text"))
            if msg.get("method") == "Network.requestWillBeSent":
                request = msg["params"]["request"]
                target = request["url"]
                if not (target.startswith(url + "/") or target.startswith(("data:", "blob:"))):
                    self.external.append(target)
            if msg.get("method") == "Network.webSocketCreated":
                self.external.append(msg["params"]["url"])
            if msg.get("id") == self.seq:
                if "error" in msg:
                    raise RuntimeError((method, msg["error"]))
                return msg.get("result", {})
    def evaluate(self, expression):
        r = self.send("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"])
        return r["result"].get("value")
    def close(self):
        self.ws.close()

def sample():
    with lock:
        return {"count": len(hits), "lastTick": hits[-1][1] if hits else None,
                "monotonic": time.monotonic()}

server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"
receipt = {"sha": os.environ["EXPECTED_SHA"], "experiment": "Actual MealCapturePanel raw CDP headed Chromium",
           "componentBase": os.environ["EXPECTED_SHA"],
           "previousAfterSha": "0ca144f47fd1a1653f8d71345b3d757bd379b70f",
           "beforeSha": "7ddb058b352a3f1b42eec8c0e7873ac3a7947cab",
           "scope": "synthetic admission, real component, same-origin peer store",
           "synthetic": True, "storage": "FlutterSecureStorage", "trials": [],
           "blocked": blocked, "errors": [], "external": [], "verdict": "FAIL"}
with tempfile.TemporaryDirectory(prefix="d10-b2-life-") as profile:
    flags = ["--disable-dev-shm-usage", "--disable-background-networking",
             "--disable-component-update", "--no-first-run", "--no-default-browser-check",
             "--disable-sync", "--disable-extensions", "--no-proxy-server",
             "--lang=fr", "--window-size=390,844",
             "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
             "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
             f"--user-data-dir={profile}", "about:blank"]
    receipt["flags"] = [x for x in flags if not x.startswith("--user-data-dir")]
    log_path = pathlib.Path(args.out).with_name("chromium-startup.log")
    receipt["runner"] = {"uid": os.getuid(), "displayPresent": bool(os.environ.get("DISPLAY"))}
    log = log_path.open("wb")
    proc = subprocess.Popen([args.chromium, *flags], stdout=log, stderr=subprocess.STDOUT)
    try:
        marker = pathlib.Path(profile, "DevToolsActivePort")
        for _ in range(100):
            if marker.exists():
                break
            if proc.poll() is not None:
                receipt["startupExitCode"] = proc.returncode
                raise RuntimeError("Chromium exited before CDP initialization")
            time.sleep(.1)
        if not marker.exists():
            raise RuntimeError("DevToolsActivePort missing after startup deadline")
        port = int(marker.read_text().splitlines()[0])
        def get(path):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}" + path, timeout=3) as f:
                return json.load(f)
        version = get("/json/version")
        receipt["version"] = version["Browser"]
        receipt["protocol"] = version["Protocol-Version"]
        browser = CDP(version["webSocketDebuggerUrl"])
        def wait_for(page, expression, timeout=20):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if page.evaluate(expression):
                    return
                time.sleep(.1)
            raise AssertionError(("timeout", expression, page.evaluate(
                "typeof d10PanelRead==='function'?JSON.parse(d10PanelRead()):null")))

        def new_page(query, ready):
            tid = browser.send("Target.createTarget", {"url": "about:blank", "background": False})["targetId"]
            for _ in range(50):
                target = next((x for x in get("/json/list") if x["id"] == tid), None)
                if target:
                    page = CDP(target["webSocketDebuggerUrl"])
                    page.send("Runtime.enable")
                    page.send("Network.enable")
                    page.send("Network.setBypassServiceWorker", {"bypass": True})
                    page.send("Emulation.setDeviceMetricsOverride", {
                        "width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": False})
                    page.send("Page.navigate", {"url": url + "/?" + query})
                    page.send("Page.bringToFront")
                    wait_for(page, ready, 90)
                    assert page.evaluate("window.isSecureContext && !!crypto.subtle && !!navigator.locks")
                    return tid, page
                time.sleep(.1)
            raise RuntimeError("Target not found")

        def ui(page):
            return page.evaluate("JSON.parse(d10PanelRead())")

        def snap(page, name, observed):
            data = base64.b64decode(page.send("Page.captureScreenshot", {"format": "png"})["data"])
            (PROOF / name).write_bytes(data)
            receipt.setdefault("screenshots", []).append({
                "file": name, "sha256": hashlib.sha256(data).hexdigest(),
                "observation": observed})

        off = """(()=>{const s=JSON.parse(d10PanelRead());return s.phase==='off'&&s.lifecycle==='resumed'&&s.controllerVisible===true&&!s.enabledHint&&s.keys['meal-habits-action']?.[0]?.enabled===true&&!s.keys['meal-habits-heading']&&!s.keys['meal-habitual-rice']&&!s.errors&&!s.selected.length})()"""
        on = """(()=>{const s=JSON.parse(d10PanelRead());return s.phase==='on'&&s.lifecycle==='resumed'&&s.controllerVisible===true&&s.enabledHint&&!!s.keys['meal-habits-heading']&&!!s.keys['meal-habitual-rice']&&!s.errors&&!s.selected.length})()"""
        hidden_off = """(()=>{const s=JSON.parse(d10PanelRead());return document.visibilityState==='hidden'&&s.lifecycle!=='resumed'&&s.controllerVisible!==true&&!s.enabledHint&&!s.errors&&!s.selected.length})()"""

        peer_id, peer = new_page("peer=1", "typeof d10AfterPeerRevoke==='function'")
        panel_id, panel = new_page("lang=fr&scale=1&theme=light&scenario=history",
                                  "typeof d10PanelRead==='function'||typeof d10PanelStartupError==='string'")
        assert not panel.evaluate("typeof d10PanelStartupError==='string'")
        panel.send("Page.bringToFront")
        wait_for(panel, off)
        assert panel.evaluate("document.visibilityState==='visible'")
        panel.evaluate("""(() => {
          window.events=[]; window.tick=0; window.trial=0;
          for(const ev of ['freeze','resume','visibilitychange'])
            document.addEventListener(ev,()=>events.push({ev,visibility:document.visibilityState,tick,ts:performance.now()}));
          window.heartbeatTimer=setInterval(()=>{if(window.trial){tick++;fetch('/heartbeat?trial='+window.trial+'&n='+tick,{cache:'no-store'}).catch(()=>{});}},100);
          return true;
        })()""")
        for i in range(3):
            active_trial = i + 1
            with lock:
                hits.clear()
            panel.evaluate("window.events=[];window.trial="+str(active_trial)+";true")
            panel.send("Page.bringToFront")
            wait_for(panel,off)
            r = ui(panel)["keys"]["meal-habits-action"][0]
            assert r["w"]>=48 and r["h"]>=48 and r["x"]>=0 and r["x"]+r["w"]<=390 and r["y"]>=0 and r["y"]+r["h"]<=844, r
            x,y=r["x"]+r["w"]/2,r["y"]+r["h"]/2
            panel.send("Input.dispatchMouseEvent", {"type":"mousePressed","x":x,"y":y,"button":"left","clickCount":1})
            panel.send("Input.dispatchMouseEvent", {"type":"mouseReleased","x":x,"y":y,"button":"left","clickCount":1})
            wait_for(panel,on)
            before=ui(panel)
            visible=panel.evaluate("document.visibilityState")
            snap(panel,f"trial-{i+1}-visible-on.png",before)
            peer.send("Page.bringToFront")
            wait_for(panel,hidden_off)
            hidden=panel.evaluate("document.visibilityState")
            hidden_state=ui(panel)
            baseline_start=sample()
            time.sleep(3)
            baseline_end=sample()
            ack=panel.send("Page.setWebLifecycleState",{"state":"frozen"})
            try:
                time.sleep(.5)
                frozen_start=sample()
                revoked=peer.evaluate("d10AfterPeerRevoke()")
                assert revoked is True
                time.sleep(3)
                frozen_end=sample()
            finally:
                panel.send("Page.setWebLifecycleState",{"state":"active"})
            # Read the first application state after thaw while still hidden.
            # A hidden render tree need not have painted; the grant must be OFF.
            first=ui(panel)
            assert not first["enabledHint"] and first["controllerVisible"] is not True and not first["selected"],first
            panel.send("Page.bringToFront")
            # The first observed visible frame, without a new activation click.
            first_frame=panel.evaluate("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(JSON.parse(d10PanelRead())))))")
            wait_for(panel,off)
            after=ui(panel)
            time.sleep(1.5)
            resumed_end=sample()
            events=panel.evaluate("window.events")
            lifecycle=[e for e in events if e["ev"] in ("freeze","resume")]
            paused=(visible=="visible" and hidden=="hidden"
                and baseline_end["count"]-baseline_start["count"]>=2
                and frozen_end["monotonic"]-frozen_start["monotonic"]>=2.9
                and frozen_start["count"]==frozen_end["count"]
                and frozen_start["lastTick"]==frozen_end["lastTick"]
                and resumed_end["count"]-frozen_end["count"]>=2
                and [e["ev"] for e in lifecycle]==["freeze","resume"]
                and lifecycle[0]["tick"]==lifecycle[1]["tick"])
            first_clear=(not first_frame["enabledHint"] and not first_frame["selected"]
                and not any(k.startswith("meal-habitual-") for k in first_frame["keys"])
                and "meal-habits-heading" not in first_frame["keys"])
            ok=(paused and revoked and first_clear and not after["enabledHint"]
                and after["phase"]=="off" and after["lifecycle"]=="resumed")
            trial={"trial":i+1,"visible":visible,"hidden":hidden,
                "before":before,"hiddenObservation":hidden_state,
                "baselineStart":baseline_start,"baselineEnd":baseline_end,
                "frozenStart":frozen_start,"frozenEnd":frozen_end,"resumeEnd":resumed_end,
                "events":events,"freezeAck":ack,"peerRevokeConfirmed":revoked,
                "firstAfterThaw":first,"firstVisibleFrame":first_frame,
                "after":after,"timerSuspensionAttested":paused,"pass":ok}
            receipt["trials"].append(trial)
            print("TRIAL",i+1,"PASS" if ok else "FAIL",flush=True)
            snap(panel,f"trial-{i+1}-resumed-off.png",after)
            panel.evaluate("window.trial=0;true")
            time.sleep(.25)
        panel.evaluate("clearInterval(window.heartbeatTimer);true")
        for p in (peer,panel):
            receipt["external"].extend(p.external)
            receipt["errors"].extend(p.errors)
            p.close()
        browser.close()
        receipt["verdict"]="PASS" if len(receipt["trials"])==3 and all(t["pass"] for t in receipt["trials"]) and not (
            blocked or receipt["external"] or receipt["errors"]) else "FAIL"
    except Exception as e:
        receipt["error"] = repr(e)
        print(repr(e), flush=True)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        receipt["processExitCode"] = proc.returncode
        log.close()
        if receipt["verdict"] != "PASS":
            tail = log_path.read_bytes()[-8192:].decode("utf-8", errors="replace")
            receipt["startupLogTail"] = tail
            print(tail, flush=True)
        server.shutdown()
        pathlib.Path(args.out).write_text(json.dumps(receipt, indent=2) + "\n")
print("VERDICT", receipt["verdict"], flush=True)
raise SystemExit(0 if receipt["verdict"] == "PASS" else 1)
