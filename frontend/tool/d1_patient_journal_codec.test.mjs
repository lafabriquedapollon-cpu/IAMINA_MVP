import {test} from 'node:test';
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {emptyJournalSnapshot,applyJournalOperation,sealJournalSnapshot,openJournalSnapshot,sealJournalBackup,openJournalBackup,verifyJournalBackupCheckpoint,planJournalRecovery}
  from './d1_patient_journal_codec.mjs';

const context={owner:1234,binding:JSON.stringify(['AQ','Ag','patient.example.invalid','https://patient.example.invalid']),operationId:'a'.repeat(64)};
const id=n=>'01234567-1234-4abc-8def-'+String(n).padStart(12,'0');
const row=(n=1,value=7.83,unit='mmol/L')=>({
  uuid:id(n),originalValue:value,unit,provenance:'userEntered',recordedAt:'2026-12-01T12:00:00.000Z'});
const insert=(n=1,op=100)=>({kind:'insert',id:id(op),uuid:id(n),reading:row(n)});
const fresh=()=>webcrypto.subtle.generateKey({name:'AES-GCM',length:256},false,['encrypt','decrypt']);
const refused=p=>assert.rejects(p,/D1_PATIENT_JOURNAL_REFUSED/);

test('empty encrypted initial journal contains no fixture reading',async()=>{
  const key=await fresh(),empty=emptyJournalSnapshot();
  assert.deepEqual(empty,{version:1,revision:1,rows:[],operations:[]});
  const sealed=await sealJournalSnapshot(key,context,empty);
  assert.equal(sealed.owner,1234);
  assert.deepEqual(Object.keys(sealed).sort(),['binding','cipher','iv','operationId','owner','revision','version']);
  assert.deepEqual(await openJournalSnapshot(key,context,sealed),empty);
  assert.notDeepEqual((await sealJournalSnapshot(key,context,empty)).iv,sealed.iv);
});
test('insert edit delete preserve raw unit and replay exactly once',async()=>{
  const key=await fresh();
  let s=emptyJournalSnapshot();
  const apply=async op=>{const r=await applyJournalOperation(s,op);s=r.snapshot;return r;};
  assert.equal((await apply(insert())).replay,false);
  assert.equal((await apply(insert())).replay,true);
  assert.equal(s.revision,2);assert.deepEqual(s.rows,[row()]);
  const edit={kind:'edit',id:id(101),uuid:id(1),reading:row(1,142,'mg/dL')};
  await apply(edit);assert.deepEqual(s.rows,[edit.reading]);
  s=await openJournalSnapshot(key,context,await sealJournalSnapshot(key,context,s));
  assert.equal((await apply(insert())).replay,true);assert.deepEqual(s.rows,[edit.reading]);
  const remove={kind:'delete',id:id(102),uuid:id(1)};
  await apply(remove);assert.equal((await apply(remove)).replay,true);
  assert.deepEqual(s.rows,[]);assert.equal(s.revision,4);
  await refused(apply(insert(1,103)));
  assert.deepEqual(await openJournalSnapshot(key,context,await sealJournalSnapshot(key,context,s)),s);
});
test('operation id cannot be reused for a changed payload',async()=>{
  const {snapshot:s}=await applyJournalOperation(emptyJournalSnapshot(),insert());
  await refused(applyJournalOperation(s,{...insert(),reading:row(1,8)}));
  await refused(applyJournalOperation(s,{kind:'delete',id:id(100),uuid:id(1)}));
  await refused(applyJournalOperation(s,insert(2,100)));
  assert.deepEqual(s.rows,[row()]);
});
test('refuse missing explicit units, legacy provenance, invalid timestamp and numeric overflow',async()=>{
  for(const change of [{unit:'mg/dl'},{unit:null},{provenance:'legacyUnknown'},
    {originalValue:Infinity},{originalValue:0},{originalValue:-1},
    {originalValue:Number.MAX_VALUE},{recordedAt:'2026-02-30T12:00:00.000Z'},
    {recordedAt:'2026-12-01'},{uuid:id(2)}]){
    await refused(applyJournalOperation(emptyJournalSnapshot(),{...insert(),reading:{...row(),...change}}));
  }
});
test('metadata and AEAD bind patient, credential, origin, operation and revision',async()=>{
  const key=await fresh(),record=await sealJournalSnapshot(key,context,emptyJournalSnapshot());
  for(const c of [{...context,owner:2345},{...context,operationId:'b'.repeat(64)},
    {...context,binding:JSON.stringify(['Aw','Ag','patient.example.invalid','https://patient.example.invalid'])},
    {...context,binding:JSON.stringify(['AQ','Ag','foreign.example.invalid','https://foreign.example.invalid'])}]){
    await refused(openJournalSnapshot(key,c,record));
    await refused(openJournalSnapshot(key,c,{...record,...c}));
  }
  for(const changed of [{revision:2},{iv:Uint8Array.from(record.iv,x=>x^1)},
    {cipher:Uint8Array.from(record.cipher,x=>x^1)},{version:2}]){
    await refused(openJournalSnapshot(key,context,{...record,...changed}));
  }
  await refused(openJournalSnapshot(await fresh(),context,record));
});
test('reject extractable and wrong-purpose keys',async()=>{
  const extractable=await webcrypto.subtle.generateKey({name:'AES-GCM',length:256},true,['encrypt','decrypt']);
  const wrong=await webcrypto.subtle.generateKey({name:'AES-KW',length:256},false,['wrapKey','unwrapKey']);
  await refused(sealJournalSnapshot(extractable,context,emptyJournalSnapshot()));
  await refused(sealJournalSnapshot(wrong,context,emptyJournalSnapshot()));
});
test('reject malformed revision, orphan rows, duplicate ids and resurrection history',async()=>{
  const key=await fresh(),{snapshot:s}=await applyJournalOperation(emptyJournalSnapshot(),insert());
  for(const bad of [{...s,revision:3},{...s,rows:[]},{...s,rows:[row(),row()]},
    {...s,operations:[{...s.operations[0],kind:'edit'}]},
    {...s,revision:3,operations:[...s.operations,...s.operations]},
    {...s,rows:[{...row(),unknown:1}]}]){
    await refused(sealJournalSnapshot(key,context,bad));
  }
});
test('invalid commands do not invent rows',async()=>{
  for(const op of [{kind:'delete',id:id(100),uuid:id(1)},
    {kind:'edit',id:id(100),uuid:id(1),reading:row()},
    {...insert(),untrusted:true},{...insert(),id:'not-uuid'}]){
    await refused(applyJournalOperation(emptyJournalSnapshot(),op));
  }
});
test('asynchronous operation snapshots caller input before digest',async()=>{
  const prior=emptyJournalSnapshot(),op=insert();
  const result=applyJournalOperation(prior,op);
  op.reading.originalValue=100;prior.rows.push(row(2));
  const {snapshot:s}=await result;
  assert.deepEqual(s.rows,[row()]);
});

