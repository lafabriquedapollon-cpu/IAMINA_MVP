"""CONV-03C.2 only: isolated native D2 to real encrypted IDB and D5 read-only.
WebAuthn PRF/signing fixture, never physical authentication or patient data.
Seed just two synthetic vaults, without rerunning the D1 regression battery.
"""
import http.server
import json
import os
from pathlib import Path
import tempfile
import threading
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from d1_prf_counter_browser_probe import Handler, INIT, VAULT_RESTART, admitted_ui_checks
from h4_egress_guard import static_request_allowed, attach_direct_transport_guard
from h4_websocket_guard import attach_websocket_guard

NEW_FIXTURE = """async () => {
    const pair=await crypto.subtle.generateKey({name:'ECDSA',namedCurve:'P-256'},true,['sign','verify']);
    const b64=bytes=>btoa(String.fromCharCode(...new Uint8Array(bytes)))
       .replace(/=+$/g,'').replaceAll('+','-').replaceAll('/','_');
    const credential={version:1,credentialId:b64(Uint8Array.of(13,14,15,16)),
      publicKeySpki:b64(await crypto.subtle.exportKey('spki',pair.publicKey)),
      rpId:location.hostname,origin:location.origin,signCount:0};
    await prfCounter.registerPrfCounter(credential,()=>true);
    return {credential,counter:0,signer:await crypto.subtle.exportKey('jwk',pair.privateKey)};
}"""
SEED = """async fixture => {
    const {createFixtureFreshAuthority}=await import('/d1_prf_lifecycle_candidate.mjs');
    const {createPrfBridge}=await import('/d1_prf_guard_bridge_candidate.mjs');
    const fresh=createFixtureFreshAuthority();
    const vault=createPrfBridge({fixtureAuthority:fresh.consume});
    for(const owner of [900001,900002]){
      const token=await vault.acquire(JSON.stringify(fixture.credential),owner,()=>true);
      try {
        if(!await vault.provisionFixture(token,()=>true,fresh.issue(owner,fixture.credential)))
          throw new Error('Synthetic provisioning refused');
      } finally {
        vault.revoke(token);
      }
    }
    return true;
}"""

def run():
    engine=os.environ["D1_PRF_ENGINE"]
    assert engine in ("chromium","webkit")
    sha=os.environ["EXPECTED_SHA"]
    root=Path(os.environ["D1_PRF_RUNTIME_WEB"]).resolve()
    assert (root/"source-sha.txt").read_text().strip()==sha
    mode=os.environ.get("D2_CONVERGENCE_MODE","journey")
    assert mode in ("journey","revocation")
    count=7 if mode=="revocation" else 6
    cases=[]
    proof=Path(os.environ["RUNNER_TEMP"])/"d2-browser-proof"/"d1-admitted"
    proof.mkdir(parents=True,exist_ok=True)
    with http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        origin=f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as pw:
                for arabic in (False,True):
                    case={"locale":"ar" if arabic else "fr","source":sha,"engine":engine}
                    blocked=[]
                    stage="launch"
                    try:
                        with tempfile.TemporaryDirectory(prefix="d2-convergence-") as profile:
                            ctx=getattr(pw,engine).launch_persistent_context(profile,headless=True,
                                locale="fr-FR",viewport={"width":390,"height":844},service_workers="block")
                            try:
                                def route(r):
                                    if static_request_allowed(r.request,(origin,)): r.continue_()
                                    else: blocked.append(urlsplit(r.request.url).path);r.abort()
                                ctx.route("**/*",route)
                                attach_websocket_guard(ctx,blocked)
                                attach_direct_transport_guard(ctx,blocked)
                                stage="fixture_seed"
                                a=ctx.new_page()
                                assert a.goto(origin+"/prf-synthetic.html").status==200
                                a.evaluate(INIT)
                                fixture=a.evaluate(NEW_FIXTURE)
                                assert a.evaluate(VAULT_RESTART,{**fixture,"onlyInstall":True}) is True
                                assert a.evaluate(SEED,fixture) is True
                                a.close()
                                stage="admitted_ui"
                                checks=admitted_ui_checks(ctx,origin,fixture,arabic,revocation_only=mode=="revocation")
                                assert len(checks)==count and all(checks.values()),checks
                                case["checks"]=checks
                            finally:
                                ctx.close()
                        stage="egress"
                        assert not blocked,"external egress refused"
                        case["result"]="PASS"
                        marker="D1_INTERTAB_UI_PASS" if mode=="revocation" else "D1_ADMITTED_UI_PASS"
                        print(marker+" "+json.dumps({**case,"count":len(checks)}),flush=True)
                    except Exception as exc:
                        case.update(result="FAIL",failedStage=stage,error=type(exc).__name__)
                        if mode=="revocation":
                            case["detail"]=str(exc)[:500]
                    cases.append(case)
                    print("D2_CONVERGENCE_CASE "+json.dumps(case),flush=True)
        finally:
            server.shutdown()
            thread.join()
    passed=sum(c["result"]=="PASS" for c in cases)
    summary={"source":sha,"engine":engine,"passed":passed,"total":len(cases),"cases":cases}
    (proof/(engine+"-convergence.json")).write_text(json.dumps(summary,indent=2))
    marker="D1_INTERTAB_UI_SUMMARY" if mode=="revocation" else "D2_CONVERGENCE_SUMMARY"
    print(marker+" "+json.dumps({k:v for k,v in summary.items() if k!="cases"}),flush=True)
    assert len(cases)==2 and passed==2,"integrated journey failed"

if __name__=="__main__":
    run()
