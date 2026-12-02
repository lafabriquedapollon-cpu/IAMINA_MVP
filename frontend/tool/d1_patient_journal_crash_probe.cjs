'use strict';
// Crash only the dedicated persistent Chromium fixture, never a user browser.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
const {randomBytes}=require('node:crypto');
const {chromium}=require(process.env.D1_PLAYWRIGHT_MODULE||'playwright');
let completed=false;
process.on('exit',()=>{if(!completed)process.exitCode=1;});
const origin='https://iamina-web.example.invalid';
const modules=['d1_admission_store.mjs','d1_patient_journal_codec.mjs','d1_patient_journal_store.mjs','d1_archive_candidate.mjs'];
(async()=>{
 const profile=fs.mkdtempSync(path.join(os.tmpdir(),'iamina-restore-crash-fixture-'));
 const rawKey=randomBytes(32);
 let ctx;
 const unexpected=[];
 const launch=async()=>{
   const context=await chromium.launchPersistentContext(profile,{headless:true,serviceWorkers:'block',
     ...(process.env.D1_CHROME?{executablePath:process.env.D1_CHROME}:{}),
     args:['--disable-background-networking','--disable-sync','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND']});
   await context.route('**/*',route=>{
     const url=route.request().url();
     if(url===origin+'/')return route.fulfill({contentType:'text/html',body:'<!doctype html><title>Crash qualification</title>'});
     const name=modules.find(n=>url===origin+'/'+n);
     if(name)return route.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.join(__dirname,name),'utf8')});
     unexpected.push('blocked');return route.abort();
   });
   return context;
 };
 try{
   ctx=await launch();
   const page=ctx.pages()[0]||await ctx.newPage();await page.goto(origin+'/');
   const before=await page.evaluate(async raw=>{
     const {createAdmissionStore}=await import('/d1_admission_store.mjs');
     const {emptyJournalSnapshot,applyJournalOperation,sealJournalSnapshot,sealJournalBackup,planJournalRecovery}=await import('/d1_patient_journal_codec.mjs');
     const {prepareJournalRecordTransition}=await import('/d1_patient_journal_store.mjs');
     const key=await crypto.subtle.importKey('raw',Uint8Array.from(raw),{name:'AES-GCM'},false,['encrypt','decrypt']);
     const c={owner:1234,binding:JSON.stringify(['AQ','Ag',location.hostname,location.origin]),operationId:'a'.repeat(64)};
     const id=n=>'01234567-1234-4abc-8def-'+String(n).padStart(12,'0');
     const row={uuid:id(1),originalValue:7.83,unit:'mmol/L',provenance:'userEntered',recordedAt:'2026-12-01T12:00:00.000Z'};
     const cmd={kind:'insert',id:id(100),uuid:id(1),reading:row};
     const prior=(await applyJournalOperation(emptyJournalSnapshot(),cmd)).snapshot;
     const edited=(await applyJournalOperation(prior,{kind:'edit',id:id(101),uuid:id(1),reading:{...row,originalValue:142,unit:'mg/dL'}})).snapshot;
     const target=(await applyJournalOperation(edited,{kind:'delete',id:id(102),uuid:id(1)})).snapshot;
     const secret='synthetic-recovery-phrase-not-a-patient-secret';
     const archive=await sealJournalBackup(target,secret,c.owner);
     const archiveSha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',archive)),x=>x.toString(16).padStart(2,'0')).join('');
     const plan=await planJournalRecovery(prior,archive,secret,c.owner,{version:1,owner:c.owner,revision:target.revision,archiveSha256});
     if(plan.kind!=='advance')throw Error('plan refused');
     const record=await sealJournalSnapshot(key,c,prior),next=await sealJournalSnapshot(key,c,plan.snapshot);
     const fence={owner:c.owner,operationId:c.operationId,leaseId:'b'.repeat(64),serial:1,active:true,revision:prior.revision};
     const lifecycle={version:1,...c,wrapped:crypto.getRandomValues(new Uint8Array(40))};
     const store=createAdmissionStore('iamina-d1-admission-crash-qualification-v1');
     await store.transactionWithLifecycle(c.owner,true,(r,f,db,m)=>{
       if(r!==undefined||f!==undefined||m!==undefined)throw Error('fixture not fresh');
       db.add(record,'owner:'+c.owner);db.add(fence,'fence');db.add(lifecycle,'lifecycle:'+c.owner);
     });
     await store.transactionWithLifecycle(c.owner,true,(r,f,db,m)=>{
       const replacement=prepareJournalRecordTransition(c,{record,fence,lifecycle},{record:r,fence:f,lifecycle:m},next);
       db.put(next,'owner:'+c.owner);db.put(replacement,'fence');
     });
     return store.transactionWithLifecycle(c.owner,false,(r,f,_db,m)=>({record:r,fence:f,lifecycle:m,target,cmd}));
   },Array.from(rawKey));
   assert.equal(before.record.revision,4);assert.equal(before.fence.revision,4);
   const browser=ctx.browser();assert.ok(browser,'dedicated browser handle missing');
   const session=await browser.newBrowserCDPSession();
   let timer;
   const disconnected=new Promise((resolve,reject)=>{
     timer=setTimeout(()=>reject(Error('crash disconnect not observed')),15000);
     browser.once('disconnected',resolve);
   });
   // Browser.crash targets only this newly launched dedicated browser.
   const crashRequest=session.send('Browser.crash').catch(()=>{});
   try{await disconnected;}finally{clearTimeout(timer);}
   assert.equal(browser.isConnected(),false);
   void crashRequest; // The CDP reply may never settle when its process crashes.
   ctx=null;
   console.log('D1_RESTORE_CRASH_DISCONNECT_OBSERVED');
   ctx=await launch();
   const restarted=ctx.pages()[0]||await ctx.newPage();await restarted.goto(origin+'/');
   const after=await restarted.evaluate(async raw=>{
     const {createAdmissionStore}=await import('/d1_admission_store.mjs');
     const {openJournalSnapshot,applyJournalOperation}=await import('/d1_patient_journal_codec.mjs');
     const key=await crypto.subtle.importKey('raw',Uint8Array.from(raw),{name:'AES-GCM'},false,['encrypt','decrypt']);
     const c={owner:1234,binding:JSON.stringify(['AQ','Ag',location.hostname,location.origin]),operationId:'a'.repeat(64)};
     const store=createAdmissionStore('iamina-d1-admission-crash-qualification-v1');
     const actual=await store.transactionWithLifecycle(c.owner,false,(r,f,_db,m)=>({record:r,fence:f,lifecycle:m}));
     const target=await openJournalSnapshot(key,c,actual.record);
     const uuid='01234567-1234-4abc-8def-000000000001';
     const cmd={kind:'insert',id:'01234567-1234-4abc-8def-000000000100',uuid,reading:{uuid,originalValue:7.83,unit:'mmol/L',provenance:'userEntered',recordedAt:'2026-12-01T12:00:00.000Z'}};
     let resurrectionRefused=false;
     try{await applyJournalOperation(target,{...cmd,id:'01234567-1234-4abc-8def-000000000103'});}catch(_){resurrectionRefused=true;}
     return {...actual,target,replay:(await applyJournalOperation(target,cmd)).replay,resurrectionRefused};
   },Array.from(rawKey));
   for(const field of ['record','fence','lifecycle','target'])assert.deepEqual(after[field],before[field]);
   assert.equal(after.replay,true);assert.equal(after.resurrectionRefused,true);
   assert.deepEqual(unexpected,[]);
   console.log('D1_RESTORE_CRASH_PASS '+JSON.stringify({revision:after.record.revision,scenarios:['crash-disconnect','same-encrypted-record','same-fence','same-lifecycle','decrypt-exact','idempotence','tombstone','no-egress']}));
 }finally{
   rawKey.fill(0);
   if(ctx)await ctx.close().catch(()=>{});
   // Remove only the unique profile created by this invocation.
   fs.rmSync(profile,{recursive:true,force:true,maxRetries:5,retryDelay:200});
 }
})().then(()=>{completed=true;}).catch(e=>{console.error('D1_RESTORE_CRASH_FAIL',e.message);process.exitCode=1;});
