// D1 product journal snapshot codec. Internal cryptographic primitive only.
// No authorization, key generation, persistence, migration, sync, or UI.
// The trusted future lease coordinator owns the key, provenance and durable CAS.
// Deliberately different from the read-only physical laboratory record format.
import {sealArchive,openArchive} from './d1_archive_candidate.mjs';
import {normalizeJournalBusinessPayloadV1} from './d1_journal_business_payload_v1.mjs';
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
function snapshotV1(s){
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
// V2 is only the authenticated *inner* snapshot. The record/AAD, lifecycle,
// owner binding, revision, encryption and transaction remain unchanged.
const formatPartial='d1-reading-v1';
const formatComplete='journal-complete-v1';
function versionedRowUuid(r){
  return r.format===formatPartial?r.reading.uuid:r.payload.metadata.clientUuid;
}
function snapshotV2(s){
  require(keys(s,['version','revision','rows','operations'])&&s.version===2&&
    version(s.revision)&&Array.isArray(s.rows)&&s.rows.length<=maxRows&&
    Array.isArray(s.operations)&&s.operations.length<=maxOps&&
    s.revision===s.operations.length+1);
  const rows=s.rows.map(r=>{
    if(keys(r,['format','reading'])&&r.format===formatPartial){
      return {format:formatPartial,reading:reading(r.reading)};
    }
    require(keys(r,['format','payload'])&&r.format===formatComplete);
    // All V2 complete rows are created by the explicit creation operation.
    return {format:formatComplete,payload:normalizeJournalBusinessPayloadV1(r.payload,{newEntry:true})};
  });
  require(new Set(rows.map(versionedRowUuid)).size===rows.length);
  const operations=s.operations.map(op=>{
    require(keys(op,['id','digest','uuid','kind'])&&str(op.id,uuid)&&str(op.uuid,uuid)&&
      str(op.digest,hex)&&['insert','edit','delete','insertComplete'].includes(op.kind));
    return {id:op.id,digest:op.digest,uuid:op.uuid,kind:op.kind};
  });
  require(new Set(operations.map(o=>o.id)).size===operations.length);
  const live=new Map(),ever=new Set();
  let sawComplete=false;
  for(const op of operations){
    if(op.kind==='insertComplete')sawComplete=true;
    else require(!sawComplete);
    if(op.kind==='insert'||op.kind==='insertComplete'){
      require(!ever.has(op.uuid));
      ever.add(op.uuid);
      live.set(op.uuid,op.kind==='insert'?formatPartial:formatComplete);
    }else{
      require(live.get(op.uuid)===formatPartial);
      if(op.kind==='delete')live.delete(op.uuid);
    }
  }
  require(sawComplete&&rows.length===live.size&&
    rows.every(r=>live.get(versionedRowUuid(r))===r.format));
  return {version:2,revision:s.revision,rows,operations};
}
function snapshot(s){
  if(s?.version===1)return snapshotV1(s);
  if(s?.version===2)return snapshotV2(s);
  throw fail();
}

// R6-PROFILE-CODEC-V3 source candidate only. No dispatch change: the
// existing seal/open/operations still accept V1/V2 only. This is a pure
// shape contract for a future single-vault transaction, not a producer.
function profileObservationTime(value){
  if(value===null)return null;
  require(keys(value,['epochMicros','isUtc'])&&
    typeof value.epochMicros==='string'&&value.epochMicros.length<=17&&
    /^-?(0|[1-9][0-9]*)$/.test(value.epochMicros)&&value.epochMicros!=='-0'&&
    typeof value.isUtc==='boolean');
  const micros=BigInt(value.epochMicros);
  require(micros>=-9007199254740991n&&micros<=9007199254740991n);
  return {epochMicros:value.epochMicros,isUtc:value.isUtc};
}
function storedProfileObservation(value){
  if(keys(value,['state'])&&value.state==='absent')return {state:'absent'};
  require(keys(value,['state','recordedDisplayUnit','recordedAiConsentAt'])&&
    value.state==='present'&&['mg/dL','mmol/L'].includes(value.recordedDisplayUnit));
  // Display preference, never evidence for the unit of a journal reading.
  return {state:'present',recordedDisplayUnit:value.recordedDisplayUnit,
    recordedAiConsentAt:profileObservationTime(value.recordedAiConsentAt)};
}
function storedConsentNoticeObservation(value){
  // Initial local notice not yet observed is distinct from an established
  // absence and from a failed/unavailable read. Never a consent grant.
  if(keys(value,['state'])&&['unobserved','absent','withdrawalPending'].includes(value.state))
    return {state:value.state};
  require(keys(value,['state','recordedClaim'])&&value.state==='observed');
  const claim=value.recordedClaim;
  require(keys(claim,['version','noticeHash','locale'])&&
    typeof claim.version==='string'&&claim.version.length<=32&&
    /^\d{4}-\d\d-\d\d\.\d+$/.test(claim.version)&&str(claim.noticeHash,hex)&&
    ['fr','en','ar','ar-MA'].includes(claim.locale));
  // Shape only. No proof verification, no current-version assertion,
  // no consent/egress permission, and no receipt-based authorization.
  return {state:'observed',recordedClaim:{version:claim.version,
    noticeHash:claim.noticeHash,locale:claim.locale}};
}
export function normalizeProfileObservationSnapshotV3(value){
  try{
    require(keys(value,['version','revision','journal','observationRevision',
      'profileObservation','consentNoticeObservation'])&&value.version===3&&
      version(value.revision)&&version(value.observationRevision));
    // Reuse the original exact V1/V2 journal validation. Its own revision
    // remains bound to operations and all rows/UUIDs/tombstones unchanged.
    const journal=snapshot(value.journal);
    require(canonical(journal)===canonical(value.journal)&&
      value.revision===journal.revision+value.observationRevision);
    const out={version:3,revision:value.revision,journal,
      observationRevision:value.observationRevision,
      profileObservation:storedProfileObservation(value.profileObservation),
      consentNoticeObservation:storedConsentNoticeObservation(value.consentNoticeObservation)};
    require(enc.encode(canonical(out)).length<=maxBytes);
    return out;
  }catch(_){throw fail();}
}
// Old snapshots have no profile/notice observations. They must never imply a
// proven absence or a fresh profile. Corrupt/unsupported input throws; a
// read failure must not be persisted as absence. Pure metadata projection.
export function projectProfileObservationsCandidate(value){
  try{
    if(value?.version===3){
      const normalized=normalizeProfileObservationSnapshotV3(value);
      return {profile:normalized.profileObservation,notice:normalized.consentNoticeObservation};
    }
    const legacy=snapshot(value);
    const text=canonical(legacy);
    require(text===canonical(value)&&enc.encode(text).length<=maxBytes);
    return {profile:{state:'unavailable'},notice:{state:'unavailable'}};
  }catch(_){throw fail();}
}

// R6 first-use profile record, pure candidate alongside the V3b observation
// shape. Both are unmounted. No change to the existing V1/V2 dispatcher,
// lease, encryption, consent authority, transaction or recovery.
const firstUseCountries=new Set('AW AF AO AI AX AL AD AE AR AM AS AQ TF AG AU AT AZ BI BE BJ BQ BF BD BG BH BS BA BL BY BZ BM BO BR BB BN BT BV BW CF CA CC CH CL CN CI CM CD CG CK CO KM CV CR CU CW CX KY CY CZ DE DJ DM DK DO DZ EC EG ER EH ES EE ET FI FJ FK FR FO FM GA GB GE GG GH GI GN GP GM GW GQ GR GD GL GT GF GU GY HK HM HN HR HT HU ID IM IN IO IE IR IQ IS IL IT JM JE JO JP KZ KE KG KH KI KN KR KW LA LB LR LY LC LI LK LS LT LU LV MO MF MA MC MD MG MV MX MH MK ML MT MM ME MN MP MZ MR MS MQ MU MW MY YT NA NC NE NF NG NI NU NL NO NP NR NZ OM PK PA PN PE PH PW PG PL PR KP PT PY PS PF QA RE RO RU RW SA SD SN SG GS SH SJ SB SL SV SM SO PM RS SS ST SR SK SI SE SZ SX SC SY TC TD TG TH TJ TK TM TL TO TT TN TR TV TW TZ UG UA UM UY US UZ VA VC VE VG VI VN VU WF WS YE ZA ZM ZW'.split(' '));
const firstUseDiabetesChoices=new Set(['type1','type2','gestational','pre','other','unknown']);
const firstUseTreatmentStates=new Set(['not_answered','unsure','declared','none_declared']);
const firstUseTreatmentCodes=new Set(['lifestyle','oral_meds','insulin','other']);

function storedFirstUseTreatmentDeclaration(value){
  if(value===null)return null; // untouched, not an explicit none/not_answered
  require(keys(value,['version','state','codes'])&&value.version===1&&
    firstUseTreatmentStates.has(value.state)&&Array.isArray(value.codes)&&
    value.codes.length<=firstUseTreatmentCodes.size&&
    [...value.codes].every(code=>firstUseTreatmentCodes.has(code))&&
    new Set(value.codes).size===value.codes.length&&
    (value.state==='declared')===(value.codes.length>0));
  return {version:1,state:value.state,codes:[...value.codes]};
}
function storedFirstUseProfileRecord(value){
  if(keys(value,['state'])&&value.state==='absent')return {state:'absent'};
  require(keys(value,['state','version','profile','experience','treatmentDeclaration'])&&
    value.state==='present'&&value.version===1);
  const p=value.profile,e=value.experience;
  require(keys(p,['preferredLanguage','updatedAt','diabetesType','legacyTreatment','unitPreference'])&&
    ['fr','en','ar'].includes(p.preferredLanguage)&&p.updatedAt!==null&&
    (p.diabetesType===null||firstUseDiabetesChoices.has(p.diabetesType))&&
    p.legacyTreatment===null&&['mg/dL','mmol/L'].includes(p.unitPreference));
  require(keys(e,['countryCode','tone'])&&firstUseCountries.has(e.countryCode)&&e.tone==='neutral');
  return {state:'present',version:1,profile:{
    preferredLanguage:p.preferredLanguage,updatedAt:profileObservationTime(p.updatedAt),
    diabetesType:p.diabetesType,legacyTreatment:null,unitPreference:p.unitPreference},
    experience:{countryCode:e.countryCode,tone:e.tone},
    treatmentDeclaration:storedFirstUseTreatmentDeclaration(value.treatmentDeclaration)};
}
// Extend the exact V3b core only when an explicit first-use record is
// provided. This does not synthesize an existing/full profile from a
// V1/V2 journal or an observation-only V3 core, nor grant consent.
export function normalizeFirstUseProfileSnapshotV3(value){
  try{
    require(keys(value,['version','revision','journal','observationRevision',
      'profileObservation','consentNoticeObservation','firstUseProfileRecord']));
    const core=normalizeProfileObservationSnapshotV3({
      version:value.version,revision:value.revision,journal:value.journal,
      observationRevision:value.observationRevision,
      profileObservation:value.profileObservation,
      consentNoticeObservation:value.consentNoticeObservation});
    const record=storedFirstUseProfileRecord(value.firstUseProfileRecord);
    require(record.state===core.profileObservation.state&&
      (record.state==='absent'||record.profile.unitPreference===core.profileObservation.recordedDisplayUnit));
    const out={...core,firstUseProfileRecord:record};
    require(enc.encode(canonical(out)).length<=maxBytes);
    return out;
  }catch(_){throw fail();}
}
// Pure shape projection, caller must already have a genuinely authenticated
// snapshot; not a transport or authority. Unsupported/corrupt input refuses.
// Missing full record in the older shapes cannot imply an absent full profile.
export function projectFirstUseProfileRecordCandidate(value){
  try{
    if(value?.version===3&&Object.hasOwn(value,'firstUseProfileRecord')){
      const normalized=normalizeFirstUseProfileSnapshotV3(value);
      require(canonical(normalized)===canonical(value));
      return normalized.firstUseProfileRecord;
    }
    if(value?.version===3){
      const normalized=normalizeProfileObservationSnapshotV3(value);
      require(canonical(normalized)===canonical(value));
    }else{
      projectProfileObservationsCandidate(value); // exact V1/V2 checks, no migration
    }
    return {state:'unavailable'};
  }catch(_){throw fail();}
}

// Pure candidate for the future private, admitted V3 transaction. No
// persistence, dispatch, authorization, receipt or owner arguments. The
// caller must independently establish provenance and current durable fence.
function exactFullProfileSnapshotCandidate(prior){
  const current=normalizeFirstUseProfileSnapshotV3(prior);
  require(canonical(current)===canonical(prior));
  return current;
}
// First-use write proposal only, no automatic upgrade of V1/V2 or the
// observation-only V3 shape. A present/unavailable profile is never a fresh
// profile. The stable operation ID is shape-checked, not a commit receipt;
// this one-time reducer does not claim replay acknowledgement.
export function prepareFirstUseProfileWriteCandidate(prior,request){
  try{
    const current=exactFullProfileSnapshotCandidate(prior);
    require(current.firstUseProfileRecord.state==='absent'&&
      current.profileObservation.state==='absent'&&
      keys(request,['kind','id','record'])&&request.kind==='createFirstUseProfile'&&str(request.id,uuid));
    const record=storedFirstUseProfileRecord(request.record);
    require(record.state==='present'&&canonical(record)===canonical(request.record));
    // The actual onboarding creates the profile without an AI consent
    // timestamp. Do not invent one or infer consent from a separate notice.
    const next=normalizeFirstUseProfileSnapshotV3({...current,
      revision:current.revision+1,observationRevision:current.observationRevision+1,
      profileObservation:{state:'present',recordedDisplayUnit:record.profile.unitPreference,
        recordedAiConsentAt:null},
      firstUseProfileRecord:record});
    require(canonical(next.journal)===canonical(current.journal)&&
      canonical(next.consentNoticeObservation)===canonical(current.consentNoticeObservation));
    return {snapshot:next,operationId:request.id,status:'prepared'};
  }catch(_){throw fail();}
}
// Ordinary existing journal creation in a FULL V3 shape, prepared only.
// Existing V1/V2 journal rules, idempotent duplicate semantics and ledger
// remain authoritative for the pure nested transformation. No profile change.
export async function prepareCompleteJournalWriteInFullProfileV3(prior,request){
  try{
    const current=exactFullProfileSnapshotCandidate(prior);
    const result=await createCompleteJournalOperation(current.journal,request);
    if(result.status==='duplicateEquivalent'||result.status==='duplicateConflict'){
      require(canonical(result.snapshot)===canonical(current.journal));
      return {snapshot:current,status:result.status};
    }
    require(result.status==='created'&&result.snapshot.revision===current.journal.revision+1);
    const next=normalizeFirstUseProfileSnapshotV3({...current,
      revision:current.revision+1,journal:result.snapshot});
    require(next.observationRevision===current.observationRevision&&
      canonical(next.profileObservation)===canonical(current.profileObservation)&&
      canonical(next.consentNoticeObservation)===canonical(current.consentNoticeObservation)&&
      canonical(next.firstUseProfileRecord)===canonical(current.firstUseProfileRecord));
    return {snapshot:next,status:'created'};
  }catch(_){throw fail();}
}

/// Business-only transformation of the previously authenticated snapshot.
/// No admission, key acquisition, storage write or claim of durable commit.
/// Caller supplies existing operation ID and stable client UUID explicitly.
/// It must seal+commit under the real guarded transaction before reporting
/// creation to the session. Duplicate never means new durable creation.
export async function createCompleteJournalOperation(prior,request){
  try{
    const old=snapshot(prior);
    require(keys(request,['kind','id','uuid','payload'])&&
      request.kind==='insertComplete'&&str(request.id,uuid)&&str(request.uuid,uuid));
    const payload=normalizeJournalBusinessPayloadV1(request.payload,{newEntry:true});
    require(payload.metadata.clientUuid===request.uuid);
    const op={kind:'insertComplete',id:request.id,uuid:request.uuid,payload};
    const digest=Array.from(new Uint8Array(await crypto.subtle.digest(
      'SHA-256',enc.encode(canonical(op)))),x=>x.toString(16).padStart(2,'0')).join('');
    const previous=old.operations.find(x=>x.id===op.id);
    const existing=old.rows.find(r=>(old.version===1?r.uuid:versionedRowUuid(r))===op.uuid);
    const equivalent=existing!==undefined&&old.version===2&&
      existing.format===formatComplete&&canonical(existing.payload)===canonical(payload);
    if(previous){
      require(previous.digest===digest&&previous.kind==='insertComplete'&&
        previous.uuid===op.uuid&&equivalent);
      return {snapshot:old,status:'duplicateEquivalent'};
    }
    if(existing!==undefined){
      return {snapshot:old,status:equivalent?'duplicateEquivalent':'duplicateConflict'};
    }
    // Preserve the V1 tombstone contract; never resurrect a deleted UUID.
    require(!old.operations.some(x=>x.uuid===op.uuid)&&old.operations.length<maxOps&&
      old.revision<0xffffffff&&old.rows.length<maxRows);
    const rows=old.version===1?
      old.rows.map(reading=>({format:formatPartial,reading})):old.rows;
    const next=snapshotV2({version:2,revision:old.revision+1,
      rows:[...rows,{format:formatComplete,payload}],
      operations:[...old.operations,{id:op.id,digest,uuid:op.uuid,kind:op.kind}]});
    require(enc.encode(canonical(next)).length<=maxBytes);
    return {snapshot:next,status:'created'};
  }catch(_){throw fail();}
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
    plain=enc.encode(canonical([backupDomain,owner,snapshotV1(s)]));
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
    const s=snapshotV1(value[2]);
    require(canonical([backupDomain,owner,s])===text);
    return s;
  }catch(_){throw fail();}
  finally{plain?.fill(0);}
}
// Pure initial shape: no owner, authority, storage access or migration.
// Only the existing private native first-consumption path may use this
// factory for a genuinely NEW local D1 vault under its strict add guard.
// The local profile has not been created. Consent has not been observed;
// neither state says anything about historical/remote data or permission.
export function emptyNativeInitialFullProfileSnapshot(){
  return normalizeFirstUseProfileSnapshotV3({
    version:3,revision:2,journal:emptyJournalSnapshot(),observationRevision:1,
    profileObservation:{state:'absent'},
    consentNoticeObservation:{state:'unobserved'},
    firstUseProfileRecord:{state:'absent'},
  });
}
export function emptyJournalSnapshot(){
  return {version:1,revision:1,rows:[],operations:[]};
}
export async function applyJournalOperation(prior,request){
  try{
    const s=snapshotV1(prior),op=command(request);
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
    return {snapshot:snapshotV1(s),replay:false};
  }catch(_){throw fail();}
}
// Runtime record shape dispatch only. V1/V2 normalization stays exact.
// Full V3 must be explicit and canonical; observation-only V3 is refused.
// Caller still owns the existing same-owner key, lifecycle and durable CAS.
function durableJournalSnapshot(value){
  if(value?.version===3){
    const full=normalizeFirstUseProfileSnapshotV3(value);
    require(canonical(full)===canonical(value));
    return full;
  }
  return snapshot(value);
}
// Routing projection only, after authenticated open by the same lease.
// Full profile data, owner, timestamp, treatment and notice claim stay sealed.
// A notice state is an observation, never consent or processing authority.
export function projectFirstUseRoutingObservationCandidate(value){
  try{
    const current=durableJournalSnapshot(value);
    const text=canonical(current);
    require(text===canonical(value)&&enc.encode(text).length<=maxBytes);
    if(current.version!==3){
      return {profile:{state:'unavailable'},noticeState:'unavailable'};
    }
    const record=current.firstUseProfileRecord;
    const profile=record.state==='absent'?{state:'absent'}:{
      state:'present',
      preferredLanguage:record.profile.preferredLanguage,
      countryCode:record.experience.countryCode,
      recordedDisplayUnit:record.profile.unitPreference,
    };
    return {profile,noticeState:current.consentNoticeObservation.state};
  }catch(_){throw fail();}
}

export async function sealJournalSnapshot(key,c,s){
  let plain;
  try{
    c=context(c);s=durableJournalSnapshot(s);require(keyValid(key,'encrypt'));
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
    const text=dec.decode(plain),s=durableJournalSnapshot(JSON.parse(text));
    require(s.revision===revision&&canonical(s)===text);
    return s;
  }catch(_){throw fail();}
  finally{plain?.fill(0);}
}