test('portable backup preserves revision, raw units, idempotency and deletion history',async()=>{
  const secret='synthetic-recovery-phrase-not-a-patient-secret';
  let s=(await applyJournalOperation(emptyJournalSnapshot(),insert())).snapshot;
  s=(await applyJournalOperation(s,insert(2,101))).snapshot;
  s=(await applyJournalOperation(s,{kind:'delete',id:id(102),uuid:id(1)})).snapshot;
  const archive=await sealJournalBackup(s,secret,context.owner);
  const other=await sealJournalBackup(s,secret,context.owner);
  assert.notDeepEqual(archive,other);
  assert.equal(new TextDecoder().decode(archive).includes('originalValue'),false);
  const restored=await openJournalBackup(archive,secret,context.owner);
  assert.deepEqual(restored,s);
  assert.equal((await applyJournalOperation(restored,insert())).replay,true);
  await refused(applyJournalOperation(restored,insert(1,103)));
  await refused(openJournalBackup(archive,secret,context.owner+1));
  await refused(openJournalBackup(archive,secret+'-wrong',context.owner));
  const tampered=archive.slice();tampered[tampered.length-1]^=1;
  await refused(openJournalBackup(tampered,secret,context.owner));
  await refused(openJournalBackup(new Uint8Array(4*1024*1024+53),secret,context.owner));
  await refused(sealJournalBackup({...s,revision:99},secret,context.owner));
});

const archiveDigest=async archive=>Array.from(new Uint8Array(
  await webcrypto.subtle.digest('SHA-256',archive)),x=>x.toString(16).padStart(2,'0')).join('');
