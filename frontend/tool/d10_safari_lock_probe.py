"""Native Safari WebDriver WebAuthn component qualification, loopback only.

No JS WebAuthn override, app admission mock, private-key export, patient data,
credential seeding, external origin or production code mutation.
"""
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d10-native-safari-proof"
PROOF.mkdir(exist_ok=True)
LOCK = (ROOT / "web/iamina_app_lock.js").read_bytes()
receipt = {
    "sha": os.environ["EXPECTED_SHA"],
    "lockSha256": hashlib.sha256(LOCK).hexdigest(),
    "verdict": "FAIL",
    "scope": "native macOS Safari; W3C virtual authenticator; lock JS only",
    "fullAppAdmission": "NOT_RUN",
    "physicalAuthenticator": "NOT_RUN",
    "stages": [],
}

HTML = b"""<!doctype html><html lang="en"><meta charset="utf-8">
<title>IAMINA isolated WebAuthn component test</title>
<button id="cap">Check capability</button>
<button id="enroll">Enroll</button>
<button id="wrong-origin">Wrong origin</button>
<button id="unlock">Unlock</button>
<output id="result" aria-live="polite">ready</output>
<script src="/iamina_app_lock.js"></script><script src="/probe.js"></script></html>"""
JS = b"""'use strict';
const result = document.getElementById('result');
const slot = 'd10-synthetic-public-credential';
function bind(id, action) {
  document.getElementById(id).addEventListener('click', async () => {
    result.textContent = 'pending';
    try {
      const out = await action();
      result.textContent = JSON.stringify(out);
    } catch (_) {
      result.textContent = JSON.stringify({ok:false,code:'fixture_error'});
    }
  });
}
function summary(r) { return {ok:r.ok===true,code:r.code||null}; }
bind('cap', async () => {
  const r = JSON.parse(await window.iaminaAppLock.capability());
  return {...summary(r),capability:r.capability||null,secureContext:window.isSecureContext};
});
bind('enroll', async () => {
  const r = JSON.parse(await window.iaminaAppLock.enroll());
  if (!r.ok) return summary(r);
  const c = r.credential;
  const valid = c.version===1 && typeof c.credentialId==='string' &&
    c.credentialId.length>0 && typeof c.publicKeySpki==='string' &&
    c.publicKeySpki.length>0 && c.rpId===location.hostname &&
    c.origin===location.origin && Number.isInteger(c.signCount);
  if (!valid) return {ok:false,code:'bad_enrollment_shape'};
  // Store only the application's public credential inside this disposable
  // browser origin. Never return credential IDs or public/private keys.
  localStorage.setItem(slot, JSON.stringify(c));
  return {ok:true,shape:true};
});
bind('wrong-origin', async () => {
  const c = JSON.parse(localStorage.getItem(slot));
  c.origin='http://127.0.0.1:1';
  return summary(JSON.parse(await window.iaminaAppLock.unlock(JSON.stringify(c))));
});
bind('unlock', async () => {
  const c = JSON.parse(localStorage.getItem(slot));
  const r = JSON.parse(await window.iaminaAppLock.unlock(JSON.stringify(c)));
  return {...summary(r),counterValid:r.ok===true &&
    Number.isInteger(r.signCount) && (c.signCount===0 || r.signCount===0 ||
    r.signCount>c.signCount)};
});
"""

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        routes = {"/": ("text/html", HTML),
                  "/iamina_app_lock.js": ("application/javascript", LOCK),
                  "/probe.js": ("application/javascript", JS)}
        if self.path not in routes:
            self.send_error(404)
            return
        mime, body = routes[self.path]
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; "
                         "connect-src 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
class ProbeFailure(Exception):
    pass

