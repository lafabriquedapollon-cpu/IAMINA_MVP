// Internal durable journal port. No production trust root or admission authority.
// The caller is a trusted future coordinator, not UI. No global installation.
// The first-write permit is deliberately NOT implemented here: the port only
// accepts a sealed candidate in the qualification composition.
import {createAdmissionStore} from './d1_admission_store.mjs';
import {emptyJournalSnapshot,applyJournalOperation,sealJournalSnapshot,openJournalSnapshot,sealJournalBackup}
  from './d1_patient_journal_codec.mjs';

const DB='iamina-d1-admission-patient-journal-qualification-v1';
const fail=()=>new Error('D1_PATIENT_JOURNAL_STORE_REFUSED');
const require=ok=>{if(!ok)throw fail();};
const keys=(x,k)=>x&&Object.keys(x).length===k.length&&k.every(v=>Object.hasOwn(x,v));
const hex=/^[0-9a-f]{64}$/;
const pos=x=>Number.isSafeInteger(x)&&x>0;
const equal=(a,b)=>a instanceof Uint8Array&&b instanceof Uint8Array&&
  a.length===b.length&&a.every((v,i)=>v===b[i]);
const metadata=['version','owner','binding','operationId','revision'];
const sameRecord=(a,b)=>a&&b&&metadata.every(k=>a[k]===b[k])&&equal(a.iv,b.iv)&&equal(a.cipher,b.cipher);
const validFence=f=>f===undefined||(keys(f,['owner','operationId','leaseId','serial','active','revision'])&&
  pos(f.owner)&&hex.test(f.operationId)&&hex.test(f.leaseId)&&pos(f.serial)&&
  typeof f.active==='boolean'&&pos(f.revision));
const sameFence=(a,b)=>a&&b&&keys(a,Object.keys(b))&&Object.keys(b).every(k=>a[k]===b[k]);
const matching=(m,c)=>keys(m,['version','owner','binding','operationId','wrapped'])&&m.version===1&&
  ['owner','binding','operationId'].every(k=>m[k]===c[k])&&
  m.wrapped instanceof Uint8Array&&m.wrapped.length===40;
const sameLifecycle=(a,b,c)=>matching(a,c)&&matching(b,c)&&equal(a.wrapped,b.wrapped);
const validWrappingKey=k=>k instanceof CryptoKey&&k.type==='secret'&&!k.extractable&&
  k.algorithm.name==='AES-KW'&&k.algorithm.length===256&&
  k.usages.includes('wrapKey')&&k.usages.includes('unwrapKey');
const unwrap=(wrappingKey,wrapped)=>crypto.subtle.unwrapKey('raw',wrapped,wrappingKey,'AES-KW',
  {name:'AES-GCM',length:256},false,['encrypt','decrypt']);

