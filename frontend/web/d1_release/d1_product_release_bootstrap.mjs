// Product-release-only entry, imported before the Flutter bootstrap.
// This one-shot controller is returned to the trusted Dart host, never placed
// in the global bridge API. The bridge itself exposes opaque operations only.
import {createProductReleaseBridge} from './d1_product_release_bridge.mjs';
import {enrollNativeProductCredential} from './d1_product_prf_native.mjs';
import {verifyR2SignedEnvelope,r2SignedEnvelopeJson} from './d1_erasure_r2_evidence_web.mjs';

// F13 module-private diagnostic; never exported or installed globally.
const readOnlyTerminalProbe=(()=>{
// F13 synthetic B forensic readback. Existing databases only; no writes,
// decryption, credential values, raw key output or creation. Private callback.
const ORIGIN='https://iamina-review.vercel.app';
const OP='7266fbf7-5578-438a-81b3-215454385978';
const SOURCE='d9ef27b505184586d337d120b894b90911bd68188424f479c074ee45947f4fb6';
const COUNTER_SHA='80d117ebc410c99d00691a1db8b23796d9132e8284b01bc1733ae6deebefadf2';
const unknown=()=>new Error('F13_READONLY_UNCONFIRMED');
function need(v){if(v!==true)throw unknown();}
const exists=v=>v===undefined?'ABSENT':'PRESENT';
function openExisting(name,store){
  return new Promise((resolve,reject)=>{
    const req=indexedDB.open(name,1);let refused=false;
    // Opening a nonexistent DB would otherwise create it; abort the upgrade.
    req.onupgradeneeded=()=>{refused=true;req.transaction.abort();};
    req.onblocked=()=>{refused=true;reject(unknown());};
    req.onerror=()=>reject(unknown());
    req.onsuccess=()=>{const db=req.result;
      if(refused||db.version!==1||!db.objectStoreNames.contains(store)){db.close();reject(unknown());return;}
      db.onversionchange=()=>db.close();resolve(db);
    };
  });
}
async function onlyRead(name,store,work,current){
  need(current());const db=await openExisting(name,store);
  try{need(current());return await new Promise((resolve,reject)=>{
      const tx=db.transaction(store,'readonly');let result;
      tx.onabort=()=>reject(unknown());tx.onerror=()=>reject(unknown());
      tx.oncomplete=()=>{try{need(current());need(result!==undefined);resolve(result);}catch(e){reject(e);}};
      try{work(tx.objectStore(store),v=>{result=v;});}catch(e){tx.abort();reject(e);}
    });
  }finally{db.close();}
}
async function admission(current){
  return onlyRead('iamina-d1-admission-product-journal-v1','state',(s,result)=>{
    const reqs=[s.getKey('owner:201'),s.getKey('lifecycle:201'),s.getKey('r2:terminal-witness:'+OP),
      s.get('r2:terminal-used:'+OP),s.get('fence')];let done=0;
    const finish=()=>{if(++done!==reqs.length)return;const [owner,life,witness,m,f]=reqs.map(r=>r.result);
      const marker=m===undefined?'ABSENT':m!==null&&typeof m==='object'&&Object.keys(m).sort().join(',')==='sourceDigest,version'&&m.version===1&&m.sourceDigest===SOURCE?'EXACT_SOURCE':'MISMATCH';
      const fence=f===undefined?'ABSENT':f!==null&&typeof f==='object'&&Object.keys(f).sort().join(',')==='active,retired,serial,version'&&f.version===1&&f.retired===true&&f.active===false&&Number.isSafeInteger(f.serial)&&f.serial>0?'TERMINAL_TOMBSTONE':f?.owner===201&&f.active===false?'B_RETIRED':f?.owner===201&&f.active===true?'B_ACTIVE':f?.owner===200?'A_FENCE':'UNKNOWN';
      result({journal:exists(owner),lifecycle:exists(life),witness:exists(witness),marker,fence});
    };
    for(const req of reqs)req.onsuccess=finish;
  },current);
}
async function counter(current){
  const keys=await onlyRead('iamina-d1-prf-counter-product-v1','credentials',(s,result)=>{
    const keys=[];const req=s.openKeyCursor();req.onsuccess=()=>{const cursor=req.result;
      if(!cursor){result(keys);return;}
      if(typeof cursor.primaryKey!=='string'||cursor.primaryKey.length>1366||keys.length>=16){result(null);return;}
      keys.push(cursor.primaryKey);cursor.continue();
    };
  },current);
  need(Array.isArray(keys));let found=0;
  try{for(const key of keys){need(current());const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(key));
      need(current());const hex=Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,'0')).join('');
      if(hex===COUNTER_SHA)found++;
    }need(found<=1);return found===1?'PRESENT':'ABSENT';
  }finally{keys.fill('');}
}
async function probeTerminalDisposition(owner,epoch,generation,isCurrent){
  const current=()=>owner===201&&Number.isSafeInteger(epoch)&&epoch>=0&&Number.isSafeInteger(generation)&&generation>0&&
    location.origin===ORIGIN&&document.visibilityState==='visible'&&typeof isCurrent==='function'&&isCurrent()===true;
  need(current());
  let a={journal:'UNKNOWN',lifecycle:'UNKNOWN',witness:'UNKNOWN',marker:'UNKNOWN',fence:'UNKNOWN'},c='UNKNOWN';
  try{a=await admission(current);}catch(_){need(current());}
  try{c=await counter(current);}catch(_){need(current());}
  need(current());return JSON.stringify({version:'F13_LOCAL_READBACK_R1',...a,counter:c});
}

