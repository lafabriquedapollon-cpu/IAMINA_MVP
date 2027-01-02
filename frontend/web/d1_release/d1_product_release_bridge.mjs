// Real release bridge, not an install script or a qualification authority.
// The caller must be the private native product host. No fixture, grant,
// namespace choice, raw key export, fallback or arbitrary mutation API.
import {acquireNativeProductPrf,eraseBTerminalCounter} from './d1_product_prf_native.mjs';

// Source-only R2 gate. Never broaden with an env, query or UI flag.
const R2_LOCAL_TERMINAL_APPROVED=true;
import {createAdmissionStore,D1_TERMINAL_WITNESS_STORE_BUILD} from './d1_admission_store.mjs';
import {emptyNativeInitialFullProfileSnapshot,sealJournalSnapshot,openJournalSnapshot,
  createCompleteJournalOperation,prepareCompleteJournalWriteInFullProfileV3,
  prepareFirstUseProfileWriteCandidate,projectFirstUseRoutingObservationCandidate} from './d1_patient_journal_codec.mjs';

const DB='iamina-d1-admission-product-journal-v1';
const fail=()=>new Error('D1_PRODUCT_JOURNAL_REFUSED');
class RetirementUnconfirmed extends Error {}
const require=x=>{if(!x)throw fail();};
const keys=(x,k)=>x!==null&&typeof x==='object'&&!Array.isArray(x)&&
  Object.keys(x).length===k.length&&k.every(v=>Object.hasOwn(x,v));
const hex=x=>typeof x==='string'&&x.length===64&&/^[0-9a-f]{64}$/.test(x);
const pos=x=>Number.isSafeInteger(x)&&x>0;
const uint=x=>Number.isSafeInteger(x)&&x>=0;
const equal=(a,b)=>a instanceof Uint8Array&&b instanceof Uint8Array&&
  a.length===b.length&&a.every((v,i)=>v===b[i]);
const validRecord=r=>keys(r,['version','owner','binding','operationId','revision','iv','cipher'])&&
  r.version===1&&pos(r.owner)&&typeof r.binding==='string'&&hex(r.operationId)&&pos(r.revision)&&
  r.iv instanceof Uint8Array&&r.iv.length===12&&r.cipher instanceof Uint8Array&&
  r.cipher.length>16&&r.cipher.length<=4*1024*1024+16;
const sameRecord=(a,b)=>validRecord(a)&&validRecord(b)&&
  ['version','owner','binding','operationId','revision'].every(k=>a[k]===b[k])&&
  equal(a.iv,b.iv)&&equal(a.cipher,b.cipher);
const ordinaryFence=f=>keys(f,['owner','operationId','binding','leaseId','serial',
    'active','revision','acquisitionId','epoch','generation'])&&
  pos(f.owner)&&hex(f.operationId)&&typeof f.binding==='string'&&hex(f.leaseId)&&pos(f.serial)&&
  typeof f.active==='boolean'&&pos(f.revision)&&hex(f.acquisitionId)&&uint(f.epoch)&&pos(f.generation);
const terminalFence=f=>keys(f,['version','serial','active','retired'])&&
  f.version===1&&pos(f.serial)&&f.active===false&&f.retired===true;
const validFence=f=>f===undefined||ordinaryFence(f)||(R2_LOCAL_TERMINAL_APPROVED&&terminalFence(f));
const sameFence=(a,b)=>a&&b&&validFence(a)&&validFence(b)&&Object.keys(b).every(k=>a[k]===b[k]);
const matching=(m,c)=>keys(m,['version','owner','binding','operationId','wrapped'])&&m.version===1&&
  ['owner','binding','operationId'].every(k=>m[k]===c[k])&&m.wrapped instanceof Uint8Array&&m.wrapped.length===40;
const sameLifecycle=(a,b,c)=>matching(a,c)&&matching(b,c)&&equal(a.wrapped,b.wrapped);
const inspect=(c,r,m)=>require(matching(m,c)&&validRecord(r)&&r.owner===c.owner&&
  r.binding===c.binding&&r.operationId===c.operationId);
const validWrappingKey=k=>k instanceof CryptoKey&&k.type==='secret'&&!k.extractable&&
  k.algorithm.name==='AES-KW'&&k.algorithm.length===256&&k.usages.includes('wrapKey')&&k.usages.includes('unwrapKey');