// Synchronous CAS contract: the caller must authenticate and seal the next
// snapshot before entering its existing strict readwrite transaction.
// This function cannot write storage or authorize a restore.
export function prepareJournalRecordTransition(c,expected,actual,next){
  const r=expected.record,f=expected.fence,m=expected.lifecycle;
  const ar=actual.record,af=actual.fence,am=actual.lifecycle;
  require(r&&validFence(f)&&f&&f.active&&f.owner===c.owner&&
    f.operationId===c.operationId&&f.revision===r.revision);
  require(r.version===1&&r.owner===c.owner&&r.binding===c.binding&&
    r.operationId===c.operationId&&pos(r.revision)&&r.revision<=0xffffffff);
  require(sameRecord(ar,r)&&sameFence(af,f)&&sameLifecycle(am,m,c));
  require(next&&metadata.filter(k=>k!=='revision').every(k=>next[k]===r[k])&&
    pos(next.revision)&&next.revision>r.revision&&next.revision<=0xffffffff&&
    next.iv instanceof Uint8Array&&next.iv.length===12&&
    next.cipher instanceof Uint8Array&&next.cipher.length>16&&
    next.cipher.length<=4*1024*1024+16);
  const updated={...f,revision:next.revision};
  require(validFence(updated));
  return updated;
}
// Internal transaction staging shared by the existing mutation path and
// the recovery qualification harnesses. No transaction or admission is
// opened here. The caller must supply the already authenticated/sealed
// successor and an existing strict readwrite transaction.
export function stageJournalRecordTransition(c,expected,actual,next,db){
  const updated=prepareJournalRecordTransition(c,expected,actual,next);
  db.put(next,'owner:'+c.owner);
  db.put(updated,'fence');
  return updated;
}
export function createQualificationJournalStore(){
  // This port is confined to the isolated synthetic test origin. Moving it to
  // an actual patient origin requires a separately reviewed release composer.
  require(isSecureContext===true&&location.origin==='https://iamina-web.example.invalid');
  const store=createAdmissionStore(DB);
  const check=fn=>require(typeof fn==='function'&&fn()===true);
  const bound=(c)=>Object.freeze({owner:c.owner,binding:c.binding,operationId:c.operationId});
  const inspect=(c,r,m)=>require(matching(m,c)&&r&&r.owner===c.owner&&
    r.binding===c.binding&&r.operationId===c.operationId&&pos(r.revision));

  async function initializeForQualification(wrappingKey,context,isPending){
    const c=bound(context);
    check(isPending);require(validWrappingKey(wrappingKey));
    // The temporary extractable key is needed only for native WebCrypto wrap.
    // Never export raw bytes; retain only the nonextractable unwrapped DEK.
    let temporary=await crypto.subtle.generateKey({name:'AES-GCM',length:256},true,['encrypt','decrypt']);
    check(isPending);
    const wrapped=new Uint8Array(await crypto.subtle.wrapKey('raw',temporary,wrappingKey,'AES-KW'));
    temporary=null;
    check(isPending);
    let key=await unwrap(wrappingKey,wrapped);
    wrappingKey=null;
    check(isPending);
    const record=await sealJournalSnapshot(key,c,emptyJournalSnapshot());
    key=null;
    check(isPending);
    await store.transactionWithLifecycle(c.owner,true,(r,f,db,m)=>{
      check(isPending);
      require(r===undefined&&m===undefined&&f===undefined);
      db.add(record,'owner:'+c.owner);
      db.add({version:1,...c,wrapped},'lifecycle:'+c.owner);
    });
    check(isPending);
    return true;
  }

  async function open(wrappingKey,context,isPending,isSession){
    const c=bound(context);
    let fence=null,retired=false,retirement=null,busy=false,key=null,lifecycle=null;
    const pending=()=>{require(!retired);check(isPending);};
    const active=()=>{require(!retired);check(isSession);};
    const retire=()=>{
      retired=true;
      key=null;
      if(!fence)return Promise.resolve(true);
      return retirement??=store.transaction(c.owner,true,(_r,f,db)=>{
        require(validFence(f));
        // A stale handle never retires a successor.
        if(f&&['owner','operationId','leaseId','serial'].every(k=>f[k]===fence[k]))
          db.put({...f,active:false},'fence');
        return true;
      }).catch(()=>{retirement=null;throw fail();});
    };
    let record;
    try{
      pending();require(validWrappingKey(wrappingKey));
      const pair=await store.transactionWithLifecycle(c.owner,false,(r,f,_db,m)=>{
        pending();inspect(c,r,m);require(validFence(f));return {record:r,lifecycle:m};
      });
      pending();
      record=pair.record;lifecycle=pair.lifecycle;
      key=await unwrap(wrappingKey,lifecycle.wrapped);
      wrappingKey=null;
      pending();await openJournalSnapshot(key,c,record);pending();
      const leaseId=Array.from(crypto.getRandomValues(new Uint8Array(32)),x=>x.toString(16).padStart(2,'0')).join('');
      await store.transactionWithLifecycle(c.owner,true,(r,f,db,m)=>{
        pending();inspect(c,r,m);require(validFence(f)&&sameRecord(r,record)&&sameLifecycle(m,lifecycle,c));
        fence={owner:c.owner,operationId:c.operationId,leaseId,serial:(f?.serial??0)+1,
          active:true,revision:r.revision};
        require(validFence(fence));
        db.put(fence,'fence');
      });
      pending();
    }catch(_){await retire();throw fail();}
    const current=async()=>{
      active();
      const r=await store.transactionWithLifecycle(c.owner,false,(r,f,_db,m)=>{
        active();inspect(c,r,m);require(sameFence(f,fence)&&f.active&&f.revision===r.revision&&sameRecord(r,record)&&sameLifecycle(m,lifecycle,c));
        return r;
      });
      active();return r;
    };
    const read=async()=>{
      try{
        const r=await current(),s=await openJournalSnapshot(key,c,r);
        await current();active();return s.rows;
      }catch(_){await retire();throw fail();}
    };
    const mutate=async(op)=>{
      require(!busy);busy=true;
      try{
        // Snapshot caller command synchronously before the first await.
        const command=structuredClone(op);
        const r=await current(),s=await openJournalSnapshot(key,c,r);
        active();
        const result=await applyJournalOperation(s,command);
        active();
        if(result.replay){await current();return {revision:s.revision,replay:true};}
        const next=await sealJournalSnapshot(key,c,result.snapshot);
        active();
        await store.transactionWithLifecycle(c.owner,true,(actual,f,db,m)=>{
          active();inspect(c,actual,m);
          require(next.revision===r.revision+1);
          const prior=fence;
          // Check the exact encrypted record, lifecycle and active lease
          // before staging either write. Ordinary mutation still advances by one.
          fence=stageJournalRecordTransition(c,
            {record:r,fence,lifecycle},{record:actual,fence:f,lifecycle:m},next,db);
          // Keep no alternate writable snapshot after transaction staging.
          require(prior.leaseId===fence.leaseId);
        });
        record=next;
        active();await current();
        return {revision:next.revision,replay:false};
      }catch(_){await retire();throw fail();}
      finally{busy=false;}
    };
    // Export only encrypted bytes from this lease. No plaintext snapshot,
    // wrapped data key, PRF output or restore capability crosses the boundary.
    const exportBackup=async(secret)=>{
      require(!busy);busy=true;
      let archive;
      try{
        const r=await current(),s=await openJournalSnapshot(key,c,r);
        active();
        archive=await sealJournalBackup(s,secret,c.owner);
        active();
        require(sameRecord(await current(),r));active();
        return archive;
      }catch(_){archive?.fill(0);await retire();throw fail();}
      finally{busy=false;}
    };
    return Object.freeze({read,mutate,exportBackup,retire});
  }
  return Object.freeze({initializeForQualification,open});
}