return probeTerminalDisposition;
})();

let issued=false;
const R2_TERMINAL_SERVER_BINDING_APPROVED=true;
const fail=()=>new Error('D1_PRODUCT_BRIDGE_UNAVAILABLE');
const require=x=>{if(!x)throw fail();};
const pos=x=>Number.isSafeInteger(x)&&x>0;
const uint=x=>Number.isSafeInteger(x)&&x>=0;
const hex=x=>typeof x==='string'&&x.length===64&&/^[0-9a-f]{64}$/.test(x);
const native=x=>typeof x==='string'&&x.length<=4096&&
  /^iamina\.[A-Za-z0-9_.-]+:[A-Za-z0-9]+:[A-Za-z0-9_-]+$/.test(x);
// Nonsecret durable witness is owned by the exact B lease in the existing
// admission store; no tab sessionStorage or signed authorization persistence.
const reviewOrigin='https://iamina-review.vercel.app';
const reviewBOperation='7266fbf7-5578-438a-81b3-215454385978';
const reviewOwner=201,reviewTtl=15*60*1000,reviewDiagnosticBuild='F12_IDB_DIAG_R1';
const witnessKeys=['createdAt','deviceNonce','diagnosticBuild','diagnosticStage','expiresAt','observedAt','operation','origin','owner','snapshotDigest','sourceDigest','version'];
const currentWitness=(m,now)=>m!==null&&typeof m==='object'&&!Array.isArray(m)&&
  Object.keys(m).sort().join(',')===witnessKeys.join(',')&&m.version===1&&
  m.owner===reviewOwner&&m.origin===reviewOrigin&&m.operation===reviewBOperation&&
  hex(m.deviceNonce)&&hex(m.snapshotDigest)&&hex(m.sourceDigest)&&
  m.diagnosticBuild===reviewDiagnosticBuild&&['ABSENT_CREATED','REUSED','EXPIRED_REPLACED'].includes(m.diagnosticStage)&&
  uint(m.createdAt)&&uint(m.expiresAt)&&uint(m.observedAt)&&
  m.createdAt<=m.observedAt&&m.observedAt<=now&&now<m.expiresAt&&
  m.expiresAt-m.createdAt===reviewTtl;

