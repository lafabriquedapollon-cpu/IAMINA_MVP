// D1 product journal snapshot codec. Internal cryptographic primitive only.
// No authorization, key generation, persistence, migration, sync, or UI.
// The trusted future lease coordinator owns the key, provenance and durable CAS.
// Deliberately different from the read-only physical laboratory record format.
import {sealArchive,openArchive} from './d1_archive_candidate.mjs';
const enc=new TextEncoder(),dec=new TextDecoder('utf-8',{fatal:true});
const domain='IAMINA-D1-PATIENT-JOURNAL-SNAPSHOT-V1';
const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const hex=/^[0-9a-f]{64}$/;
const maxRows=2048,maxOps=8192,maxBytes=4*1024*1024;
const fail=()=>new Error('D1_PATIENT_JOURNAL_REFUSED');
const require=ok=>{if(!ok)throw fail();};
const keys=(x,k)=>x!==null&&typeof x==='object'&&!Array.isArray(x)&&
  Object.keys(x).length===k.length&&k.every(v=>Object.hasOwn(x,v));
const positive=x=>Number.isSafeInteger(x)&&x>0;
const version=x=>positive(x)&&x<=0xffffffff;
const str=(x,pattern)=>typeof x==='string'&&pattern.test(x);
const own=(x)=>positive(x);
const canonical=x=>JSON.stringify(x);
const canonicalB64=x=>{
  if(typeof x!=='string'||x.length<1||x.length>8192||!/^[A-Za-z0-9_-]+$/.test(x))return false;
  try{
    const text=atob(x.replace(/-/g,'+').replace(/_/g,'/')+'='.repeat((4-x.length%4)%4));
    return btoa(text).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/g,'')===x;
  }catch(_){return false;}
};
function context(c){
  require(keys(c,['owner','binding','operationId'])&&own(c.owner)&&
    typeof c.binding==='string'&&c.binding.length<=16384&&str(c.operationId,hex));
  const b=JSON.parse(c.binding);
  require(Array.isArray(b)&&b.length===4&&canonical(b)===c.binding&&
    canonicalB64(b[0])&&canonicalB64(b[1])&&
    typeof b[2]==='string'&&b[2].length>0&&b[2]===b[2].toLowerCase()&&
    typeof b[3]==='string'&&b[3]==='https://'+b[2]);
  const url=new URL(b[3]);
  require(url.origin===b[3]&&url.hostname===b[2]&&url.port==='');
  return Object.freeze({owner:c.owner,binding:c.binding,operationId:c.operationId});
}
function keyValid(key,usage){
  return key instanceof CryptoKey&&key.type==='secret'&&key.extractable===false&&
    key.algorithm.name==='AES-GCM'&&key.algorithm.length===256&&key.usages.includes(usage);
}
const aad=(c,revision)=>enc.encode(canonical([domain,c.owner,c.binding,c.operationId,revision]));
const timestamp=x=>{
  if(typeof x!=='string'||!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/.test(x))return false;
  const d=new Date(x);return Number.isFinite(d.getTime())&&d.toISOString()===x;
};
function reading(x){
  require(keys(x,['uuid','originalValue','unit','provenance','recordedAt'])&&str(x.uuid,uuid)&&
    typeof x.originalValue==='number'&&Number.isFinite(x.originalValue)&&x.originalValue>0&&
    ['mg/dL','mmol/L'].includes(x.unit)&&x.provenance==='userEntered'&&timestamp(x.recordedAt)&&
    Number.isFinite(x.originalValue*(x.unit==='mmol/L'?18.01559:1)));
  return {uuid:x.uuid,originalValue:x.originalValue,unit:x.unit,provenance:x.provenance,recordedAt:x.recordedAt};
}
function command(x){
  require(x&&['insert','edit','delete'].includes(x.kind)&&str(x.id,uuid)&&str(x.uuid,uuid));
  if(x.kind==='delete'){
    require(keys(x,['kind','id','uuid']));
    return {kind:x.kind,id:x.id,uuid:x.uuid};
  }
  require(keys(x,['kind','id','uuid','reading']));
  const row=reading(x.reading);require(row.uuid===x.uuid);
  return {kind:x.kind,id:x.id,uuid:x.uuid,reading:row};
}
function snapshot(s){
  require(keys(s,['version','revision','rows','operations'])&&s.version===1&&version(s.revision)&&
    Array.isArray(s.rows)&&s.rows.length<=maxRows&&Array.isArray(s.operations)&&
    s.operations.length<=maxOps&&s.revision===s.operations.length+1);
  const rows=s.rows.map(reading);
  require(new Set(rows.map(r=>r.uuid)).size===rows.length);
  const operations=s.operations.map(op=>{
    require(keys(op,['id','digest','uuid','kind'])&&str(op.id,uuid)&&str(op.uuid,uuid)&&
      str(op.digest,hex)&&['insert','edit','delete'].includes(op.kind));
    return {id:op.id,digest:op.digest,uuid:op.uuid,kind:op.kind};
  });
  require(new Set(operations.map(o=>o.id)).size===operations.length);
  // Reconstruct existence from the operation ledger. Tombstones prohibit
  // accidental resurrection using an old UUID after a deletion.
  const live=new Set(),ever=new Set();
  for(const op of operations){
    if(op.kind==='insert'){require(!ever.has(op.uuid));ever.add(op.uuid);live.add(op.uuid);}
    else{
      require(live.has(op.uuid));
      if(op.kind==='delete')live.delete(op.uuid);
    }
  }
  require(rows.length===live.size&&rows.every(r=>live.has(r.uuid)));
  return {version:1,revision:s.revision,rows,operations};
}
// Portable backup of the existing journal format. The independently resolved
// native owner is mandatory. Parsing a backup is not authority to restore it;
// no storage write, admission, recovery of PRF keys or anti-rollback claim.
const backupDomain='IAMINA-D1-JOURNAL-BACKUP-V1';
const backupScope=owner=>{
  require(own(owner));
  return 'amina_vault_v1_native_'+owner;
};
export async function sealJournalBackup(s,secret,owner){
  let plain;
  try{
    const scope=backupScope(owner);
    plain=enc.encode(canonical([backupDomain,owner,snapshot(s)]));
    require(plain.length<=maxBytes);
    return await sealArchive(plain,secret,scope);
  }catch(_){throw fail();}
  finally{plain?.fill(0);}
}
export async function openJournalBackup(archive,secret,owner){
  let plain;
  try{
    const scope=backupScope(owner);
    // The archive header+tag has 52 bytes. Apply the smaller journal limit
    // before PBKDF or allocation.
    require(archive instanceof Uint8Array&&archive.length>52&&archive.length<=maxBytes+52);
    plain=await openArchive(archive,secret,scope);
    const text=dec.decode(plain),value=JSON.parse(text);
    require(Array.isArray(value)&&value.length===3&&value[0]===backupDomain&&value[1]===owner);
    const s=snapshot(value[2]);
    require(canonical([backupDomain,owner,s])===text);
    return s;
  }catch(_){throw fail();}
  finally{plain?.fill(0);}
}
// Recovery preflight ONLY. The checkpoint must already have been authenticated
// by an independent, freshness-qualified authority. This primitive neither
// authenticates that authority nor permits any durable write or admission.
// A checkpoint stored alongside an archive is not an anti-rollback anchor.
export async function verifyJournalBackupCheckpoint(archive,secret,owner,checkpoint){
  let bytes;
  try{
    require(own(owner)&&keys(checkpoint,['version','owner','revision','archiveSha256'])&&
      checkpoint.version===1&&checkpoint.owner===owner&&version(checkpoint.revision)&&
      str(checkpoint.archiveSha256,hex));
    const expected={revision:checkpoint.revision,sha:checkpoint.archiveSha256};
    require(archive instanceof Uint8Array&&archive.length>52&&archive.length<=maxBytes+52);
    // Copy before any await, so hash verification and decryption see the same bytes.
    bytes=new Uint8Array(archive);
    const actual=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),
      x=>x.toString(16).padStart(2,'0')).join('');
    require(actual===expected.sha);
    const result=await openJournalBackup(bytes,secret,owner);
    require(result.revision===expected.revision);
    return result;
  }catch(_){throw fail();}
  finally{bytes?.fill(0);}
}
// A pure recovery plan, not an admission or storage API. The caller must
// independently authenticate the checkpoint and current durable snapshot,
// then recheck the exact current record and active lease in the commit CAS.
// This does not authorize first provisioning or restoration into a blank vault.
export async function planJournalRecovery(current,archive,secret,owner,checkpoint){
  try{
    const prior=snapshot(current);
    const next=await verifyJournalBackupCheckpoint(archive,secret,owner,checkpoint);
    require(next.revision>=prior.revision);
    require(prior.operations.every((op,i)=>canonical(op)===canonical(next.operations[i])));
    if(next.revision===prior.revision){
      require(canonical(prior)===canonical(next));
      return {kind:'unchanged',baseRevision:prior.revision,snapshot:next};
    }
    const tail=next.operations.slice(prior.operations.length);
    const changed=new Set(tail.map(op=>op.uuid));
    const rows=new Map(next.rows.map(row=>[row.uuid,row]));
    // Unchanged historical rows must retain exactly their original data.
    require(prior.rows.every(row=>changed.has(row.uuid)||
      canonical(rows.get(row.uuid))===canonical(row)));
    // Each surviving row must match its last operation digest, including
    // a newly imported row or edit. Tombstone digests are also verifiable.
    const last=new Map(next.operations.map(op=>[op.uuid,op]));
    const digest=async op=>Array.from(new Uint8Array(
      await crypto.subtle.digest('SHA-256',enc.encode(canonical(op)))),
      x=>x.toString(16).padStart(2,'0')).join('');
    for(const row of next.rows){
      const op=last.get(row.uuid);
      require(op&&op.kind!=='delete'&&await digest({
        kind:op.kind,id:op.id,uuid:op.uuid,reading:row})===op.digest);
    }
    for(const op of tail.filter(op=>op.kind==='delete')){
      require(await digest({kind:op.kind,id:op.id,uuid:op.uuid})===op.digest);
    }
    return {kind:'advance',baseRevision:prior.revision,snapshot:next};
  }catch(_){throw fail();}
}
export function emptyJournalSnapshot(){
  return {version:1,revision:1,rows:[],operations:[]};
}
export async function applyJournalOperation(prior,request){
  try{
    const s=snapshot(prior),op=command(request);
    const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',enc.encode(canonical(op)))),
      x=>x.toString(16).padStart(2,'0')).join('');
    const previous=s.operations.find(x=>x.id===op.id);
    if(previous){require(previous.digest===digest);return {snapshot:s,replay:true};}
    require(s.operations.length<maxOps&&s.revision<0xffffffff);
    const i=s.rows.findIndex(r=>r.uuid===op.uuid);
    if(op.kind==='insert'){
      require(i===-1&&s.rows.length<maxRows&&!s.operations.some(x=>x.uuid===op.uuid));
      s.rows.push(op.reading);
    }else{
      require(i>=0);
      if(op.kind==='edit')s.rows[i]=op.reading;
      else s.rows.splice(i,1);
    }
    s.operations.push({id:op.id,digest,uuid:op.uuid,kind:op.kind});
    s.revision++;
    return {snapshot:snapshot(s),replay:false};
  }catch(_){throw fail();}
}
export async function sealJournalSnapshot(key,c,s){
  let plain;
  try{
    c=context(c);s=snapshot(s);require(keyValid(key,'encrypt'));
    plain=enc.encode(canonical(s));require(plain.length<=maxBytes);
    const iv=crypto.getRandomValues(new Uint8Array(12));
    const cipher=new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv,
      additionalData:aad(c,s.revision),tagLength:128},key,plain));
    return {version:1,owner:c.owner,binding:c.binding,operationId:c.operationId,
      revision:s.revision,iv,cipher};
  }catch(_){throw fail();}
  finally{plain?.fill(0);}
}
export async function openJournalSnapshot(key,c,record){
  let plain;
  try{
    c=context(c);require(keyValid(key,'decrypt')&&
      keys(record,['version','owner','binding','operationId','revision','iv','cipher'])&&
      record.version===1&&record.owner===c.owner&&record.binding===c.binding&&
      record.operationId===c.operationId&&version(record.revision)&&
      record.iv instanceof Uint8Array&&record.iv.length===12&&
      record.cipher instanceof Uint8Array&&record.cipher.length>16&&record.cipher.length<=maxBytes+16);
    const revision=record.revision,iv=record.iv.slice(),cipher=record.cipher.slice();
    plain=new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM',iv,
      additionalData:aad(c,revision),tagLength:128},key,cipher));
    const text=dec.decode(plain),s=snapshot(JSON.parse(text));
    require(s.revision===revision&&canonical(s)===text);
    return s;
  }catch(_){throw fail();}
  finally{plain?.fill(0);}
}
