'use strict';
// Real IndexedDB transaction test, using only the existing isolated QA origin.
// The in-memory checkpoint is a fixture, NOT release authority or a restore API.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const playwright=require(process.env.D1_PLAYWRIGHT_MODULE||'playwright');
const origin='https://iamina-web.example.invalid';
const modules=['d1_admission_store.mjs','d1_patient_journal_codec.mjs','d1_patient_journal_store.mjs','d1_archive_candidate.mjs'];
(async()=>{
 const engine=process.env.D1_BROWSER_ENGINE||'chromium';
 assert.ok(['chromium','webkit'].includes(engine));
 const browser=await playwright[engine].launch({headless:true,
   ...(engine==='chromium'?{
     ...(process.env.D1_CHROME?{executablePath:process.env.D1_CHROME}:{}),
     args:['--disable-background-networking','--disable-sync','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND']
   }:{})});
 console.log('D1_RESTORE_ENGINE '+engine+' '+browser.version());
 try{
  const ctx=await browser.newContext({serviceWorkers:'block'});
  const unexpected=[];
  await ctx.route('**/*',route=>{
    const url=route.request().url();
    if(url===origin+'/')return route.fulfill({contentType:'text/html',body:'<!doctype html><title>Restore qualification</title>'});
    const name=modules.find(n=>url===origin+'/'+n);
    if(name)return route.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.join(__dirname,name),'utf8')});
    unexpected.push('blocked');return route.abort();
  });
  const page=await ctx.newPage();await page.goto(origin+'/');
  const result=await page.evaluate(async()=>{
   const {createAdmissionStore}=await import('/d1_admission_store.mjs');
   const {emptyJournalSnapshot,applyJournalOperation,sealJournalSnapshot,openJournalSnapshot,sealJournalBackup,planJournalRecovery}=await import('/d1_patient_journal_codec.mjs');
   const {stageJournalRecordTransition}=await import('/d1_patient_journal_store.mjs');
   const check=(v,m)=>{if(!v)throw Error(m);};
   const refuse=async p=>{try{await p;return false;}catch(_){return true;}};
   const dbName='iamina-d1-admission-restore-qualification-v1';
   const store=createAdmissionStore(dbName);
   const id=n=>'01234567-1234-4abc-8def-'+String(n).padStart(12,'0');
   const c={owner:1234,binding:JSON.stringify(['AQ','Ag',location.hostname,location.origin]),operationId:'a'.repeat(64)};
   // Temporary synthetic key is retained in the harness only, never stored.
   const key=await crypto.subtle.generateKey({name:'AES-GCM',length:256},false,['encrypt','decrypt']);
   const row={uuid:id(1),originalValue:7.83,unit:'mmol/L',provenance:'userEntered',recordedAt:'2026-12-01T12:00:00.000Z'};
   const command={kind:'insert',id:id(100),uuid:id(1),reading:row};
   const prior=(await applyJournalOperation(emptyJournalSnapshot(),command)).snapshot;
   const updated=(await applyJournalOperation(prior,{kind:'edit',id:id(101),uuid:id(1),reading:{...row,originalValue:142,unit:'mg/dL'}})).snapshot;
   const target=(await applyJournalOperation(updated,{kind:'delete',id:id(102),uuid:id(1)})).snapshot;
   const secret='synthetic-recovery-phrase-not-a-patient-secret';
   const archive=await sealJournalBackup(target,secret,c.owner);
   const archiveSha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',archive)),x=>x.toString(16).padStart(2,'0')).join('');
   const checkpoint={version:1,owner:c.owner,revision:target.revision,archiveSha256};
   const plan=await planJournalRecovery(prior,archive,secret,c.owner,checkpoint);
   check(plan.kind==='advance'&&plan.baseRevision===prior.revision,'plan');
   const record=await sealJournalSnapshot(key,c,prior);
   const next=await sealJournalSnapshot(key,c,plan.snapshot);
   const fence={owner:c.owner,operationId:c.operationId,leaseId:'b'.repeat(64),serial:1,active:true,revision:prior.revision};
   const lifecycle={version:1,...c,wrapped:crypto.getRandomValues(new Uint8Array(40))};
   const expected={record,fence,lifecycle};
   await store.transactionWithLifecycle(c.owner,true,(r,f,db,m)=>{
     check(r===undefined&&f===undefined&&m===undefined,'fixture not fresh');
     db.add(record,'owner:'+c.owner);db.add(fence,'fence');db.add(lifecycle,'lifecycle:'+c.owner);
   });
   const read=()=>store.transactionWithLifecycle(c.owner,false,(r,f,_db,m)=>({record:r,fence:f,lifecycle:m}));
   const verifyPrior=async()=>{
     const observed=await read();
     check(JSON.stringify(observed)===JSON.stringify(expected),'prior changed');
     check(JSON.stringify(await openJournalSnapshot(key,c,observed.record))===JSON.stringify(prior),'prior plaintext changed');
   };
   const restore=(abortAt)=>store.transactionWithLifecycle(c.owner,true,(r,f,db,m)=>{
     // Use the real staging path, with fault injection only in the harness.
     let staged=0;
     const faultingPort={put(value,key){
       const request=db.put(value,key);
       staged++;
       if(staged===abortAt)throw Error('synthetic interruption after staging');
       return request;
     }};
     stageJournalRecordTransition(c,expected,{record:r,fence:f,lifecycle:m},next,faultingPort);
     check(staged===2,'expected exactly two staged writes');
   });
   check(await refuse(restore(1)),'first staged write not aborted');await verifyPrior();
   check(await refuse(restore(2)),'both staged writes not aborted');await verifyPrior();
   await store.transactionWithLifecycle(c.owner,true,(_r,f,db)=>db.put({...f,serial:f.serial+1},'fence'));
   check(await refuse(restore(0)),'stale CAS accepted');
   const stale=await read();
   check(stale.record.revision===prior.revision&&stale.fence.serial===2,'stale CAS wrote');
   // Fresh explicit fixture lease, not a release permission.
   expected.fence=stale.fence;
   await restore(0);
   const actual=await read();
   check(actual.record.revision===target.revision&&actual.fence.revision===target.revision&&actual.fence.serial===2,'commit pair');
   const recovered=await openJournalSnapshot(key,c,actual.record);
   check(JSON.stringify(recovered)===JSON.stringify(target),'restored snapshot');
   check((await applyJournalOperation(recovered,command)).replay,'idempotence');
   check(await refuse(applyJournalOperation(recovered,{...command,id:id(103)})),'resurrected tombstone');
   check(await refuse(planJournalRecovery(recovered,archive,secret,c.owner,{...checkpoint,revision:prior.revision})),'mismatched revision');
   // Store connections are closed per transaction. A second document will
   // independently observe the committed encrypted record and fence.
   return {revision:actual.record.revision,serial:actual.fence.serial,
     cipher:Array.from(actual.record.cipher),iv:Array.from(actual.record.iv),
     scenarios:['abort-record','abort-pair','stale-cas','commit-pair','tombstone','idempotence']};
  });
  const tab=await ctx.newPage();await tab.goto(origin+'/');
  const observed=await tab.evaluate(async()=>{
    const {createAdmissionStore}=await import('/d1_admission_store.mjs');
    return createAdmissionStore('iamina-d1-admission-restore-qualification-v1').transactionWithLifecycle(1234,false,(r,f)=>({
      revision:r.revision,serial:f.serial,fenceRevision:f.revision,cipher:Array.from(r.cipher),iv:Array.from(r.iv)}));
  });
  assert.equal(observed.revision,result.revision);
  assert.equal(observed.fenceRevision,result.revision);
  assert.equal(observed.serial,result.serial);
  assert.deepEqual(observed.cipher,result.cipher);assert.deepEqual(observed.iv,result.iv);
  assert.deepEqual(unexpected,[]);
  console.log('D1_RESTORE_TRANSACTION_PASS '+JSON.stringify({scenarios:[...result.scenarios,'second-document','no-egress'],revision:result.revision}));
 }finally{await browser.close();}
})().catch(e=>{console.error('D1_RESTORE_TRANSACTION_FAIL',e.message);process.exitCode=1;});