test('recovery preflight requires the exact independent checkpoint and refuses old or substituted archives',async()=>{
  const secret='synthetic-recovery-phrase-not-a-patient-secret';
  const old=(await applyJournalOperation(emptyJournalSnapshot(),insert())).snapshot;
  const latest=(await applyJournalOperation(old,{kind:'delete',id:id(101),uuid:id(1)})).snapshot;
  const older=await sealJournalBackup(old,secret,context.owner);
  const archive=await sealJournalBackup(latest,secret,context.owner);
  const substitute=await sealJournalBackup(latest,secret,context.owner);
  const checkpoint={version:1,owner:context.owner,revision:latest.revision,
    archiveSha256:await archiveDigest(archive)};
  assert.deepEqual(await verifyJournalBackupCheckpoint(archive,secret,context.owner,checkpoint),latest);
  await refused(verifyJournalBackupCheckpoint(older,secret,context.owner,checkpoint));
  await refused(verifyJournalBackupCheckpoint(substitute,secret,context.owner,checkpoint));
  await refused(verifyJournalBackupCheckpoint(archive,secret,context.owner+1,checkpoint));
  await refused(verifyJournalBackupCheckpoint(archive,secret+'-wrong',context.owner,checkpoint));
  await refused(verifyJournalBackupCheckpoint(archive,secret,context.owner,{...checkpoint,revision:old.revision}));
  await refused(verifyJournalBackupCheckpoint(older,secret,context.owner,{...checkpoint,archiveSha256:await archiveDigest(older)}));
  for(const bad of [null,{...checkpoint,version:2},{...checkpoint,extra:true},
    {...checkpoint,archiveSha256:'A'.repeat(64)},{...checkpoint,revision:0}]){
    await refused(verifyJournalBackupCheckpoint(archive,secret,context.owner,bad));
  }
  const changed=archive.slice();changed[changed.length-1]^=1;
  await refused(verifyJournalBackupCheckpoint(changed,secret,context.owner,checkpoint));
  assert.deepEqual(await openJournalBackup(older,secret,context.owner),old);
  // The original parsing API deliberately still makes no freshness assertion.
});
test('recovery preflight snapshots mutable inputs before asynchronous crypto',async()=>{
  const secret='synthetic-recovery-phrase-not-a-patient-secret';
  const s=(await applyJournalOperation(emptyJournalSnapshot(),insert())).snapshot;
  const archive=await sealJournalBackup(s,secret,context.owner);
  const checkpoint={version:1,owner:context.owner,revision:s.revision,
    archiveSha256:await archiveDigest(archive)};
  const pending=verifyJournalBackupCheckpoint(archive,secret,context.owner,checkpoint);
  archive.fill(0);checkpoint.revision=99;checkpoint.archiveSha256='0'.repeat(64);
  assert.deepEqual(await pending,s);
});

test('recovery plan advances the exact journal lineage and preserves tombstones',async()=>{
  const secret='synthetic-recovery-phrase-not-a-patient-secret';
  const prior=(await applyJournalOperation(emptyJournalSnapshot(),insert())).snapshot;
  let next=(await applyJournalOperation(prior,insert(2,101))).snapshot;
  next=(await applyJournalOperation(next,{kind:'delete',id:id(102),uuid:id(1)})).snapshot;
  const archive=await sealJournalBackup(next,secret,context.owner);
  const cp={version:1,owner:context.owner,revision:next.revision,archiveSha256:await archiveDigest(archive)};
  const planned=await planJournalRecovery(prior,archive,secret,context.owner,cp);
  assert.deepEqual(planned,{kind:'advance',baseRevision:prior.revision,snapshot:next});
  assert.deepEqual(prior.rows,[row()]);
  assert.equal((await applyJournalOperation(planned.snapshot,insert())).replay,true);
  await refused(applyJournalOperation(planned.snapshot,insert(1,104)));
  assert.deepEqual(await planJournalRecovery(next,archive,secret,context.owner,cp),
    {kind:'unchanged',baseRevision:next.revision,snapshot:next});
});
test('recovery plan refuses rollback, divergent history and inconsistent row evidence',async()=>{
  const secret='synthetic-recovery-phrase-not-a-patient-secret';
  const prior=(await applyJournalOperation(emptyJournalSnapshot(),insert())).snapshot;
  const next=(await applyJournalOperation(prior,insert(2,101))).snapshot;
  const fork=(await applyJournalOperation(emptyJournalSnapshot(),insert(3,100))).snapshot;
  const forkNext=(await applyJournalOperation(fork,insert(4,101))).snapshot;
  const sameRevision={...prior,rows:[row(1,9)]};
  const changedOld={...next,rows:[row(1,9),row(2)]};
  const changedNew={...next,rows:[row(),row(2,9)]};
  const verify=async(current,backup)=>{
    const archive=await sealJournalBackup(backup,secret,context.owner);
    const cp={version:1,owner:context.owner,revision:backup.revision,archiveSha256:await archiveDigest(archive)};
    return planJournalRecovery(current,archive,secret,context.owner,cp);
  };
  await refused(verify(next,prior));
  await refused(verify(prior,forkNext));
  await refused(verify(prior,sameRevision));
  await refused(verify(prior,changedOld));
  await refused(verify(prior,changedNew));
});
