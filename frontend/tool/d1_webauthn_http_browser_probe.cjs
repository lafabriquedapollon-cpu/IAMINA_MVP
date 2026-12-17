'use strict';
// Local browser interoperability probe. Intercepted HTTPS and virtual platform
// authenticator; not a TLS deployment, real native login or physical PRF proof.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {randomBytes}=require('node:crypto');
const {spawnSync}=require('node:child_process');
const {chromium}=require(process.env.D1_PLAYWRIGHT_MODULE||'playwright');
const ROOT=path.resolve(__dirname,'../..');
const ORIGIN='https://iamina-web.example.invalid';
const TOKEN='iamina.synthetic:abc:signature';
const rand=()=>randomBytes(32).toString('base64url');
const nonce=()=>randomBytes(32).toString('hex');
const pythonCode=[
 'import base64,json,sys',
 'from core.d1_webauthn_verifier import verify_enrollment,verify_assertion,CredentialBinding',
 'd=json.load(sys.stdin)',
 'dec=lambda s:base64.urlsafe_b64decode(s+"="*((-len(s))%4))',
 'enc=lambda b:base64.urlsafe_b64encode(b).decode().rstrip("=")',
 'q=d["options"]; p=d["packet"]',
 'if d["kind"]=="enroll":',
 ' b=verify_enrollment(dec(p["registration"]),dec(p["assertion"]),create_challenge=dec(q["createChallenge"]),proof_challenge=dec(q["proofChallenge"]),origin=d["origin"],user_handle=dec(q["userHandle"]))',
 ' print(json.dumps({"credentialId":enc(b.credential_id),"publicKey":enc(b.public_key),"userHandle":enc(b.user_handle),"count":b.sign_count}))',
 'else:',
 ' r=d["binding"]; b=CredentialBinding(d["origin"],dec(r["credentialId"]),dec(r["publicKey"]),dec(r["userHandle"]),r["count"])',
 ' n=verify_assertion(dec(p["assertion"]),challenge=dec(q["proofChallenge"]),binding=b)',
 ' print(json.dumps({"count":n}))'
].join('\n');
function verify(kind,q,packet,binding){
  const result=spawnSync(process.env.D1_PYTHON||'python',['-B','-c',pythonCode],{
    cwd:path.join(ROOT,'backend'),input:JSON.stringify({kind,origin:ORIGIN,options:q,packet,binding}),
    encoding:'utf8',timeout:15000,windowsHide:true});
  assert.equal(result.status,0,'server verifier refused browser wire format');
  return JSON.parse(result.stdout);
}
(async()=>{
  const module=fs.readFileSync(path.join(ROOT,'frontend/web/d1_webauthn_http.mjs'),'utf8');
  const browser=await chromium.launch({
    ...(process.env.D1_CHROME?{executablePath:process.env.D1_CHROME}:{}),headless:true,
    args:['--disable-background-networking','--disable-sync','--no-first-run','--no-default-browser-check',
      '--host-resolver-rules=MAP * ~NOTFOUND']});
  try{
    const ctx=await browser.newContext({serviceWorkers:'block'});
    let binding=null,q=null,scope=null,calls=0,unexpected=0,invalidGrant=false;
    const respond=(route,json,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(json)});
    await ctx.route('**/*',async route=>{
      const req=route.request(),url=req.url();
      if(url===ORIGIN+'/')return route.fulfill({contentType:'text/html',body:'<!doctype html><title>D1 native HTTP browser probe</title>'});
      if(url===ORIGIN+'/d1_webauthn_http.mjs')return route.fulfill({contentType:'text/javascript',body:module});
      if(!url.startsWith(ORIGIN+'/api/v1/d1/webauthn/')){unexpected++;return route.abort();}
      calls++;
      try{
        assert.equal(req.method(),'POST');assert.equal(req.headers().authorization,'Bearer '+TOKEN);
        assert.equal(req.headers().origin,ORIGIN);assert.equal(req.headers().cookie,undefined);
        const action=url.slice((ORIGIN+'/api/v1/d1/webauthn/').length);
        const [kind,stage]=action.split('/');
        assert(['enroll','assert'].includes(kind));assert(['begin','finish'].includes(stage));
        const packet=req.postDataJSON();
        if(stage==='begin'){
          assert.deepEqual(packet,{password:'synthetic'});
          scope=kind;
          q={ceremonyId:nonce(),createChallenge:kind==='enroll'?rand():null,proofChallenge:rand(),
             userHandle:kind==='enroll'?rand():binding.userHandle,
             credentialId:kind==='enroll'?null:binding.credentialId,admissionAuthorized:invalidGrant};
          return respond(route,q);
        }
        assert.equal(scope,kind);assert.equal(q.ceremonyId,packet.ceremonyId);
        assert.deepEqual(Object.keys(packet).sort(),kind==='enroll'?['assertion','ceremonyId','registration']:['assertion','ceremonyId']);
        for(const name of kind==='enroll'?['assertion','registration']:['assertion']){
          const wire=JSON.parse(Buffer.from(packet[name],'base64url').toString('utf8'));
          assert.deepEqual(Object.keys(wire).sort(),['id','rawId','response','type']);
          assert(!Object.hasOwn(wire,'clientExtensionResults'));
          assert(!Object.hasOwn(wire.response,'prf'));
        }
        const result=verify(kind,q,packet,binding);
        binding=kind==='enroll'?result:{...binding,count:result.count};q=null;
        return respond(route,{proofVerified:true,admissionAuthorized:false});
      }catch(_){return respond(route,{error:'refused'},403);}
    });
    const page=await ctx.newPage(),cdp=await ctx.newCDPSession(page);
    await cdp.send('WebAuthn.enable');
    const {authenticatorId}=await cdp.send('WebAuthn.addVirtualAuthenticator',{options:{
      protocol:'ctap2',transport:'internal',hasResidentKey:true,hasUserVerification:true,
      isUserVerified:true,automaticPresenceSimulation:true,hasPrf:true}});
    await page.goto(ORIGIN+'/');
    const result=await page.evaluate(async ({origin,token})=>{
      const {createNativeWebAuthnProof}=await import('/d1_webauthn_http.mjs');
      const client=createNativeWebAuthnProof({origin,isPending:()=>true});
      window.syntheticProof=client;
      const e=await client.enroll(token,'synthetic');
      const a=await client.assert(token,'synthetic');
      return {proof:e.proofVerified&&a.proofVerified,denied:e.admissionAuthorized===false&&a.admissionAuthorized===false,
        advertised:e.prfAdvertised,idMatch:e.credentialId===a.credentialId,countAdvanced:a.signCount>e.signCount};
    },{origin:ORIGIN,token:TOKEN});
    assert.deepEqual(result,{proof:true,denied:true,advertised:true,idMatch:true,countAdvanced:true});
    assert.equal(calls,4);
    invalidGrant=true;
    assert.equal(await page.evaluate(async token=>{
      try{await window.syntheticProof.assert(token,'synthetic');return false;}catch(_){return true;}
    },TOKEN),true);
    assert.equal(calls,5);
    assert.equal(await page.evaluate(async({token,origin})=>{
      const {createNativeWebAuthnProof}=await import('/d1_webauthn_http.mjs');
      try{await createNativeWebAuthnProof({origin,isPending:()=>false}).assert(token,'synthetic');return false;}catch(_){return true;}
    },{token:TOKEN,origin:ORIGIN}),true);
    assert.equal(calls,5);assert.equal(unexpected,0);
    await cdp.send('WebAuthn.removeVirtualAuthenticator',{authenticatorId});
    invalidGrant=false;
    const nonPrf=await cdp.send('WebAuthn.addVirtualAuthenticator',{options:{
      protocol:'ctap2',transport:'internal',hasResidentKey:true,hasUserVerification:true,
      isUserVerified:true,automaticPresenceSimulation:true,hasPrf:false}});
    assert.equal(await page.evaluate(async token=>{
      try{await window.syntheticProof.enroll(token,'synthetic');return false;}catch(_){return true;}
    },TOKEN),true);
    assert.equal(calls,6,'missing PRF must never send registration finish');
    assert.equal(unexpected,0);
    await cdp.send('WebAuthn.removeVirtualAuthenticator',{authenticatorId:nonPrf.authenticatorId});
    console.log('D1_NATIVE_WEBAUTHN_BROWSER_PASS 4/4 synthetic browser, server verifier, PRF advertised, no authority; 3/3 refusal; zero egress');
  }finally{await browser.close();}
})().catch(e=>{console.error('D1_NATIVE_WEBAUTHN_BROWSER_FAIL',String(e.message).slice(0,300));process.exitCode=1;});
