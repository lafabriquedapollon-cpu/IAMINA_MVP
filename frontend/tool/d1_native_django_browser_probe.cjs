'use strict';
// Test-only browser relay. HTTP intercepted, Django handles each actual route.
// No external networking, no product route, no persistent browser profile.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const readline=require('node:readline');
const {chromium}=require(process.env.D1_PLAYWRIGHT_MODULE||'playwright');
const lines=readline.createInterface({input:process.stdin,crlfDelay:Infinity});
const next=lines[Symbol.asyncIterator]();
async function receive(){const r=await next.next();assert(!r.done);return JSON.parse(r.value);}
async function relay(v){process.stdout.write(JSON.stringify(v)+'\n');return receive();}
(async()=>{
  const fixture=await receive();
  const {origin,password,emailA,emailB}=fixture;
  assert.equal(origin,'https://iamina-web.example.invalid');
  const mod=fs.readFileSync(path.join(__dirname,'../web/d1_webauthn_http.mjs'),'utf8');
  const browser=await chromium.launch({headless:true,args:[
    '--disable-background-networking','--disable-sync','--no-first-run',
    '--no-default-browser-check','--host-resolver-rules=MAP * ~NOTFOUND']});
  try{
    const ctx=await browser.newContext({serviceWorkers:'block'});
    let unexpected=0;
    const paths=new Set(['/api/v1/auth/login','/api/v1/auth/logout',
      ...['enroll/begin','enroll/finish','assert/begin','assert/finish'].map(s=>'/api/v1/d1/webauthn/'+s)]);
    await ctx.route('**/*',async route=>{
      const req=route.request(),u=new URL(req.url());
      if(req.url()===origin+'/')return route.fulfill({contentType:'text/html',body:'<!doctype html><title>Native route qualification</title>'});
      if(req.url()===origin+'/d1_webauthn_http.mjs')return route.fulfill({contentType:'text/javascript',body:mod});
      if(u.origin!==origin||u.search||!paths.has(u.pathname)||req.method()!=='POST'){
        unexpected++;return route.abort();
      }
      const h=req.headers();
      assert.equal(h.origin,origin);assert.equal(h.cookie,undefined);
      assert.equal(h['content-type'],'application/json');
      const r=await relay({path:u.pathname,origin:h.origin,
        authorization:h.authorization??null,body:req.postData()});
      return route.fulfill({status:r.status,contentType:r.contentType,
        headers:{'Cache-Control':r.cacheControl},body:r.body});
    });
    const page=await ctx.newPage(),cdp=await ctx.newCDPSession(page);
    await cdp.send('WebAuthn.enable');
    await cdp.send('WebAuthn.addVirtualAuthenticator',{options:{protocol:'ctap2',
      transport:'internal',hasResidentKey:true,hasUserVerification:true,
      isUserVerified:true,automaticPresenceSimulation:true,hasPrf:true}});
    await page.goto(origin+'/');
    const result=await page.evaluate(async ({origin,password,emailA,emailB})=>{
      const {createNativeWebAuthnProof}=await import('/d1_webauthn_http.mjs');
      const post=async(path,body,token)=>fetch(origin+path,{method:'POST',
        credentials:'omit',cache:'no-store',redirect:'error',
        headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})},
        body:JSON.stringify(body)});
      const login=async email=>{
        const r=await post('/api/v1/auth/login',{email,password});
        if(r.status!==200)throw Error('login refused');
        return (await r.json()).access_token;
      };
      const a=await login(emailA),b=await login(emailB);
      const client=createNativeWebAuthnProof({origin,isPending:()=>true});
      const ea=await client.enroll(a,password);
      const eb=await client.enroll(b,password);
      const aa=await client.assert(a,password);
      // Start B's assertion and send its proof through the real B route
      // after logout A. No direct token or credential substitution.
      const logout=await post('/api/v1/auth/logout',{},a);
      let revoked=false;
      try{await client.assert(a,password);}catch(_){revoked=true;}
      const ab=await client.assert(b,password);
      // Repeat B assertion once to demonstrate the account remains usable.
      // The second B proof advances its DB counter; no vault grant exists.
      const again=await client.assert(b,password);
      return {distinct:ea.credentialId!==eb.credentialId,
        sameA:aa.credentialId===ea.credentialId,
        sameB:ab.credentialId===eb.credentialId&&again.credentialId===eb.credentialId,
        proof:[ea,eb,aa,ab,again].every(x=>x.proofVerified&&!x.admissionAuthorized),
        revoked,logout:logout.status===200};
    },fixture);
    assert.deepEqual(result,{distinct:true,sameA:true,sameB:true,proof:true,revoked:true,logout:true});
    assert.equal(unexpected,0);
    process.stdout.write(JSON.stringify({done:true})+'\n');
  }finally{await browser.close();lines.close();}
})().catch(()=>{lines.close();process.exitCode=1;});