def request(method, path, data=None, timeout=25):
    req = urllib.request.Request(
        driver_url + path, method=method,
        data=None if data is None else json.dumps(data).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with opener.open(req, timeout=timeout) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        # WebDriver messages and stack traces are intentionally not exported.
        try:
            kind = json.load(exc).get("value", {}).get("error", "unknown")
        except Exception:
            kind = "invalid_response"
        kind = kind if isinstance(kind, str) and re.fullmatch(r"[a-z_ ]{1,80}", kind) else "redacted"
        raise ProbeFailure("webdriver_http_%s:%s" % (exc.code, kind)) from None
    return payload["value"]

def stage(name):
    receipt["currentStage"] = name
    print("D10-SAFARI", name, flush=True)

def passed(name, **facts):
    receipt["stages"].append({"name": name, **facts})

def cmd(method, path, data=None, timeout=25):
    return request(method, "/session/" + urllib.parse.quote(session, safe="") + path,
                   data, timeout)

def read_result():
    return cmd("POST", "/execute/sync", {
        "script": "return document.getElementById('result').textContent;",
        "args": []})

def press(id_):
    el = cmd("POST", "/element", {"using": "css selector", "value": "#" + id_})
    key = "element-6066-11e4-a52e-4f735466cecf"
    cmd("POST", "/element/" + urllib.parse.quote(el[key], safe="") + "/click", {}, 80)
    end = time.monotonic() + 75
    while time.monotonic() < end:
        raw = read_result()
        if raw not in ("ready", "pending"):
            result = json.loads(raw)
            # Output only fixed boolean/status fields from our local fixture.
            return {k: result[k] for k in ("ok","code","capability","secureContext",
                                         "shape","counterValid") if k in result}
        time.sleep(.2)
    raise ProbeFailure("ceremony_timeout")

server = None
driver = None
session = None
auth_path = None
try:
    stage("driver_launch")
    if os.uname().sysname != "Darwin":
        raise ProbeFailure("macos_required")
    receipt["os"] = subprocess.check_output(["sw_vers", "-productVersion"], text=True).strip()
    receipt["driverVersion"] = subprocess.check_output(["/usr/bin/safaridriver", "--version"], text=True).strip()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = "http://localhost:%d/" % server.server_port
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    driver_url = "http://127.0.0.1:%d" % port
    driver = subprocess.Popen(["/usr/bin/safaridriver", "-p", str(port)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if driver.poll() is not None:
            raise ProbeFailure("driver_exited")
        try:
            request("GET", "/status", timeout=2)
            break
        except (OSError, urllib.error.URLError):
            time.sleep(.25)
    else:
        raise ProbeFailure("driver_not_ready")
    passed("driver_launch")

    stage("native_session")
    value = request("POST", "/session", {"capabilities": {"alwaysMatch": {
        "browserName": "safari", "platformName": "macOS",
        "webauthn:virtualAuthenticators": True, "acceptInsecureCerts": False
    }}}, 90)
    session = value["sessionId"]
    caps = value["capabilities"]
    assert caps["browserName"].lower() == "safari"
    receipt["browserVersion"] = caps.get("browserVersion", "unknown")
    advertised = caps.get("webauthn:virtualAuthenticators")
    receipt["negotiatedVirtualAuthenticators"] = advertised if isinstance(advertised, bool) else "NOT_REPORTED"
    passed("native_session")

    stage("native_virtual_authenticator_create")
    aid = cmd("POST", "/webauthn/authenticator", {
        "protocol": "ctap2", "transport": "internal",
        "hasResidentKey": True, "hasUserVerification": True,
        "isUserConsenting": True, "isUserVerified": True})
    assert isinstance(aid, str) and aid
    auth_path = "/webauthn/authenticator/" + urllib.parse.quote(aid, safe="")
    receipt["authenticatorCreated"] = True
    stage("native_virtual_authenticator_enumerate_empty")
    # Count only. Never print or persist response contents (private key fields).
    # A driver lacking enumeration is not proof of a failed native ceremony.
    # Preserve the assertions when supported, and withhold the full PASS otherwise.
    initial_count_verified = False
    try:
        existing = cmd("GET", auth_path + "/credentials")
        assert len(existing) == 0
        del existing
        initial_count_verified = True
        receipt["initialEnumeration"] = "PASS"
    except ProbeFailure as exc:
        if not str(exc).startswith("webdriver_http_501:"):
            raise
        receipt["initialEnumeration"] = "NOT_IMPLEMENTED_501"
    passed("native_virtual_authenticator", initiallyEmptyVerified=initial_count_verified)

    stage("capability")
    cmd("POST", "/url", {"url": origin})
    cap = press("cap")
    receipt["capability"] = cap
    assert cap.get("ok") and cap.get("secureContext") and cap.get("capability") == "supported"
    passed("capability")

    stage("enrollment")
    enroll = press("enroll")
    receipt["enrollment"] = enroll
    assert enroll == {"ok": True, "shape": True}
    stage("native_virtual_authenticator_enumerate_created")
    created_count_verified = False
    try:
        created = cmd("GET", auth_path + "/credentials")
        assert len(created) == 1
        del created
        created_count_verified = True
        receipt["createdEnumeration"] = "PASS"
    except ProbeFailure as exc:
        if not str(exc).startswith("webdriver_http_501:"):
            raise
        receipt["createdEnumeration"] = "NOT_IMPLEMENTED_501"
    passed("enrollment", credentialCountVerified=created_count_verified)

    stage("wrong_origin_denied")
    wrong = press("wrong-origin")
    receipt["wrongOrigin"] = wrong
    assert wrong == {"ok": False, "code": "origin_mismatch"}
    passed("wrong_origin_denied")

    stage("reload_and_unlock")
    cmd("POST", "/refresh", {})
    unlocked = press("unlock")
    receipt["unlock"] = unlocked
    assert unlocked.get("ok") is True and unlocked.get("counterValid") is True
    passed("reload_and_unlock", signatureValidatedByProduct=True)
    assert len(receipt["stages"]) == 7
    receipt["nativeCeremony"] = "PASS"
    if not initial_count_verified or not created_count_verified:
        receipt["verdict"] = "PARTIAL"
        stage("enumeration_incomplete")
        raise ProbeFailure("native_ceremony_pass_but_credential_enumeration_not_implemented")
    receipt["verdict"] = "PASS"
except Exception as exc:
    # No raw HTTP payload, credential, traceback or session identifier.
    receipt["failure"] = str(exc) if isinstance(exc, ProbeFailure) else type(exc).__name__
    raise SystemExit("Native Safari gate failed at " + receipt.get("currentStage", "setup"))
finally:
    if session:
        if auth_path:
            try:
                cmd("DELETE", auth_path, timeout=8)
            except Exception:
                receipt["authenticatorCleanup"] = "NOT_CONFIRMED"
        try:
            cmd("DELETE", "", timeout=8)
        except Exception:
            receipt["sessionCleanup"] = "NOT_CONFIRMED"
    if driver:
        driver.terminate()
        try:
            driver.wait(timeout=5)
        except subprocess.TimeoutExpired:
            driver.kill()
            driver.wait(timeout=5)
    if server:
        server.shutdown()
        server.server_close()
    (PROOF / "receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
