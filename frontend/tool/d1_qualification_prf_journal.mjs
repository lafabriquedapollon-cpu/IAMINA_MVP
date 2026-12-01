// Qualification-only composition. Do not load in main or accept this
// qualification issuer as a release trust root. No credential/PRF key export.
import {registerPrfCounter,derivePrfWithDurableCounter} from './d1_prf_counter_candidate.mjs';
import {createQualificationJournalStore} from './d1_patient_journal_store.mjs';

const ORIGIN='https://iamina-web.example.invalid';
const RESERVE='IAMINA-D1-NATIVE-PROVISION-QUALIFICATION-V2';
const REDEEM='IAMINA-D1-NATIVE-PROVISION-QUALIFICATION-REDEEMED-V2';
const enc=new TextEncoder();
const fail=()=>new Error('D1_QUALIFICATION_PRF_JOURNAL_REFUSED');
const require=x=>{if(!x)throw fail();};
const hex=x=>typeof x==='string'&&/^[0-9a-f]{64}$/.test(x);
const pos=x=>Number.isSafeInteger(x)&&x>0;
const keys=(x,k)=>x&&typeof x==='object'&&Object.keys(x).length===k.length&&k.every(v=>Object.hasOwn(x,v));
const sha=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),x=>x.toString(16).padStart(2,'0')).join('');
function raw(x,max){
  require(typeof x==='string'&&x.length>0&&x.length<=Math.ceil(max*4/3)&&/^[A-Za-z0-9_-]+$/.test(x));
  const text=atob(x.replace(/-/g,'+').replace(/_/g,'/')+'='.repeat((4-x.length%4)%4));
  require(text.length<=max&&btoa(text).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/g,'')===x);
  return Uint8Array.from(text,v=>v.charCodeAt(0));
}
function credentialSnapshot(credential){
  require(keys(credential,['version','credentialId','publicKeySpki','rpId','origin','signCount'])&&
    credential.version===1&&credential.origin===ORIGIN&&credential.rpId===location.hostname&&
    Number.isSafeInteger(credential.signCount)&&credential.signCount>=0&&credential.signCount<=0xffffffff);
  const c=Object.freeze({...credential});
  raw(c.credentialId,1024);raw(c.publicKeySpki,256);
  return c;
}
const binding=c=>JSON.stringify([c.credentialId,c.publicKeySpki,c.rpId,c.origin]);
async function credentialDigest(c){
  const id=raw(c.credentialId,1024),spki=raw(c.publicKeySpki,256);
  const bytes=new Uint8Array(4+id.length+spki.length);
  new DataView(bytes.buffer).setUint32(0,id.length);
  bytes.set(id,4);bytes.set(spki,4+id.length);
  return sha(bytes);
}
function canonical(value,length){
  require(typeof value==='string'&&value.length<=4096&&/^[\x20-\x7e]+$/.test(value));
  const fields=JSON.parse(value);
  require(Array.isArray(fields)&&fields.length===length&&JSON.stringify(fields)===value);
  return fields;
}
function signature(value){
  require(value instanceof Uint8Array&&value.length===64);
  return value.slice();
}
export function createQualificationPrfJournal({verificationKey}){
  require(isSecureContext===true&&location.origin===ORIGIN&&window.top===window&&
    verificationKey instanceof CryptoKey&&verificationKey.type==='public'&&
    verificationKey.algorithm.name==='ECDSA'&&verificationKey.algorithm.namedCurve==='P-256'&&
    verificationKey.usages.includes('verify'));
  const store=createQualificationJournalStore(),used=new Set();
  const live=fn=>typeof fn==='function'&&fn()===true&&document.visibilityState==='visible';
  function ctx(owner,credential,operationId){
    require(pos(owner)&&hex(operationId));
    return Object.freeze({owner,binding:binding(credential),operationId});
  }
  async function initialize({owner,credential,token,reservation,redemption,isPending}){
    const gate=lifecycle();
    try{
      require(gate.current(isPending));
      require(typeof token==='string'&&token.length<=4096&&/^iamina\.[A-Za-z0-9_.:-]+$/.test(token));
      const c=credentialSnapshot(credential);
      require(keys(reservation,['operationId','ticket','signature'])&&
        keys(redemption,['operationId','qualificationRedeemed','admissionAuthorized','receipt','receiptSignature'])&&
        redemption.qualificationRedeemed===true&&redemption.admissionAuthorized===false);
      const ticket=reservation.ticket,receipt=redemption.receipt,op=reservation.operationId;
      const ts=signature(reservation.signature),rs=signature(redemption.receiptSignature);
      const t=canonical(ticket,11),r=canonical(receipt,13);
      require(pos(owner)&&pos(t[2])&&t[0]===RESERVE&&t[1]===owner&&t[3]===ORIGIN&&
        t.slice(4,9).every(hex)&&t[8]===op&&op===redemption.operationId&&
        r[0]===REDEEM&&r.slice(1,6).every((x,i)=>x===t[i+1])&&hex(r[6])&&
        r[7]===t[6]&&r[8]===op&&hex(r[9])&&hex(r[10])&&r[10]!==t[7]&&
        pos(t[9])&&pos(t[10])&&t[10]>t[9]&&t[10]-t[9]<=60000&&
        pos(r[11])&&r[11]>=t[9]&&r[11]<r[12]&&r[12]===t[10]);
      const start=Date.now(),mono=performance.now();
      require(start>=r[11]&&start<t[10]);
      const fresh=()=>gate.current(isPending)&&Date.now()>=start&&Date.now()<t[10]&&
        performance.now()-mono<t[10]-start;
      const sessionDigest=await sha(enc.encode(JSON.stringify(['IAMINA-D1-HTTP-SESSION-V1',ORIGIN,token])));
      const digest=await credentialDigest(c);
      require(fresh()&&t[4]===sessionDigest&&r[6]===digest&&r[9]===await sha(enc.encode(ticket)));
      require(await crypto.subtle.verify({name:'ECDSA',hash:'SHA-256'},verificationKey,ts,enc.encode(ticket)));
      require(await crypto.subtle.verify({name:'ECDSA',hash:'SHA-256'},verificationKey,rs,enc.encode(receipt)));
      require(fresh()&&!used.has(op));used.add(op);
      // No reinitialization on failure. A consumed receipt or counter is
      // not reset, including if the final browser transaction is interrupted.
      await registerPrfCounter(c,fresh);
      let key=await derivePrfWithDurableCounter({credential:c,owner,isPending:fresh});
      require(fresh());
      await store.initializeForQualification(key,ctx(owner,c,op),fresh);
      key=null;require(fresh());
      return Object.freeze({operationId:op,qualificationInitialized:true,admissionAuthorized:false});
    }catch(_){throw fail();}
    finally{await gate.close();}
  }
  // A page suspension is terminal for this acquisition, even if visibility
  // becomes visible again before the next read. No restoration of a lease
  // from BFCache, and no reliance on asynchronous unload completing.
  function lifecycle(){
    let stopped=false,lease=null;
    const detach=()=>{
      document.removeEventListener('visibilitychange',visibility);
      document.removeEventListener('freeze',stop);
      window.removeEventListener('pagehide',stop);
    };
    const stop=()=>{
      stopped=true;
      detach();
      if(lease)void lease.retire().catch(()=>{});
    };
    const visibility=()=>{if(document.visibilityState!=='visible')stop();};
    document.addEventListener('visibilitychange',visibility);
    document.addEventListener('freeze',stop);
    window.addEventListener('pagehide',stop);
    return {
      current:fn=>!stopped&&live(fn),
      attach:value=>{lease=value;if(stopped)stop();},
      close:async()=>{stopped=true;detach();if(lease)await lease.retire();},
    };
  }
  async function open({owner,credential,operationId,isPending,isSession}){
    const gate=lifecycle();
    try{
      const waiting=()=>gate.current(isPending)&&gate.current(isSession);
      require(waiting());
      const c=credentialSnapshot(credential),context=ctx(owner,c,operationId);
      let key=await derivePrfWithDurableCounter({credential:c,owner,isPending:waiting});
      require(waiting());
      const lease=await store.open(key,context,waiting,()=>gate.current(isSession));
      key=null;
      gate.attach(lease);
      require(waiting());
      const use=async fn=>{
        try{return await fn();}
        catch(_){await gate.close();throw fail();}
      };
      return Object.freeze({
        read:()=>use(lease.read),
        mutate:op=>use(()=>lease.mutate(op)),
        exportBackup:secret=>use(()=>lease.exportBackup(secret)),
        retire:()=>gate.close(),
      });
    }catch(_){await gate.close();throw fail();}
  }
  return Object.freeze({initialize,open});
}
