'use strict';
// Virtual WebAuthn PRF and genuine IDB. Ephemeral test signer matches the
// separately PostgreSQL-qualified receipt wire format, not a live issuer.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require(process.env.D1_PLAYWRIGHT_MODULE||'playwright');
const origin='https://iamina-web.example.invalid';
const modules=['d1_admission_store.mjs','d1_patient_journal_codec.mjs','d1_patient_journal_store.mjs',
 'd1_prf_counter_candidate.mjs','d1_prf_possession_candidate.mjs','d1_qualification_prf_journal.mjs','d1_archive_candidate.mjs'];
(async()=>{
 const browser=await chromium.launch({headless:true,
  ...(process.env.D1_CHROME?{executablePath:process.env.D1_CHROME}:{}),
  args:['--disable-background-networking','--disable-sync','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND']});
 try{
  const ctx=await browser.newContext({serviceWorkers:'block'}),unexpected=[];
  await ctx.route('**/*',route=>{
    const url=route.request().url();
    if(url===origin+'/')return route.fulfill({contentType:'text/html',body:'<!doctype html><title>PRF journal qualification</title>'});
    const name=modules.find(n=>url===origin+'/'+n);
    if(name)return route.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.join(__dirname,name),'utf8')});
    unexpected.push('blocked');return route.abort();
  });
  const page=await ctx.newPage(),cdp=await ctx.newCDPSession(page);
  await cdp.send('WebAuthn.enable');
  await cdp.send('WebAuthn.addVirtualAuthenticator',{options:{protocol:'ctap2',transport:'internal',
    hasResidentKey:true,hasUserVerification:true,isUserVerified:true,automaticPresenceSimulation:true,hasPrf:true}});
  await page.goto(origin+'/');
  const result=await page.evaluate(async()=>{
    const {createQualificationPrfJournal}=await import('/d1_qualification_prf_journal.mjs');
    const {readPrfCounter}=await import('/d1_prf_counter_candidate.mjs');
    const require=(x,m)=>{if(!x)throw Error(m);};
    const refuse=async p=>{try{await p;return false;}catch(_){return true;}};
    const enc=new TextEncoder(),random=()=>crypto.getRandomValues(new Uint8Array(32));
    const hex=b=>Array.from(new Uint8Array(b),x=>x.toString(16).padStart(2,'0')).join('');
    const sha=async b=>hex(await crypto.subtle.digest('SHA-256',b));
    const b64=b=>btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/g,'');
    const value=await navigator.credentials.create({publicKey:{challenge:random(),
      rp:{id:location.hostname,name:'IAMINA'},user:{id:random(),name:'fixture',displayName:'fixture'},
      pubKeyCredParams:[{type:'public-key',alg:-7}],attestation:'none',
      authenticatorSelection:{authenticatorAttachment:'platform',residentKey:'required',userVerification:'required'},
      extensions:{prf:{}}}});
    require(value.getClientExtensionResults().prf.enabled===true,'virtual PRF advertised');
    const spki=value.response.getPublicKey(),id=new Uint8Array(value.rawId);
    const credential={version:1,credentialId:value.id,publicKeySpki:b64(spki),
      rpId:location.hostname,origin:location.origin,signCount:0};
    const material=new Uint8Array(4+id.length+spki.byteLength);
    new DataView(material.buffer).setUint32(0,id.length);
    material.set(id,4);material.set(new Uint8Array(spki),4+id.length);
    const owner=1234,token='iamina.synthetic:abc:signature',op=hex(random()),start=Date.now();
    const signer=await crypto.subtle.generateKey({name:'ECDSA',namedCurve:'P-256'},false,['sign','verify']);
    const t=['IAMINA-D1-NATIVE-PROVISION-QUALIFICATION-V2',owner,27,location.origin,
      await sha(enc.encode(JSON.stringify(['IAMINA-D1-HTTP-SESSION-V1',location.origin,token]))),
      hex(random()),hex(random()),hex(random()),op,start,start+60000];
    const ticket=JSON.stringify(t),receipt=JSON.stringify(['IAMINA-D1-NATIVE-PROVISION-QUALIFICATION-REDEEMED-V2',
      ...t.slice(1,6),await sha(material),t[6],op,await sha(enc.encode(ticket)),hex(random()),start,start+60000]);
    const sign=async text=>new Uint8Array(await crypto.subtle.sign({name:'ECDSA',hash:'SHA-256'},signer.privateKey,enc.encode(text)));
    const reservation={operationId:op,ticket,signature:await sign(ticket)};
    const redemption={operationId:op,qualificationRedeemed:true,admissionAuthorized:false,
      receipt,receiptSignature:await sign(receipt)};
    const journal=createQualificationPrfJournal({verificationKey:signer.publicKey});
    let live=true;const args={owner,credential,token,reservation,redemption,isPending:()=>live};
    require(await refuse(journal.initialize({...args,token:'iamina.wrong:abc:signature'})),'wrong session refused');
    require(await refuse(journal.initialize({...args,owner:2345})),'wrong owner refused');
    require(await refuse(journal.initialize({...args,redemption:{...redemption,receiptSignature:new Uint8Array(64)}})),'fake receipt refused');
    require(await refuse(journal.initialize({...args,redemption:{operationId:op,qualificationRedeemed:true,admissionAuthorized:false}})),'boolean refused');
    require(await refuse(readPrfCounter(credential,()=>true)),'no counter before authorization');
    const initialized=await journal.initialize(args);
    require(initialized.qualificationInitialized===true&&initialized.admissionAuthorized===false,'qualified only');
    require(await refuse(journal.initialize(args)),'receipt replay');
    const first=await readPrfCounter(credential,()=>true);
    const open=()=>journal.open({owner,credential,operationId:op,isPending:()=>live,isSession:()=>live});
    const a=await open();
    require((await a.read()).length===0,'empty after real PRF');
    const row={uuid:'01234567-1234-4abc-8def-000000000001',originalValue:7.83,unit:'mmol/L',provenance:'userEntered',recordedAt:'2026-12-01T12:00:00.000Z'};
    require((await a.mutate({kind:'insert',id:'01234567-1234-4abc-8def-000000000002',uuid:row.uuid,reading:row})).revision===2,'insert');
    const {openJournalBackup}=await import('/d1_patient_journal_codec.mjs');
    const secret='synthetic-recovery-phrase-not-a-patient-secret';
    const archive=await a.exportBackup(secret);
    const restored=await openJournalBackup(archive,secret,owner);
    require(restored.revision===2&&restored.rows[0].originalValue===7.83,'PRF lease backup exact');
    await a.retire();
    require(await refuse(a.exportBackup(secret)),'retired PRF backup refused');
    const b=await open();
    require((await b.read())[0].originalValue===7.83,'PRF reopen');
    const second=await readPrfCounter(credential,()=>true);
    require(second.revision===first.revision+2&&second.signCount>first.signCount,'durable counter advances');
    live=false;
    require(await refuse(b.read()),'retired lifecycle');
    live=true;
    require(await refuse(journal.open({owner:2345,credential,operationId:op,isPending:()=>true,isSession:()=>true})),'wrong owner denied');
    const c=await open();require((await c.read())[0].unit==='mmol/L','unchanged journal');
    window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));
    window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));
    require(await refuse(c.read()),'BFCache return cannot resurrect old lease');
    await c.retire();
    const d=await open();
    document.dispatchEvent(new Event('freeze'));
    document.dispatchEvent(new Event('resume'));
    require(await refuse(d.read()),'resume cannot resurrect frozen lease');
    await d.retire();
    const e=await open();
    Object.defineProperty(document,'visibilityState',{configurable:true,value:'hidden'});
    try{document.dispatchEvent(new Event('visibilitychange'));}
    finally{delete document.visibilityState;}
    require(document.visibilityState==='visible','restored visible');
    document.dispatchEvent(new Event('visibilitychange'));
    require(await refuse(e.read()),'hidden then visible must retire old lease');
    await e.retire();
    const aborted=journal.open({owner,credential,operationId:op,isPending:()=>true,isSession:()=>true});
    window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));
    require(await refuse(aborted),'page suspension cancels pending acquisition');
    require(await refuse(journal.open({owner,credential,operationId:op,isPending:()=>true,isSession:()=>false})),'inactive session cannot acquire');
    const fresh=await open();
    require((await fresh.read())[0].unit==='mmol/L','fresh acquisition remains possible');
    await fresh.retire();
    return {signedReceipt:true,prf:true,empty:true,mutation:true,reopen:true,negativeCases:12,counter:true};
  });
  assert.deepEqual(result,{signedReceipt:true,prf:true,empty:true,mutation:true,reopen:true,negativeCases:12,counter:true});
  assert.deepEqual(unexpected,[]);
  console.log('D1_QUALIFICATION_PRF_JOURNAL_PASS signed qualification receipt / actual virtual PRF / durable counter / empty encrypted journal / mutation / reopen / refusals / zero egress');
 }finally{await browser.close();}
})().catch(e=>{console.error('D1_QUALIFICATION_PRF_JOURNAL_FAIL',String(e.message).slice(0,500));process.exitCode=1;});