const unwrap=(wrappingKey,wrapped)=>crypto.subtle.unwrapKey('raw',wrapped,wrappingKey,'AES-KW',
  {name:'AES-GCM',length:256},false,['encrypt','decrypt']);
const randomHex=()=>Array.from(crypto.getRandomValues(new Uint8Array(32)),
  x=>x.toString(16).padStart(2,'0')).join('');
const visible=()=>document.visibilityState==='visible';
const check=fn=>require(typeof fn==='function'&&fn()===true);
const bound=e=>Object.freeze({owner:e.owner,binding:e.binding,operationId:e.operationId});

// Pure projection of an already validated snapshot; not a storage or auth API.
// Keep filtering at the producer and create only the approved measure fields.
export function projectValidatedJournalMeasuresV1(s,query){
  require(keys(query,['days','nowMicros'])&&[0,7,30].includes(query.days)&&
    !Object.is(query.days,-0)&&
    typeof query.nowMicros==='string'&&query.nowMicros.length<=17&&
    /^-?(0|[1-9][0-9]*)$/.test(query.nowMicros)&&query.nowMicros!=='-0');
  const now=BigInt(query.nowMicros);
  require(now>=-9007199254740991n&&now<=9007199254740991n);
  const lower=now-BigInt(query.days)*86400000000n;
  require((s.version===1||s.version===2)&&Array.isArray(s.rows)&&s.rows.length<=2048);
  const results=[];
  for(const row of s.rows){
    const partial=s.version===1||row.format==='d1-reading-v1';
    if(partial){
      const r=s.version===1?row:row.reading, at=BigInt(Date.parse(r.recordedAt))*1000n;
      if(query.days!==0&&(at<lower||at>now))continue;
      results.push({clientUuid:r.uuid,format:'d1-reading-v1',
        effectiveAt:r.recordedAt,originalValue:r.originalValue,
        unit:r.unit,provenance:r.provenance});
    }else{
      require(row.format==='journal-complete-v1');
      const p=row.payload, instant=p.metadata.loggedAt??p.metadata.createdAt;
      const at=BigInt(instant.epochMicros);
      if(query.days!==0&&(at<lower||at>now))continue;
      results.push({clientUuid:p.metadata.clientUuid,format:'journal-complete-v1',
        effectiveAt:{epochMicros:instant.epochMicros,isUtc:instant.isUtc},
        originalValue:p.evidence.originalRawValue,
        unit:p.evidence.originalUnit,provenance:p.evidence.provenance});
    }
  }
  require(results.length<=2048);
  return results;
}

