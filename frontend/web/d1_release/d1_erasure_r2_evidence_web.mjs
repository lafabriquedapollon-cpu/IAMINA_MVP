// R2 operator-signed evidence verifier. Verification only, never an issuer.
// Actual key pin and source approval are deliberately absent.
const EVIDENCE_APPROVED=true;
const PUBLIC_KEY_HEX='10147b3160d1621d5d9deb725dafa97ee796c0f2f3b5d60268ed0f85e7037e8a';
const PUBLIC_KEY_SHA='4696536a64279266f6bd9eb4de80f68a94fb98f029ddb3a29d3c20bfe23ad60c';
const ORIGIN='https://iamina-review.vercel.app';
const OWNER_REF='31424019-8b95-4b9e-8d35-3d9c1f91d930';
const POLICY='D1_R2_SYNTHETIC_B_30D';
const DOMAIN='IAMINA_D1_R2_EVIDENCE_V1\0';
const KINDS=Object.freeze({
  STATUS_POSSESSION:'VERIFIED',
  LOCAL_DEVICE_INTENT:'AUTHORIZED_DEVICE_SCOPE_ONLY',
  LOCAL_B_DISPOSITION:'VERIFIED_DEVICE_SCOPE_ONLY',
  LOCAL_A_UNCHANGED:'VERIFIED_DEVICE_SCOPE_ONLY',
});
const FIELDS=['version','reference','operation','owner_reference','scope','policy',
  'kind','outcome','source_digest','observed_at','expires_at'];
const fail=()=>new Error('D1_R2_EVIDENCE_REFUSED');
const need=x=>{if(!x)throw fail();};
const exact=(v,k)=>v!==null&&typeof v==='object'&&!Array.isArray(v)&&
  Object.keys(v).length===k.length&&k.every(x=>Object.hasOwn(v,x));
const uuid=x=>typeof x==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(x)&&
  x!=='00000000-0000-0000-0000-000000000000';
const hex=(x,n)=>typeof x==='string'&&x.length===n*2&&/^[a-f0-9]+$/.test(x);
const hexBytes=x=>Uint8Array.from(x.match(/../g),p=>parseInt(p,16));
const toHex=x=>Array.from(new Uint8Array(x),v=>v.toString(16).padStart(2,'0')).join('');
const ascii=x=>new TextEncoder().encode(x);
const sorted=x=>JSON.stringify(Object.fromEntries(Object.keys(x).sort().map(k=>[k,x[k]])));
function utc(x){
  need(typeof x==='string'&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{6})?\+00:00$/.test(x)&&
    !x.endsWith('.000000+00:00'));
  const t=Date.parse(x);need(Number.isFinite(t));
  // Reject JS date rollover and noncanonical February etc.
  need(new Date(t).toISOString().slice(0,19)===x.slice(0,19));
  return t;
}
function canonicalEvidence(envelope,operation,kind,sourceDigest,now){
  need(exact(envelope,['payload','signature'])&&hex(envelope.signature,64));
  const p=envelope.payload;
  need(exact(p,FIELDS)&&p.version===1&&uuid(p.operation)&&p.operation===operation&&
    uuid(p.reference)&&p.reference!==p.operation&&p.owner_reference===OWNER_REF&&
    p.scope==='PROTECTED_DEV'&&p.policy===POLICY&&Object.hasOwn(KINDS,kind)&&
    p.kind===kind&&p.outcome===KINDS[kind]&&hex(p.source_digest,32));
  if(sourceDigest!==null)need(hex(sourceDigest,32)&&p.source_digest===sourceDigest);
  // Local wall clock is only an additional refusal check; DB clock and
  // ledger verification remain authoritative. Conservative expiry margin.
  const observed=utc(p.observed_at),expires=utc(p.expires_at);
  need(observed<=now&&now+1000<expires&&expires>observed&&expires-observed<=30*86400000);
  const body=DOMAIN+sorted(p);need([...body].every(c=>c.charCodeAt(0)<=127));
  return {payload:p,bytes:ascii(body),signature:hexBytes(envelope.signature)};
}
export async function verifyR2SignedEnvelope(envelope,operation,kind,sourceDigest=null){
  need(EVIDENCE_APPROVED===true&&location.origin===ORIGIN&&isSecureContext===true&&
    hex(PUBLIC_KEY_HEX,32)&&hex(PUBLIC_KEY_SHA,32));
  const n=canonicalEvidence(envelope,operation,kind,sourceDigest,Date.now());
  const raw=hexBytes(PUBLIC_KEY_HEX);
  need(toHex(await crypto.subtle.digest('SHA-256',raw))===PUBLIC_KEY_SHA);
  const key=await crypto.subtle.importKey('raw',raw,{name:'Ed25519'},false,['verify']);
  need(await crypto.subtle.verify({name:'Ed25519'},key,n.signature,n.bytes)===true);
  return Object.freeze({reference:n.payload.reference,operation:n.payload.operation,
    kind:n.payload.kind,sourceDigest:n.payload.source_digest,expiresAt:n.payload.expires_at});
}
export async function r2SignedEnvelopeJson(raw,operation,kind,source){
  need(typeof raw==='string'&&raw.length<=8192&&typeof operation==='string'&&
    typeof kind==='string'&&typeof source==='string');
  const checked=await verifyR2SignedEnvelope(JSON.parse(raw),operation,kind,source===''?null:source);
  return JSON.stringify(checked);
}