function install(){
  require(!issued&&isSecureContext===true&&location.protocol==='https:'&&window.top===window&&
    !Object.hasOwn(globalThis,'iaminaD1PrfBridge'));
  let pendingContext=null,terminalLocalErase=null,terminalDevice=null,terminalChallenge=null,terminalIntent=null,terminalDispatched=false;
  const clear=()=>{pendingContext=null;};
  const bridge=createProductReleaseBridge({
    registerTerminalLocalErase:fn=>{require(terminalLocalErase===null&&typeof fn==='function');terminalLocalErase=fn;},
    registerTerminalDevice:fn=>{require(terminalDevice===null&&typeof fn==='function');terminalDevice=fn;},
    // Intent is held only in this private closure after full Ed25519 pin,
    // operation and device-source binding. Consume once. No generic permit.
    takeTerminalLocalIntent:({owner,epoch,generation})=>{
      const value=terminalIntent;terminalIntent=null;
      require(R2_TERMINAL_SERVER_BINDING_APPROVED&&value&&value.owner===owner&&
        value.epoch===epoch&&value.generation===generation&&value.isCurrent()===true);
      return value;
    },
    takeNativeContext:({owner,acquisitionId})=>{
      const context=pendingContext;clear();
      require(context&&context.owner===owner&&hex(acquisitionId)&&context.isCurrent()===true);
      return context;
    },
  });
  issued=true;
  Object.defineProperty(globalThis,'iaminaD1PrfBridge',{
    value:bridge,writable:false,configurable:false,
  });
  // Never replace a pending context silently. No stored password/token.
  const prepare=(owner,epoch,generation,nativeToken,password,initial,isCurrent)=>{
    require(pendingContext===null&&pos(owner)&&uint(epoch)&&pos(generation)&&native(nativeToken)&&
      typeof password==='string'&&password.length>0&&password.length<=1024&&
      typeof initial==='boolean'&&typeof isCurrent==='function'&&isCurrent()===true&&
      document.visibilityState==='visible');
    pendingContext=Object.freeze({owner,epoch,generation,nativeToken,password,initial,isCurrent});
    return true;
  };
  // The native UI invokes enrollment only after explicit first setup choice;
  // it is never called by acquire/open on refusal or missing storage.
  const enroll=async(owner,nativeToken,password,isCurrent,onDiagnostic)=>{
    require(pendingContext===null&&pos(owner)&&native(nativeToken)&&
      typeof password==='string'&&password.length>0&&password.length<=1024&&
      typeof isCurrent==='function'&&isCurrent()===true);
    return JSON.stringify(await enrollNativeProductCredential({
      owner,nativeToken,password,isPending:isCurrent,onDiagnostic,
    }));
  };
  document.addEventListener('visibilitychange',()=>{if(document.visibilityState!=='visible')clear();});
  document.addEventListener('freeze',clear);window.addEventListener('pagehide',clear);
  const prepareTerminalDevice=async(owner,epoch,generation,credentialJson,operation,isCurrent)=>{
    require(R2_TERMINAL_SERVER_BINDING_APPROVED&&owner===201&&uint(epoch)&&pos(generation)&&
      !terminalDispatched&&typeof terminalDevice==='function'&&typeof isCurrent==='function'&&
      isCurrent()===true&&document.visibilityState==='visible');
    require(location.origin===reviewOrigin&&operation===reviewBOperation);
    const next=await terminalDevice({owner,epoch,generation,operation,credentialJson});
    require(isCurrent()===true&&document.visibilityState==='visible'&&currentWitness(next,Date.now()));
    terminalChallenge=next; // nonsecret process copy of durable, lease-verified witness
    return JSON.stringify({operation,deviceNonce:next.deviceNonce,sourceDigest:next.sourceDigest,
      snapshotDigest:next.snapshotDigest,diagnosticBuild:next.diagnosticBuild,diagnosticStage:next.diagnosticStage,
      createdAt:String(next.createdAt),expiresAt:String(next.expiresAt),observedAt:String(next.observedAt)});
  };
  const eraseTerminalLocal=async(owner,epoch,generation,credentialJson,operation,signedIntent,confirmed,isCurrent)=>{
    require(R2_TERMINAL_SERVER_BINDING_APPROVED&&owner===201&&uint(epoch)&&pos(generation)&&
      pendingContext===null&&typeof terminalLocalErase==='function'&&
      typeof isCurrent==='function'&&isCurrent()===true&&document.visibilityState==='visible');
    require(location.origin===reviewOrigin&&operation===reviewBOperation&&
      confirmed===true&&!terminalDispatched&&terminalChallenge?.operation===operation&&
      typeof signedIntent==='string'&&signedIntent.length<=8192);
    require(currentWitness(terminalChallenge,Date.now()));
    const checked=await verifyR2SignedEnvelope(JSON.parse(signedIntent),operation,'LOCAL_DEVICE_INTENT',terminalChallenge.sourceDigest);
    require(isCurrent()===true&&document.visibilityState==='visible');
    const expiry=Math.min(Date.parse(checked.expiresAt),terminalChallenge.expiresAt);
    require(currentWitness(terminalChallenge,Date.now())&&Date.now()+1000<expiry);
    // The private B lease atomically commits the durable marker and removes
    // the durable witness before any local irreversible effect.
    terminalDispatched=true; // process no replay even on partial/ambiguous effect
    terminalIntent=Object.freeze({owner,epoch,generation,operationId:operation,
      snapshotDigest:terminalChallenge.snapshotDigest,sourceDigest:terminalChallenge.sourceDigest,isCurrent:()=>
        isCurrent()===true&&document.visibilityState==='visible'&&Date.now()+1000<expiry});
    try{
      const result=await terminalLocalErase({owner,epoch,generation,credentialJson});
      require(isCurrent()===true&&result==='LOCAL_JOURNAL_COUNTER_OBSERVED_ABSENT');
      return result;
    }finally{terminalIntent=null;}
  };
  return Object.freeze({prepare,clear,enroll,prepareTerminalDevice,eraseTerminalLocal,probeTerminalDisposition:readOnlyTerminalProbe});
}
Object.defineProperty(globalThis,'iaminaD1R2VerifySignedEvidence',{
  value:r2SignedEnvelopeJson,writable:false,configurable:false,
});
Object.defineProperty(globalThis,'iaminaInstallProductReleaseBridge',{
  value:install,writable:false,configurable:false,
});