export function createProductReleaseBridge({takeNativeContext,registerTerminalLocalErase,registerTerminalDevice,takeTerminalLocalIntent}){
  require(isSecureContext===true&&location.protocol==='https:'&&window.top===window&&
    typeof takeNativeContext==='function');
  const store=createAdmissionStore(DB);
  const entries=new WeakMap(),retiredEntries=new WeakMap(),leases=new WeakMap(),liveTokens=new Set();
  const isLive=t=>{
    const e=entries.get(t);
    try{return !!e&&e.alive&&visible()&&e.isCurrent()===true;}
    catch(_){return false;}
  };
  async function initialize(entry,pending){
    const c=bound(entry);
    pending();require(validWrappingKey(entry.wrappingKey));
    let temp=await crypto.subtle.generateKey({name:'AES-GCM',length:256},true,['encrypt','decrypt']);
    pending();
    const wrapped=new Uint8Array(await crypto.subtle.wrapKey('raw',temp,entry.wrappingKey,'AES-KW'));
    temp=null;pending();
    let key=await unwrap(entry.wrappingKey,wrapped);
    pending();
    // The verified one-time native initial path creates a new local record.
    // Its notice is explicitly unobserved, not a claim of remote absence.
    const record=await sealJournalSnapshot(key,c,emptyNativeInitialFullProfileSnapshot());
    key=null;pending();
    // Server initial consumption is already irreversible. Never recreate on
    // refusal, incomplete commit, existing record or missing lifecycle.
    await store.transactionWithLifecycle(c.owner,true,(r,f,db,m)=>{
      pending();require(r===undefined&&m===undefined&&validFence(f));
      db.add(record,'owner:'+c.owner);
      db.add({version:1,...c,wrapped},'lifecycle:'+c.owner);
    });
    pending();
  }
  function dropEntry(token){
    const e=entries.get(token);if(!e)return;
    e.alive=false;e.wrappingKey=null;
    entries.delete(token);liveTokens.delete(token);retiredEntries.set(token,e);
    return e;
  }
  function revoke(token){
    const e=dropEntry(token);
    if(e?.lease){
      // Store the FIRST durable outcome. Attach a rejection observer only to
      // avoid an unhandled promise; waitRevocation/retireLease see this promise.
      e.retirement=e.lease.retire();
      e.retirement.catch(()=>{});
    }
  }
  async function acquire(credentialJson,owner,isPending,acquisitionId){
    let token;
    const pre=()=>{require(visible());check(isPending);};
    try{
      pre();require(pos(owner)&&hex(acquisitionId)&&typeof credentialJson==='string');
      // This callback is supplied only by the private native host. It must
      // consume one explicit login/reauthentication context; no auto fallback.
      const ctx=await takeNativeContext({owner,acquisitionId});
      pre();require(keys(ctx,['owner','epoch','generation','nativeToken','password','initial','isCurrent'])&&
        ctx.owner===owner&&uint(ctx.epoch)&&pos(ctx.generation)&&typeof ctx.isCurrent==='function');
      const pending=()=>{pre();check(ctx.isCurrent);};
      pending();
      const proof=await acquireNativeProductPrf({
        credential:JSON.parse(credentialJson),owner,nativeToken:ctx.nativeToken,
        password:ctx.password,initial:ctx.initial,
        isPending:()=>{try{pending();return true;}catch(_){return false;}},
      });
      pending();
      require(proof.receipt.owner===owner&&validWrappingKey(proof.wrappingKey)&&
        proof.receipt.initialConsumedNow===ctx.initial);
      const e={owner,epoch:ctx.epoch,generation:ctx.generation,acquisitionId,
        binding:proof.binding,operationId:proof.receipt.operationId,
        wrappingKey:proof.wrappingKey,isCurrent:ctx.isCurrent,alive:true,used:false,lease:null,retirement:null};
      // Initial creation occurs only following the exact native initial
      // assertion. There is no public initialize/provision method.
      if(ctx.initial)await initialize(e,pending);
      pending();
      token=Object.freeze(Object.create(null));
      entries.set(token,e);liveTokens.add(token);
      return token;
    }catch(_){if(token)revoke(token);throw fail();}
  }

  async function openLease(token,identityJson,isPending,isSession){
    const e=entries.get(token);
    let handle,lease,settleOpening=()=>{};
    try{
      require(isLive(token)&&e&&!e.used&&validWrappingKey(e.wrappingKey));
      const i=JSON.parse(identityJson);
      require(keys(i,['owner','epoch','generation','acquisitionId'])&&
        ['owner','epoch','generation','acquisitionId'].every(k=>i[k]===e[k]));
      e.used=true;
      const c=bound(e);
      let record,lifecycle,fence,key,retired=false,retirement;
      // Retirement can race the asynchronous fence acquisition. It must wait
      // for that outcome so a just-committed fence cannot escape revocation.
      let settled=false,resolveOpening;
      const openingDone=new Promise(resolve=>{resolveOpening=resolve;});
      settleOpening=()=>{if(!settled){settled=true;resolveOpening();}};
      const pending=()=>{require(!retired&&isLive(token));check(isPending);};
      const active=()=>{require(!retired&&isLive(token));check(isSession);};
      const currentAuthority=()=>{require(!retired&&isLive(token)&&
        (isPending()===true||isSession()===true));};
      const retire=()=>{
        // Local invalidation immediate, no wait for an ongoing read/create.
        retired=true;key=null;
        return retirement??=(async()=>{
          await openingDone;
          if(!fence)return true;
          try{
            // IndexedDB strict readwrite transactions serialize against commit.
            // Match immutable lease identity, never retire a successor; revision
            // may have advanced in a commit racing local invalidation.
            return await store.transactionWithLifecycle(c.owner,true,(_r,f,db,_m)=>{
              require(validFence(f));
              if(f&&['owner','operationId','binding','leaseId','serial','acquisitionId','epoch','generation']
                .every(k=>f[k]===fence[k]))db.put({...f,active:false},'fence');
              return true;
            });
          }catch(_){throw new RetirementUnconfirmed();}
        })();
      };
      const guardedCurrent=async checkAuthority=>{
        checkAuthority();
        const r=await store.transactionWithLifecycle(c.owner,false,(r,f,_db,m)=>{
          checkAuthority();inspect(c,r,m);
          require(sameFence(f,fence)&&f.active&&f.revision===r.revision&&
            sameRecord(r,record)&&sameLifecycle(m,lifecycle,c));return r;
        });
        checkAuthority();return r;
      };
      const current=()=>guardedCurrent(active);
      // Same queue as read/create: no verification against a half-published
      // private revision while a strict commit is in progress.
      const verify=()=>journalRun(async()=>{
        try{await guardedCurrent(currentAuthority);return true;}
        catch(_){return false;}
      });
      // C4 read/create body is private inside this authenticated lease.
      // Source-only body for the real, private, authenticated journal lease.
      // Not a release factory. Never expose the queue, key, owner or store.
      let journalTail = Promise.resolve();
      const journalRun = job => {
        // Serialize both reads and writes; a failed job does not poison the queue.
        const result = journalTail.then(job);
        journalTail = result.catch(() => {});
        return result;
      };
      const journalFailure = async () => {
        // retire() has its existing observable, retryable durable failure semantics.
        // On failure, do not report successful retirement or commit.
        try { await retire(); } catch (_) { throw new RetirementUnconfirmed(); }
        throw fail();
      };
      const readJournalEntry = uuid => journalRun(async () => {
        try {
          require(typeof uuid==='string' &&
            /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(uuid));
          const r=await current(),opened=await openJournalSnapshot(key,c,r);
          const s=opened.version===3?opened.journal:opened;
          const row=s.version===1?s.rows.find(x=>x.uuid===uuid):
            s.rows.find(x=>(x.format==='d1-reading-v1'?x.reading.uuid:x.payload.metadata.clientUuid)===uuid);
          const result=row===undefined?{format:'missing',clientUuid:uuid}:
            (s.version===1||row.format==='d1-reading-v1')
            ?{format:'d1-reading-v1',clientUuid:uuid,reading:structuredClone(s.version===1?row:row.reading)}
            :{format:'journal-complete-v1',clientUuid:uuid,entry:structuredClone(row.payload)};
          require(sameRecord(await current(),r));active();
          return result;
        } catch (_) { return journalFailure(); }
      });
      const readJournalMeasures = query => journalRun(async () => {
        try {
          const r=await current(),opened=await openJournalSnapshot(key,c,r);
          const s=opened.version===3?opened.journal:opened;
          const result=projectValidatedJournalMeasuresV1(s,query);
          require(sameRecord(await current(),r));active();
          return result;
        } catch (_) { return journalFailure(); }
      });
      // One private commit path for the already-admitted journal and future
      // first-use profile producer. Only this path may publish a prepared
      // snapshot; current/fence/lifecycle and uncertain retirement unchanged.
      const commitPreparedSnapshot=async(r,preparedSnapshot)=>{
        const next=await sealJournalSnapshot(key,c,preparedSnapshot);
        active();
        let committedFence;
        await store.transactionWithLifecycle(c.owner,true,(actual,f,db,m)=>{
          active();inspect(c,actual,m);
          require(sameFence(f,fence)&&f.active&&f.revision===actual.revision&&
            sameRecord(actual,r)&&sameLifecycle(m,lifecycle,c)&&next.revision===r.revision+1);
          committedFence={...fence,revision:next.revision};
          db.put(next,'owner:'+c.owner);db.put(committedFence,'fence');
        });
        // Transaction resolves only from oncomplete. Publish private references
        // synchronously only while the session is still current. If it's not,
        // this may have committed; refuse delivery and do not retry.
        active();require(committedFence!==undefined);
        fence=committedFence;record=next;
        return next;
      };
      // Only the routing projection of this already-admitted local record.
      // No owner selector, consent grant, clinical data or new authority.
      const readFirstUseRoutingObservation=()=>journalRun(async()=>{
        try{
          const r=await current(),opened=await openJournalSnapshot(key,c,r);
          const result=projectFirstUseRoutingObservationCandidate(opened);
          require(sameRecord(await current(),r));active();
          return result;
        }catch(_){return journalFailure();}
      });
      const createJournalEntry = request => {
        // Clone synchronously to prevent caller mutation while waiting in the queue.
        let command;
        try { command=structuredClone(request); } catch (_) { return journalRun(journalFailure); }
        return journalRun(async () => {
          try {
            const r=await current(),s=await openJournalSnapshot(key,c,r);
            active();
            const result=s.version===3
              ?await prepareCompleteJournalWriteInFullProfileV3(s,command)
              :await createCompleteJournalOperation(s,command);
            active();
            if(result.status==='duplicateEquivalent'||result.status==='duplicateConflict'){
              require(sameRecord(await current(),r));active();
              return {clientUuid:command.uuid,status:result.status};
            }
            require(result.status==='created');
            const next=await commitPreparedSnapshot(r,result.snapshot);
            require(sameRecord(await current(),next));active();
            return {clientUuid:command.uuid,status:'created'};
          } catch (_) { return journalFailure(); }
        });
      };
      // Owner-scoped first-use operation. The opaque handle and current
      // lease guard remain authority. The typed product producer must supply
      // genuine onboarding input; no receipt or raw owner is a profile grant.
      // The product host has not yet connected its onboarding screen.
      const createFirstUseProfile=request=>{
        let command;
        try { command=structuredClone(request); } catch (_) { return journalRun(journalFailure); }
        return journalRun(async()=>{
          try {
            const r=await current(),s=await openJournalSnapshot(key,c,r);
            active();
            require(s.version===3&&s.firstUseProfileRecord.state==='absent'&&
              s.profileObservation.state==='absent');
            const result=prepareFirstUseProfileWriteCandidate(s,command);
            active();
            require(result.status==='prepared'&&result.operationId===command.id);
            const next=await commitPreparedSnapshot(r,result.snapshot);
            require(sameRecord(await current(),next));active();
            // Profile commit acknowledgement only; never consent or authority.
            return {operationId:command.id,status:'created'};
          } catch (_) { return journalFailure(); }
        });
      };
      const readEvidence=async uuid=>{
        const row=await readJournalEntry(uuid);
        active();
        if(row.format==='missing')return null;
        if(row.format==='d1-reading-v1'){
          const r=row.reading;
          return {uuid:r.uuid,originalValue:r.originalValue,unit:r.unit,provenance:r.provenance};
        }
        require(row.format==='journal-complete-v1');
        const r=row.entry.evidence;
        return {uuid:row.clientUuid,originalValue:r.originalRawValue,unit:r.originalUnit,provenance:r.provenance};
      };
      // Private opaque snapshot digest: no raw binding, cipher, wrapped key,
      // record, owner data or measure leaves this closure. Fence serial and
      // session epoch excluded so a normal B re-open in the same tab can
      // recover the same pending challenge after a safe visibility retirement.
      const shaHex=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),
        x=>x.toString(16).padStart(2,'0')).join('');
      const canonical=x=>JSON.stringify(Object.fromEntries(Object.keys(x).sort().map(k=>[k,x[k]])));
      const opaqueSnapshot=async(r,m)=>{
        const value={binding_digest:await shaHex(new TextEncoder().encode(c.binding)),
          cipher_digest:await shaHex(r.cipher),iv_digest:await shaHex(r.iv),
          operation_id:c.operationId,revision:r.revision,wrapped_digest:await shaHex(m.wrapped)};
        return await shaHex(new TextEncoder().encode('IAMINA_D1_R2_LOCAL_SNAPSHOT_V1\0'+canonical(value)));
      };
      const terminalOperation='7266fbf7-5578-438a-81b3-215454385978';
      const terminalUsedKey='r2:terminal-used:'+terminalOperation;
      const terminalWitnessKey='r2:terminal-witness:'+terminalOperation;
      const terminalOrigin='https://iamina-review.vercel.app',terminalTtl=15*60*1000;
      const terminalDiagnosticBuild='F12_IDB_DIAG_R1';
      const witnessFields=['version','owner','origin','operation','deviceNonce','snapshotDigest',
        'sourceDigest','createdAt','expiresAt'];
      const validWitness=(w,now)=>keys(w,witnessFields)&&w.version===1&&w.owner===201&&
        w.origin===terminalOrigin&&w.operation===terminalOperation&&hex(w.deviceNonce)&&
        hex(w.snapshotDigest)&&hex(w.sourceDigest)&&uint(w.createdAt)&&uint(w.expiresAt)&&
        w.createdAt<=now&&w.expiresAt-w.createdAt===terminalTtl;
      const sameWitness=(a,b)=>a===undefined?b===undefined:
        b!==undefined&&keys(a,witnessFields)&&keys(b,witnessFields)&&witnessFields.every(k=>a[k]===b[k]);
      const witnessSource=async(nonce,operation,digest)=>shaHex(new TextEncoder().encode(
        'IAMINA_D1_R2_LOCAL_INTENT_V1\0'+canonical({device_nonce:nonce,operation,origin:terminalOrigin,
          owner_reference:'31424019-8b95-4b9e-8d35-3d9c1f91d930',snapshot_digest:digest})));
      const deviceChallenge=(operation,credential)=>journalRun(async()=>{
        require(R2_LOCAL_TERMINAL_APPROVED&&c.owner===201&&location.origin===terminalOrigin&&
          operation===terminalOperation&&D1_TERMINAL_WITNESS_STORE_BUILD===terminalDiagnosticBuild);
        active();require(c.binding===JSON.stringify([credential.credentialId,credential.publicKeySpki,
          credential.rpId,credential.origin]));
        const r=await current(),m=structuredClone(lifecycle);
        const digest=await opaqueSnapshot(r,m);require(sameRecord(await current(),r));active();
        const checkFence=(actual,f,l,used)=>{
          active();inspect(c,actual,l);require(used===undefined&&sameFence(f,fence)&&f.active&&
            f.revision===actual.revision&&sameRecord(actual,r)&&sameLifecycle(l,lifecycle,c));
        };
        const previous=await store.transactionTerminalB(false,(actual,f,_db,l,used,witness)=>{
          checkFence(actual,f,l,used);return witness;
        });
        active();
        const now=Date.now();
        if(previous!==undefined)require(validWitness(previous,now));
        const resume=previous!==undefined&&now<previous.expiresAt;
        if(resume)require(previous.snapshotDigest===digest);
        const nonce=resume?previous.deviceNonce:randomHex();
        const sourceDigest=await witnessSource(nonce,operation,digest);
        require(sameRecord(await current(),r));active();
        const next=resume?previous:Object.freeze({version:1,owner:201,origin:terminalOrigin,operation,
          deviceNonce:nonce,snapshotDigest:digest,sourceDigest,createdAt:now,expiresAt:now+terminalTtl});
        require(validWitness(next,Date.now())&&Date.now()<next.expiresAt&&next.sourceDigest===sourceDigest);
        // Existing valid witness is read-only. Expired/absent is replaced only
        // by this manual, fresh B lease and exact snapshot CAS, never on lock.
        await store.transactionTerminalB(!resume,(actual,f,db,l,used,witness)=>{
          checkFence(actual,f,l,used);require(sameWitness(previous,witness)&&Date.now()<next.expiresAt);
          if(!resume){
            if(witness===undefined)db.add(next,terminalWitnessKey);
            else{require(validWitness(witness,Date.now())&&Date.now()>=witness.expiresAt);
              db.put(next,terminalWitnessKey);}
          }
          return true;
        });
        active();
        await store.transactionTerminalB(false,(actual,f,_db,l,used,witness)=>{
          checkFence(actual,f,l,used);
          require(validWitness(witness,Date.now())&&Date.now()<witness.expiresAt&&sameWitness(next,witness));
          return true;
        });
        active();
        const observedAt=Date.now();
        require(observedAt>=next.createdAt&&observedAt<next.expiresAt);
        return Object.freeze({...next,diagnosticBuild:terminalDiagnosticBuild,
          diagnosticStage:resume?'REUSED':previous===undefined?'ABSENT_CREATED':'EXPIRED_REPLACED',observedAt});
      });
      // Private local terminal action; never exposed via the global bridge.
      // Live B lease, explicit server-verified intent and current native
      // identity must all still match. Any partial effect remains REVIEW.
      const eraseTerminalJournal=(intent,credential)=>journalRun(async()=>{
        require(R2_LOCAL_TERMINAL_APPROVED&&c.owner===201&&intent?.owner===201&&
          typeof intent.isCurrent==='function'&&intent.operationId===terminalOperation&&hex(intent.sourceDigest)&&
          hex(intent.snapshotDigest)&&location.origin===terminalOrigin);
        const terminalCurrent=()=>{require(visible());check(e.isCurrent);check(intent.isCurrent);};
        terminalCurrent();active();
        require(c.binding===JSON.stringify([credential.credentialId,credential.publicKeySpki,
          credential.rpId,credential.origin]));
        const actual=await current();
        require(hex(intent.snapshotDigest)&&await opaqueSnapshot(actual,lifecycle)===intent.snapshotDigest&&
          sameRecord(await current(),actual));terminalCurrent();
        const expectedRecord=structuredClone(actual),expectedLifecycle=structuredClone(lifecycle),
          expectedFence={...structuredClone(fence),active:false};
        // Durable one-operation nonclinical anti-replay marker. Commit and
        // reread before any irreversible effect; a copied tab or reload may
        // never retry once committed, including ambiguous partial failure.
        const marker=Object.freeze({version:1,sourceDigest:intent.sourceDigest});
        terminalCurrent();
        await store.transactionTerminalB(true,(r,f,db,m,used,witness)=>{
          terminalCurrent();active();inspect(c,r,m);
          require(used===undefined&&sameFence(f,fence)&&f.active&&f.revision===r.revision&&
            sameRecord(r,expectedRecord)&&sameLifecycle(m,expectedLifecycle,c)&&
            validWitness(witness,Date.now())&&Date.now()<witness.expiresAt&&
            witness.sourceDigest===intent.sourceDigest&&witness.snapshotDigest===intent.snapshotDigest);
          // Commit consumed marker and remove public witness atomically.
          db.add(marker,terminalUsedKey);db.delete(terminalWitnessKey);return true;
        });
        terminalCurrent();active();
        await store.transactionTerminalB(false,(r,f,_db,m,used,witness)=>{
          terminalCurrent();active();inspect(c,r,m);
          require(witness===undefined&&keys(used,['version','sourceDigest'])&&used.version===1&&
            used.sourceDigest===intent.sourceDigest&&sameFence(f,fence)&&f.active&&
            sameRecord(r,expectedRecord)&&sameLifecycle(m,expectedLifecycle,c));
          return true;
        });
        terminalCurrent();
        await retire(); // strict durable retirement; no successor is retired
        terminalCurrent();dropEntry(token);
        const tombstone=Object.freeze({version:1,serial:expectedFence.serial,active:false,retired:true});
        require(terminalFence(tombstone));
        await store.transactionWithLifecycle(c.owner,true,(r,f,db,m)=>{
          terminalCurrent();inspect(c,r,m);
          require(sameRecord(r,expectedRecord)&&sameLifecycle(m,expectedLifecycle,c)&&
            ordinaryFence(f)&&f.owner===201&&f.active===false&&sameFence(f,expectedFence)&&
            f.revision===r.revision);
          db.delete('owner:201');db.delete('lifecycle:201');db.put(tombstone,'fence');
        });
        terminalCurrent();
        await store.transactionWithLifecycle(c.owner,false,(r,f,_db,m)=>{
          terminalCurrent();require(r===undefined&&m===undefined&&terminalFence(f)&&
            f.serial===tombstone.serial);
        });
        await eraseBTerminalCounter(credential,()=>{try{terminalCurrent();return true;}catch(_){return false;}});
        terminalCurrent();
        return 'LOCAL_JOURNAL_COUNTER_OBSERVED_ABSENT'; // NOT a server receipt
      });
      lease=Object.freeze({verify,readEvidence,readJournalEntry,readJournalMeasures,
        readFirstUseRoutingObservation,createJournalEntry,createFirstUseProfile,retire,
        eraseTerminalJournal,deviceChallenge});
      e.lease=lease;
      pending();
      const pair=await store.transactionWithLifecycle(c.owner,false,(r,f,_db,m)=>{
        pending();inspect(c,r,m);require(validFence(f));return {record:r,lifecycle:m};
      });
      pending();record=pair.record;lifecycle=pair.lifecycle;
      key=await unwrap(e.wrappingKey,lifecycle.wrapped);
      e.wrappingKey=null;pending();
      await openJournalSnapshot(key,c,record);pending();
      const leaseId=randomHex();
      let nextFence;
      await store.transactionWithLifecycle(c.owner,true,(r,f,db,m)=>{
        pending();inspect(c,r,m);require(validFence(f)&&sameRecord(r,record)&&
          sameLifecycle(m,lifecycle,c)&&(f?.serial??0)<Number.MAX_SAFE_INTEGER);
        nextFence={owner:c.owner,operationId:c.operationId,binding:c.binding,leaseId,
          serial:(f?.serial??0)+1,active:true,revision:r.revision,
          acquisitionId:i.acquisitionId,epoch:i.epoch,generation:i.generation};
        require(validFence(nextFence));db.put(nextFence,'fence');
      });
      // Publish the committed fence before checking cancellation so a
      // postcommit interruption still permits exact durable retirement.
      fence=nextFence;settleOpening();pending();
      handle=Object.freeze(Object.create(null));leases.set(handle,lease);
      return handle;
    }catch(_){
      // Settle the opening BEFORE waiting for its retained retirement result.
      // Preserve unconfirmed retirement; no retry, even if a fence committed.
      settleOpening();
      try{if(lease)await lease.retire();}
      finally{dropEntry(token);}
      throw fail();
    }
  }
  // Private preparation callback only. Exactly one live B lease and
  // current epoch/generation, no guest or owner selector.
  if(typeof registerTerminalDevice==='function'){
    registerTerminalDevice(async({owner,epoch,generation,operation,credentialJson})=>{
      require(R2_LOCAL_TERMINAL_APPROVED&&owner===201&&typeof credentialJson==='string'&&credentialJson.length<=4096);
      const candidates=[...liveTokens].map(t=>entries.get(t)).filter(e=>e?.owner===201&&
        e.epoch===epoch&&e.generation===generation&&e.alive&&e.isCurrent()===true&&e.lease);
      require(candidates.length===1);
      return await candidates[0].lease.deviceChallenge(operation,JSON.parse(credentialJson));
    });
  }
  // The one-shot bootstrap controller may register this private closure.
  // The callback consumes a verified server-bound intent; no caller can
  // manufacture a local erasure permit by selecting an owner or UUID.
  if(typeof registerTerminalLocalErase==='function'){
    registerTerminalLocalErase(async({owner,epoch,generation,credentialJson})=>{
      require(R2_LOCAL_TERMINAL_APPROVED&&owner===201&&
        typeof takeTerminalLocalIntent==='function'&&typeof credentialJson==='string'&&credentialJson.length<=4096);
      const candidates=[...liveTokens].map(t=>entries.get(t)).filter(e=>e?.owner===201&&
        e.epoch===epoch&&e.generation===generation&&e.alive&&e.isCurrent()===true&&e.lease);
      require(candidates.length===1);
      const intent=await takeTerminalLocalIntent({owner,epoch,generation});
      require(intent?.owner===owner&&intent.isCurrent()===true);
      return await candidates[0].lease.eraseTerminalJournal(intent,JSON.parse(credentialJson));
    });
  }
  const getLease=h=>{const l=leases.get(h);require(l);return l;};
  const revokeAll=()=>{for(const token of [...liveTokens])revoke(token);};
  const onVisibility=()=>{if(!visible())revokeAll();};
  document.addEventListener('visibilitychange',onVisibility);
  document.addEventListener('freeze',revokeAll);
  window.addEventListener('pagehide',revokeAll);
  // Product transport envelopes are structured; Dart never interprets
  // JavaScriptError text or accepts a failure as a read/creation result.
  const resultEnvelope=async work=>{
    try{return JSON.stringify({ok:true,result:await work()});}
    catch(error){return JSON.stringify({ok:false,
      retirementUnconfirmed:error instanceof RetirementUnconfirmed});}
  };
  const retirementAck=async work=>{
    try{return await work()===true;}
    catch(_){return false;}
  };
  return Object.freeze({
    acquire,isLive,revoke,openLease,
    verifyLease:async h=>getLease(h).verify(),
    readEvidence:async(h,uuid)=>resultEnvelope(()=>getLease(h).readEvidence(uuid)),
    readJournalEntry:async(h,uuid)=>resultEnvelope(()=>getLease(h).readJournalEntry(uuid)),
    readJournalMeasures:async(h,query)=>resultEnvelope(()=>{
      require(typeof query==='string'&&query.length<=128);
      return getLease(h).readJournalMeasures(JSON.parse(query));
    }),
    createJournalEntry:async(h,command)=>resultEnvelope(()=>{
      require(typeof command==='string'&&command.length<=4*1024*1024);
      return getLease(h).createJournalEntry(JSON.parse(command));
    }),
    readFirstUseRoutingObservation:async h=>resultEnvelope(()=>getLease(h).readFirstUseRoutingObservation()),
    createFirstUseProfile:async(h,command)=>resultEnvelope(()=>{
      require(typeof command==='string'&&command.length<=4096);
      return getLease(h).createFirstUseProfile(JSON.parse(command));
    }),
    retireLease:async h=>retirementAck(()=>getLease(h).retire()),
    waitRevocation:async token=>retirementAck(()=>{
      const entry=retiredEntries.get(token);require(entry);
      return entry.retirement??(entry.lease?entry.lease.retire():true);
    }),
  });
}
