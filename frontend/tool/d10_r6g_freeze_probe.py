#!/usr/bin/env python3
"""Synthetic lifecycle experiment: raw CDP WebSocket, no Flutter or Playwright runtime."""
import argparse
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
HTML = """<!doctype html><meta charset=utf-8><title>R6-G synthetic target</title>
<body>R6-G target B<script>
window.events=[]; window.tick=0;
for(const ev of ['freeze','resume','visibilitychange'])
  document.addEventListener(ev,()=>events.push({ev,visibility:document.visibilityState,tick,ts:performance.now()}));
setInterval(()=>{tick++;fetch('/heartbeat?n='+tick,{cache:'no-store'}).catch(()=>{});},100);
</script>"""

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path = urllib.parse.urlsplit(self.path)
        if path.path == "/heartbeat":
            n = int(urllib.parse.parse_qs(path.query)["n"][0])
            with lock:
                hits.append((time.monotonic(), n))
            body, typ = b"ok", "text/plain"
        elif path.path == "/target":
            body, typ = HTML.encode(), "text/html"
        else:
            body, typ = b"<!doctype html><title>R6-G observer</title><body>Observer A", "text/html"
        self.send_response(200)
        self.send_header("Content-Type", typ)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass

class CDP:
    def __init__(self, address):
        self.ws = websocket.create_connection(address, timeout=10, suppress_origin=True)
        self.seq = 0
    def send(self, method, params=None):
        self.seq += 1
        self.ws.send(json.dumps({"id": self.seq, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.seq:
                if "error" in msg:
                    raise RuntimeError((method, msg["error"]))
                return msg.get("result", {})
    def evaluate(self, expression):
        r = self.send("Runtime.evaluate", {"expression": expression, "returnByValue": True})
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
receipt = {"sha": os.environ["EXPECTED_SHA"], "experiment": "raw CDP headed Chromium",
           "synthetic": True, "trials": [], "verdict": "FAIL"}
with tempfile.TemporaryDirectory(prefix="d10-r6g-") as profile:
    flags = ["--disable-dev-shm-usage", "--disable-background-networking",
             "--disable-component-update", "--no-first-run", "--no-default-browser-check",
             "--disable-sync", "--disable-extensions", "--no-proxy-server",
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
        def new_page(path):
            tid = browser.send("Target.createTarget", {"url": url + path, "background": False})["targetId"]
            for _ in range(50):
                target = next((x for x in get("/json/list") if x["id"] == tid), None)
                if target:
                    return tid, CDP(target["webSocketDebuggerUrl"])
                time.sleep(.1)
            raise RuntimeError("Target not found")
        aid, a = new_page("/observer")
        for _ in range(50):
            if a.evaluate("document.title") == "R6-G observer":
                break
            time.sleep(.1)
        else:
            raise RuntimeError("Observer failed to initialize")
        for i in range(3):
            tid, b = new_page("/target")
            try:
                for _ in range(50):
                    if b.evaluate("typeof window.tick") == "number":
                        break
                    time.sleep(.1)
                else:
                    raise RuntimeError(("Target failed to initialize", b.evaluate("location.href")))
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
                time.sleep(.5)
                frozen_start = sample()
                # Only the HTTP server observes B during freeze. No CDP evaluation.
                time.sleep(3)
                frozen_end = sample()
                b.send("Page.setWebLifecycleState", {"state": "active"})
                b.send("Page.bringToFront")
                time.sleep(1.5)
                resumed_end = sample()
                events = b.evaluate("window.events")
                lifecycle = [e["ev"] for e in events if e["ev"] in ("freeze", "resume")]
                ok = (visible == "visible" and hidden == "hidden"
                      and baseline_end["count"] - baseline_start["count"] >= 2
                      and frozen_end["monotonic"] - frozen_start["monotonic"] >= 2.9
                      and frozen_start["count"] == frozen_end["count"]
                      and frozen_start["lastTick"] == frozen_end["lastTick"]
                      and resumed_end["count"] - frozen_end["count"] >= 2
                      and lifecycle == ["freeze", "resume"])
                trial = {"trial": i+1, "visible": visible, "hidden": hidden,
                         "baselineStart": baseline_start, "baselineEnd": baseline_end,
                         "frozenStart": frozen_start, "frozenEnd": frozen_end,
                         "resumeEnd": resumed_end, "events": events, "freezeAck": ack,
                         "pass": ok}
                receipt["trials"].append(trial)
                print(json.dumps(trial), flush=True)
            finally:
                b.close()
                browser.send("Target.closeTarget", {"targetId": tid})
        receipt["verdict"] = "PASS" if len(receipt["trials"]) == 3 and all(
            t["pass"] for t in receipt["trials"]) else "FAIL"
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
