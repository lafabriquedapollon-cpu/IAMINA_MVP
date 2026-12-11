'use strict';
// Internal test pipe: no production qualification endpoint, key or grant.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const readline=require('node:readline');
const {chromium}=require(process.env.D1_PLAYWRIGHT_MODULE||'playwright');
const lines=readline.createInterface({input:process.stdin,crlfDelay:Infinity});
const next=lines[Symbol.asyncIterator]();
async function receive(){const r=await next.next();assert(!r.done);return JSON.parse(r.value);}
async function relay(action,body){process.stdout.write(JSON.stringify({action,body})+'\n');return receive();}
const modules=['d1_admission_store.mjs','d1_patient_journal_codec.mjs','d1_patient_journal_store.mjs',
 'd1_prf_counter_candidate.mjs','d1_prf_possession_candidate.mjs','d1_qualification_prf_journal.mjs','d1_archive_candidate.mjs'];
(async()=>{
  const f=await receive();
  assert.equal(f.origin,'https://iamina-web.example.invalid');
  assert.equal(process.env.GITHUB_ACTIONS,'true');
  const browser=await chromium.launch({headless:true,args:['--disable-background-networking',
    '--disable-sync','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND']});
  let stage='boot';
  try{
    const ctx=await browser.newContext({serviceWorkers:'block',locale:'fr-MA'});
    let blocked=0;
    await ctx.route('**/*',async r=>{
      const q=r.request(),u=new URL(q.url());
      if(u.origin!==f.origin||u.search){blocked++;return r.abort();}
      if(q.method()==='GET'){
        if(u.pathname==='/')return r.fulfill({contentType:'text/html',body:'<!doctype html><title>Qualification only</title>'});
        const name=u.pathname.slice(1);
        if(name==='d1_webauthn_http.mjs')return r.fulfill({contentType:'application/javascript',body:fs.readFileSync(path.join(__dirname,'../web',name),'utf8')});
        if(modules.includes(name))return r.fulfill({contentType:'application/javascript',body:fs.readFileSync(path.join(__dirname,name),'utf8')});
      }
      if(q.method()==='POST'&&['/api/v1/d1/webauthn/enroll/begin','/api/v1/d1/webauthn/enroll/finish'].includes(u.pathname)){
        assert.equal(q.headers().authorization,'Bearer '+f.token);
        assert.equal(q.headers().origin,f.origin);
        assert.equal(q.headers().cookie,undefined);
        const answer=await relay(u.pathname.split('/').slice(-2).join('/'),JSON.parse(q.postData()));
        return r.fulfill({contentType:'application/json',headers:{'Cache-Control':'no-store'},body:JSON.stringify(answer)});
      }
      blocked++;return r.abort();
    });
    const page=await ctx.newPage(),cdp=await ctx.newCDPSession(page);
    await page.exposeFunction('qualificationPipe',async(action,body)=>{
      assert(['reserve/begin','reserve/finish','redeem/begin','redeem/finish'].includes(action));
      return relay(action,body);
    });
    await cdp.send('WebAuthn.enable');
    await cdp.send('WebAuthn.addVirtualAuthenticator',{options:{protocol:'ctap2',transport:'internal',
      hasResidentKey:true,hasUserVerification:true,isUserVerified:true,automaticPresenceSimulation:true,hasPrf:true}});
    await page.goto(f.origin+'/');
    stage='enroll_reserve_redeem_journal';
    const result=await page.evaluate(async f=>{
      const {createNativeWebAuthnProof}=await import('/d1_webauthn_http.mjs');
      const {createQualificationPrfJournal}=await import('/d1_qualification_prf_journal.mjs');
      const {readPrfCounter}=await import('/d1_prf_counter_candidate.mjs');
      const require=x=>{if(!x)throw Error('qualification refused');};
      const refuse=async p=>{try{await p;return false;}catch(_){return true;}};
      const b64=b=>btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/g,'');
      const raw=s=>Uint8Array.from(atob(s.replace(/-/g,'+').replace(/_/g,'/')+'='.repeat((4-s.length%4)%4)),c=>c.charCodeAt(0));
      const client=createNativeWebAuthnProof({origin:f.origin,isPending:()=>true});
      const enrollment=await client.enroll(f.token,f.password);
      require(enrollment.proofVerified&&!enrollment.admissionAuthorized&&enrollment.prfAdvertised);
      const c=enrollment.credential;
      async function complete(scope){
        const o=await window.qualificationPipe(scope+'/begin',{});
        require(o.credentialId===c.credentialId);
        const value=await navigator.credentials.get({publicKey:{challenge:raw(o.proofChallenge),
          rpId:location.hostname,allowCredentials:[{type:'public-key',id:raw(c.credentialId)}],
          userVerification:'required',timeout:30000}});
        require(value.id===c.credentialId);
        const r=value.response;
        const assertion=b64(new TextEncoder().encode(JSON.stringify({id:value.id,rawId:value.id,type:value.type,
          response:{clientDataJSON:b64(r.clientDataJSON),authenticatorData:b64(r.authenticatorData),
            signature:b64(r.signature),userHandle:r.userHandle===null?null:b64(r.userHandle)}})));
        return window.qualificationPipe(scope+'/finish',{ceremonyId:o.ceremonyId,assertion});
      }
      const t=await complete('reserve'),r=await complete('redeem');
      require(r.qualificationRedeemed===true&&r.admissionAuthorized===false&&r.signCount>c.signCount);
      const credential={...c,signCount:r.signCount};
      const reservation={...t,signature:raw(t.signature)};
      const redemption={operationId:r.operationId,qualificationRedeemed:r.qualificationRedeemed,
        admissionAuthorized:r.admissionAuthorized,receipt:r.receipt,receiptSignature:raw(r.receiptSignature)};
      const verificationKey=await crypto.subtle.importKey('spki',raw(f.issuerSpki),
        {name:'ECDSA',namedCurve:'P-256'},false,['verify']);
      const journal=createQualificationPrfJournal({verificationKey});
      let live=true;
      const args={owner:f.owner,credential,token:f.token,reservation,redemption,isPending:()=>live};
      require(await refuse(journal.initialize({...args,owner:f.owner+1})));
      require(await refuse(journal.initialize({...args,token:'iamina.wrong:abc:signature'})));
      require(await refuse(journal.initialize({...args,redemption:{...redemption,receiptSignature:new Uint8Array(64)}})));
      require(await refuse(readPrfCounter(credential,()=>true)));
      const initialized=await journal.initialize(args);
      require(initialized.qualificationInitialized&&!initialized.admissionAuthorized);
      require(await refuse(journal.initialize(args)));
      const first=await readPrfCounter(credential,()=>true);
      const open=()=>journal.open({owner:f.owner,credential,operationId:r.operationId,isPending:()=>live,isSession:()=>live});
      const lease=await open();
      require((await lease.read()).length===0);
      const row={uuid:'01234567-1234-4abc-8def-000000000001',originalValue:7.83,unit:'mmol/L',
        provenance:'userEntered',recordedAt:'2026-12-01T12:00:00.000Z'};
      require((await lease.mutate({kind:'insert',id:'01234567-1234-4abc-8def-000000000002',uuid:row.uuid,reading:row})).revision===2);
      await lease.retire();
      const fresh=await open();
      require((await fresh.read())[0].originalValue===7.83);
      const last=await readPrfCounter(credential,()=>true);
      require(last.revision===first.revision+2&&last.signCount>first.signCount);
      live=false;
      require(await refuse(fresh.read()));
      await fresh.retire();
      // Keep only synthetic public fixture material in the test driver,
      // never the PRF output or a lease. Reload destroys the JS used set.
      return {receipt:true,virtualPrf:true,journal:true,replayRefused:true,retired:true,noAdmission:true,
        reloadFixture:{credential,t,r,counter:last,owner:f.owner,issuerSpki:f.issuerSpki}};
    },f);
    const {reloadFixture,...outcome}=result;
    assert.deepEqual(outcome,{receipt:true,virtualPrf:true,journal:true,replayRefused:true,retired:true,noAdmission:true});
    stage='reload_replay';
    await page.reload({waitUntil:'domcontentloaded'});
    const reload=await page.evaluate(async ({saved,token})=>{
      const {createQualificationPrfJournal}=await import('/d1_qualification_prf_journal.mjs');
      const {readPrfCounter}=await import('/d1_prf_counter_candidate.mjs');
      const require=x=>{if(!x)throw Error('qualification refused');};
      const refuse=async p=>{try{await p;return false;}catch(_){return true;}};
      const raw=s=>Uint8Array.from(atob(s.replace(/-/g,'+').replace(/_/g,'/')+'='.repeat((4-s.length%4)%4)),c=>c.charCodeAt(0));
      const {credential,t,r,owner,issuerSpki,counter}=saved;
      const key=await crypto.subtle.importKey('spki',raw(issuerSpki),{name:'ECDSA',namedCurve:'P-256'},false,['verify']);
      const journal=createQualificationPrfJournal({verificationKey:key});
      const reservation={...t,signature:raw(t.signature)};
      const redemption={operationId:r.operationId,qualificationRedeemed:r.qualificationRedeemed,
        admissionAuthorized:r.admissionAuthorized,receipt:r.receipt,receiptSignature:raw(r.receiptSignature)};
      const now=Date.now(),fields=JSON.parse(t.ticket);
      // Refusal must not be attributable merely to expiry or a retired callback.
      require(now>=JSON.parse(r.receipt)[11]&&now<fields[10]);
      const before=await readPrfCounter(credential,()=>true);
      require(before.revision===counter.revision&&before.signCount===counter.signCount);
      const args={owner,credential,token,reservation,redemption,isPending:()=>true};
      require(await refuse(journal.initialize(args)));
      const after=await readPrfCounter(credential,()=>true);
      require(JSON.stringify(after)===JSON.stringify(before));
      require(Date.now()<fields[10]);
      const open=()=>journal.open({owner,credential,operationId:r.operationId,isPending:()=>true,isSession:()=>true});
      const lease=await open();
      const rows=await lease.read();
      require(rows.length===1&&rows[0].uuid==='01234567-1234-4abc-8def-000000000001'&&rows[0].originalValue===7.83&&rows[0].unit==='mmol/L');
      await lease.retire();
      require(await refuse(lease.read()));
      const final=await readPrfCounter(credential,()=>true);
      require(final.revision===before.revision+1&&final.signCount>before.signCount);
      return {freshRealm:true,unexpiredReplayRefused:true,counterUnchanged:true,journalPreserved:true,retired:true};
    },{saved:reloadFixture,token:f.token});
    assert.deepEqual(reload,{freshRealm:true,unexpiredReplayRefused:true,counterUnchanged:true,journalPreserved:true,retired:true});
    console.error('D1_NATIVE_RECEIPT_RELOAD_PASS: unexpired replay refused in fresh realm, journal and counter preserved');
    assert.equal(blocked,0);
    process.stdout.write(JSON.stringify({done:true})+'\n');
  }catch(_){console.error('D1_NATIVE_RECEIPT_JOURNAL_FAILED_STAGE '+stage);throw _;}
  finally{await browser.close();lines.close();}
})().catch(()=>{lines.close();process.exitCode=1;});
