#!/usr/bin/env python3
"""R6-H: actual compiled Flutter storage fixture, sandboxed raw CDP lifecycle."""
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
receipt = {"sha": os.environ["EXPECTED_SHA"], "experiment": "Flutter fixture raw CDP headed Chromium",
           "synthetic": True, "storage": "FlutterSecureStorage", "trials": [],
           "blocked": blocked, "errors": [], "external": [], "verdict": "FAIL"}
with tempfile.TemporaryDirectory(prefix="d10-r6g-") as profile:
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
        def new_page():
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
                    page.send("Page.navigate", {"url": url + "/"})
                    page.send("Page.bringToFront")
                    for _ in range(300):
                        if page.evaluate("typeof window.d10StorageCommand === 'function'"):
                            break
                        time.sleep(.2)
                    else:
                        raise RuntimeError("Flutter fixture not initialized")
                    assert page.evaluate("window.isSecureContext && !!crypto.subtle && !!navigator.locks")
                    return tid, page
                time.sleep(.1)
            raise RuntimeError("Target not found")

        def cmd(page, op, **kwargs):
            request = json.dumps({"op": op, **kwargs})
            result = page.evaluate("window.d10StorageCommand(" + json.dumps(request) + ").then(JSON.parse)")
            assert result["ok"], (op, result)
            return result

        def snap(page, name):
            page.send("Page.bringToFront")
            data = base64.b64decode(page.send("Page.captureScreenshot", {"format": "png"})["data"])
            (PROOF / name).write_bytes(data)
            receipt.setdefault("screenshots", []).append({
                "file": name, "sha256": hashlib.sha256(data).hexdigest()})

        aid, a = new_page()
        cmd(a, "open", owner="A")
        for i in range(3):
            active_trial = i + 1
            with lock:
                hits.clear()
            tid, b = new_page()
            try:
                cmd(b, "open", owner="A")
                assert cmd(a, "enable")["enabled"]
                assert cmd(b, "enable")["enabled"]
                assert cmd(a, "status")["enabled"] and cmd(b, "status")["enabled"]
                # Direct native events and server-observed heartbeat, as in R6-G.
                b.evaluate("""(() => {
                    window.events=[]; window.tick=0;
                    for(const ev of ['freeze','resume','visibilitychange'])
                        document.addEventListener(ev,()=>events.push({ev,visibility:document.visibilityState,tick,ts:performance.now()}));
                    setInterval(()=>{tick++;fetch('/heartbeat?trial=""" + str(active_trial) + """&n='+tick,{cache:'no-store'}).catch(()=>{});},100);
                    return true;
                })()""")
                b.send("Page.bringToFront")
                time.sleep(.5)
                visible = b.evaluate("document.visibilityState")
                a.send("Page.bringToFront")
                time.sleep(1)
                hidden = b.evaluate("document.visibilityState")
                baseline_start = sample()
                time.sleep(3)
                baseline_end = sample()
                ack = b.send("Page.setWebLifecycleState", {"state": "frozen"})
                try:
                    time.sleep(.5)
                    frozen_start = sample()
                    revoke = cmd(a, "revoke")
                    assert not revoke["enabled"], revoke
                    time.sleep(3)
                    frozen_end = sample()
                finally:
                    b.send("Page.setWebLifecycleState", {"state": "active"})
                    b.send("Page.bringToFront")
                # First application operation on B after resume; no prior B evaluation.
                resumed = cmd(b, "status")
                time.sleep(1.5)
                resumed_end = sample()
                events = b.evaluate("window.events")
                lifecycle = [e for e in events if e["ev"] in ("freeze", "resume")]
                paused = (visible == "visible" and hidden == "hidden"
                          and baseline_end["count"] - baseline_start["count"] >= 2
                          and frozen_end["monotonic"] - frozen_start["monotonic"] >= 2.9
                          and frozen_start["count"] == frozen_end["count"]
                          and frozen_start["lastTick"] == frozen_end["lastTick"]
                          and resumed_end["count"] - frozen_end["count"] >= 2
                          and [e["ev"] for e in lifecycle] == ["freeze", "resume"]
                          and lifecycle[0]["tick"] == lifecycle[1]["tick"])
                off = resumed["owner"] == "A" and resumed["enabled"] is False
                trial = {"trial": i+1, "visible": visible, "hidden": hidden,
                         "baselineStart": baseline_start, "baselineEnd": baseline_end,
                         "frozenStart": frozen_start, "frozenEnd": frozen_end,
                         "resumeEnd": resumed_end, "events": events, "freezeAck": ack,
                         "revoke": revoke, "firstAfterResume": resumed,
                         "timerSuspensionAttested": paused, "pass": paused and off}
                receipt["trials"].append(trial)
                print(json.dumps(trial), flush=True)
                snap(b, f"trial-{i+1}-resumed-off.png")
            finally:
                receipt["external"].extend(b.external)
                receipt["errors"].extend(b.errors)
                b.close()
                browser.send("Target.closeTarget", {"targetId": tid})
        receipt["external"].extend(a.external)
        receipt["errors"].extend(a.errors)
        a.close()
        browser.close()
        receipt["verdict"] = "PASS" if len(receipt["trials"]) == 3 and all(
            t["pass"] for t in receipt["trials"]) and not (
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
