'use strict';
// Actual Chromium IndexedDB/WebCrypto; local intercepted synthetic HTTPS.
// No deployment, actual patient data, or claim of physical possession.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {randomBytes}=require('node:crypto');
const {chromium}=require(process.env.D1_PLAYWRIGHT_MODULE||'playwright');
const origin='https://iamina-web.example.invalid';
const modules=['d1_admission_store.mjs','d1_patient_journal_codec.mjs','d1_patient_journal_store.mjs','d1_archive_candidate.mjs'];
(async()=>{
 const browser=await chromium.launch({headless:true,
  ...(process.env.D1_CHROME?{executablePath:process.env.D1_CHROME}:{}),
  args:['--disable-background-networking','--disable-sync','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND']});
 try{
  const ctx=await browser.newContext({serviceWorkers:'block'});
  const unexpected=[];
  await ctx.route('**/*',route=>{
    const url=route.request().url();
    if(url===origin+'/')return route.fulfill({contentType:'text/html',body:'<!doctype html><title>Journal qualification</title>'});
    const name=modules.find(n=>url===origin+'/'+n);
    if(name)return route.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.join(__dirname,name),'utf8')});
    unexpected.push('blocked');return route.abort();
  });
  const page=await ctx.newPage();await page.goto(origin+'/');
  const fixtureKey=Array.from(randomBytes(32));
  const result=await page.evaluate(async fixtureKey=>{
    const {createQualificationJournalStore}=await import('/d1_patient_journal_store.mjs');
    const check=(x,m)=>{if(!x)throw Error(m);};
    const refuse=async(p)=>{try{await p;return false;}catch(_){return true;}};
    const id=n=>'01234567-1234-4abc-8def-'+String(n).padStart(12,'0');
    const c={owner:1234,binding:JSON.stringify(['AQ','Ag',location.hostname,location.origin]),operationId:'a'.repeat(64)};
    const key=await crypto.subtle.importKey('raw',Uint8Array.from(fixtureKey),'AES-KW',false,['wrapKey','unwrapKey']);
    const s=createQualificationJournalStore();
    const row={uuid:id(1),originalValue:7.83,unit:'mmol/L',provenance:'userEntered',recordedAt:'2026-12-01T12:00:00.000Z'};
    const cmd={kind:'insert',id:id(100),uuid:id(1),reading:row};
    let live=true;
    const open=()=>s.open(key,c,()=>live,()=>live);
    check(await refuse(open()),'missing vault');
    await s.initializeForQualification(key,c,()=>live);
    check(await refuse(s.initializeForQualification(key,c,()=>live)),'second initialization');
    const wrong=await crypto.subtle.generateKey({name:'AES-KW',length:256},false,['wrapKey','unwrapKey']);
    check(await refuse(s.open(wrong,c,()=>true,()=>true)),'wrong wrapping key');
    let a=await open();
    check((await a.read()).length===0,'empty');
    check((await a.mutate(cmd)).revision===2,'insert');
    check((await a.mutate(cmd)).replay===true,'replay');
    check((await a.read())[0].originalValue===7.83,'original');
    const b=await open(); // a is superseded by a second independent lease
    check(await refuse(a.mutate({kind:'delete',id:id(101),uuid:id(1)})),'stale mutation');
    await a.retire();
    check((await b.read())[0].unit==='mmol/L','successor not retired');
    const edit={kind:'edit',id:id(102),uuid:id(1),reading:{...row,originalValue:142,unit:'mg/dL'}};
    check((await b.mutate(edit)).revision===3,'edit');
    const {openJournalBackup}=await import('/d1_patient_journal_codec.mjs');
    const secret='synthetic-recovery-phrase-not-a-patient-secret';
    const archive=await b.exportBackup(secret);
    const recovered=await openJournalBackup(archive,secret,c.owner);
    check(recovered.revision===3&&recovered.rows[0].originalValue===142&&recovered.rows[0].unit==='mg/dL','backup exact snapshot');
    check(await refuse(openJournalBackup(archive,secret,c.owner+1)),'wrong owner backup');
    check(await refuse(a.exportBackup(secret)),'superseded export refused');
    await b.retire();check(await refuse(b.read()),'retired read');
    check(await refuse(b.exportBackup(secret)),'retired export refused');
    // Deterministically hold the backup KDF, not the authorization checks.
    // Real WebCrypto still derives the key; only the test schedules its start.
    const interruptedExport=async(action)=>{
      const lease=await open();
      const original=crypto.subtle.deriveKey;
      let entered,release,timer;
      const started=new Promise(r=>{entered=r;});
      const gate=new Promise(r=>{release=r;});
      crypto.subtle.deriveKey=async function(...args){
        if(args[0]?.name==='PBKDF2'){entered();await gate;}
        return original.apply(this,args);
      };
      const pending=refuse(lease.exportBackup(secret));
      let successor;
      try{
        await Promise.race([started,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('backup KDF not reached')),10000);})]);
        successor=await action(lease);
        release();
        check(await pending,'interrupted export returned archive');
        if(successor){
          check((await successor.read())[0].originalValue===142,'stale export retired successor');
          await successor.retire();
        }
      }finally{
        clearTimeout(timer);release();crypto.subtle.deriveKey=original;
        await pending;
        await lease.retire();
        live=true;
      }
    };
    await interruptedExport(async lease=>{await lease.retire();});
    await interruptedExport(async()=>{live=false;});
    await interruptedExport(async()=>open());
    const next=await open();
    check((await next.read())[0].originalValue===142,'reopened ciphertext');
    live=false;
    check(await refuse(next.mutate({kind:'delete',id:id(103),uuid:id(1)})),'cancelled mutation');
    live=true;
    const last=await open();
    check((await last.read())[0].originalValue===142,'cancelled write did not commit');
    const del={kind:'delete',id:id(104),uuid:id(1)};
    check((await last.mutate(del)).revision===4,'delete');
    check((await last.mutate(del)).replay,'delete replay');
    check((await last.read()).length===0,'empty after delete');
    await last.retire();
    // Independently inspect raw database, not through the encryption codec.
    const db=await new Promise((resolve,reject)=>{const r=indexedDB.open('iamina-d1-admission-patient-journal-qualification-v1',1);r.onsuccess=()=>resolve(r.result);r.onerror=reject;});
    let raw;
    try{raw=await new Promise((resolve,reject)=>{
      const tx=db.transaction('state','readonly'),req=tx.objectStore('state').getAll();
      tx.oncomplete=()=>resolve(req.result);tx.onabort=reject;
    });}finally{db.close();}
    check(raw.length===3,'durable record count');
    check(raw.filter(r=>r.wrapped instanceof Uint8Array&&r.wrapped.length===40).length===1,'wrapped data key only');
    const sealed=raw.find(r=>r.cipher instanceof Uint8Array);
    check(sealed&&sealed.revision===4&&sealed.iv.length===12&&sealed.cipher.length>16,'sealed record');
    const inspected=JSON.stringify(raw.map(r=>({...r,cipher:undefined,iv:undefined})));
    check(!inspected.includes('originalValue')&&!inspected.includes('mg/dL')&&!inspected.includes(id(1)),'no plaintext data');
    window.reopenJournal=async()=>{
      const l=await open();
      const rows=await l.read();
      await l.retire();
      return rows.length===0;
    };
    return true;
  },fixtureKey);
  assert.equal(result,true);
  assert.equal(await page.evaluate(()=>window.reopenJournal()),true);
  // New document, same real IndexedDB; the test key is delivered in RAM only.
  await page.reload();
  await page.evaluate(async fixtureKey=>{
    const {createQualificationJournalStore}=await import('/d1_patient_journal_store.mjs');
    const key=await crypto.subtle.importKey('raw',Uint8Array.from(fixtureKey),'AES-KW',false,['wrapKey','unwrapKey']);
    const c={owner:1234,binding:JSON.stringify(['AQ','Ag',location.hostname,location.origin]),operationId:'a'.repeat(64)};
    window.lease=await createQualificationJournalStore().open(key,c,()=>true,()=>true);
  },fixtureKey);
  assert.equal(await page.evaluate(async()=> (await window.lease.read()).length),0);
  const tab=await ctx.newPage();await tab.goto(origin+'/');
  await tab.evaluate(async fixtureKey=>{
    const {createQualificationJournalStore}=await import('/d1_patient_journal_store.mjs');
    const key=await crypto.subtle.importKey('raw',Uint8Array.from(fixtureKey),'AES-KW',false,['wrapKey','unwrapKey']);
    const c={owner:1234,binding:JSON.stringify(['AQ','Ag',location.hostname,location.origin]),operationId:'a'.repeat(64)};
    window.lease=await createQualificationJournalStore().open(key,c,()=>true,()=>true);
  },fixtureKey);
  assert.equal(await page.evaluate(async()=>{
    try{await window.lease.read();return false;}catch(_){return true;}
  }),true);
  assert.equal(await tab.evaluate(async()=> (await window.lease.read()).length),0);
  await tab.evaluate(()=>window.lease.retire());
  fixtureKey.fill(0);
  assert.deepEqual(unexpected,[]);
  console.log('D1_PATIENT_JOURNAL_BROWSER_PASS empty/insert/edit/delete/replay/lease retirement/reopen/cancel/independent encrypted storage and wrapped key; wrong wrapping key refused; reload and cross-tab fencing; no egress');
 }finally{await browser.close();}
})().catch(e=>{console.error('D1_PATIENT_JOURNAL_BROWSER_FAIL',e.message);process.exitCode=1;});
