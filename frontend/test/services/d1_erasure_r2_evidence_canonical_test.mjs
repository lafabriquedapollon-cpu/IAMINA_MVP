// Source-only qualification harness. No browser, key or storage writes.
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const src=readFileSync(new URL('../../web/d1_release/d1_erasure_r2_evidence_web.mjs',import.meta.url),'utf8');
assert.match(src,/^const EVIDENCE_APPROVED=true;$/m);
assert.match(src,/^const PUBLIC_KEY_HEX='10147b3160d1621d5d9deb725dafa97ee796c0f2f3b5d60268ed0f85e7037e8a';$/m);
assert.match(src,/^const PUBLIC_KEY_SHA='4696536a64279266f6bd9eb4de80f68a94fb98f029ddb3a29d3c20bfe23ad60c';$/m);
const pinless=src.replace(/^export async function /gm,'async function ');
assert.equal((src.match(/^export async function /gm)||[]).length,2);
const testBody="let n=0;const check=x=>{if(!x)throw new Error('FAIL');n++};const refused=f=>{try{f()}catch(_){return true}return false};\nconst op='00000000-0000-0000-0000-000000000001',ref='00000000-0000-0000-0000-000000000002',source='a'.repeat(64),now=Date.parse('2027-01-01T12:00:00Z');\nconst payload={version:1,reference:ref,operation:op,owner_reference:OWNER_REF,scope:'PROTECTED_DEV',policy:POLICY,\nkind:'LOCAL_DEVICE_INTENT',outcome:'AUTHORIZED_DEVICE_SCOPE_ONLY',source_digest:source,observed_at:'2027-01-01T11:00:00+00:00',expires_at:'2027-01-02T11:00:00+00:00'};\nconst env={payload,signature:'b'.repeat(128)};\nconst result=canonicalEvidence(env,op,'LOCAL_DEVICE_INTENT',source,now);\ncheck(result.payload.reference===ref&&result.signature.length===64);\ncheck(new TextDecoder().decode(result.bytes).startsWith('IAMINA_D1_R2_EVIDENCE_V1\\0{\"expires_at\"'));\ncheck(refused(()=>canonicalEvidence({...env,other:true},op,'LOCAL_DEVICE_INTENT',source,now)));\ncheck(refused(()=>canonicalEvidence(env,ref,'LOCAL_DEVICE_INTENT',source,now)));\ncheck(refused(()=>canonicalEvidence(env,op,'STATUS_POSSESSION',source,now)));\ncheck(refused(()=>canonicalEvidence(env,op,'LOCAL_DEVICE_INTENT','c'.repeat(64),now)));\ncheck(refused(()=>canonicalEvidence({...env,signature:'b'.repeat(126)},op,'LOCAL_DEVICE_INTENT',source,now)));\ncheck(refused(()=>canonicalEvidence({...env,payload:{...payload,owner_reference:ref}},op,'LOCAL_DEVICE_INTENT',source,now)));\ncheck(refused(()=>canonicalEvidence({...env,payload:{...payload,outcome:'ERASED'}},op,'LOCAL_DEVICE_INTENT',source,now)));\ncheck(refused(()=>canonicalEvidence({...env,payload:{...payload,observed_at:'2027-02-31T11:00:00+00:00'}},op,'LOCAL_DEVICE_INTENT',source,now)));\ncheck(refused(()=>canonicalEvidence(env,op,'LOCAL_DEVICE_INTENT',source,Date.parse('2027-01-02T11:00:00Z'))));\ncheck(refused(()=>canonicalEvidence({...env,payload:{...payload,expires_at:'2027-03-01T11:00:00+00:00'}},op,'LOCAL_DEVICE_INTENT',source,now)));\nreturn n;";
const run=new Function(pinless+'\n'+testBody);
assert.equal(run(),12);
assert.equal(createHash('sha256').update(src).digest('hex'),'7adc873a1e36350930338e5cdd494dd81f0012ea0b7c730e0d6922b04c8ca1fb');
console.log('D1_R2_CANONICAL_SOURCE_VECTORS_12_PASS');
// Active pin negative: real Node WebCrypto, unsigned synthetic envelope only.
// No private key, no browser/network/storage and never a positive signature claim.
let cryptoChecks=0;
const actualSubtle=globalThis.crypto.subtle;
const checkedCrypto={subtle:{digest:(...args)=>actualSubtle.digest(...args),
  importKey:(...args)=>actualSubtle.importKey(...args),
  verify:(...args)=>{cryptoChecks++;return actualSubtle.verify(...args)}}};
const verifyActive=new Function('location','isSecureContext','crypto',pinless+'\nreturn verifyR2SignedEnvelope;')(
  {origin:'https://iamina-review.vercel.app'},true,checkedCrypto);
const stamp=Date.now();
const iso=t=>new Date(t).toISOString().slice(0,19)+'+00:00';
const activeOp='00000000-0000-0000-0000-000000000001';
const activeRef='00000000-0000-0000-0000-000000000002';
const activeSource='a'.repeat(64);
const forged={payload:{version:1,reference:activeRef,operation:activeOp,
  owner_reference:'31424019-8b95-4b9e-8d35-3d9c1f91d930',scope:'PROTECTED_DEV',
  policy:'D1_R2_SYNTHETIC_B_30D',kind:'LOCAL_DEVICE_INTENT',outcome:'AUTHORIZED_DEVICE_SCOPE_ONLY',
  source_digest:activeSource,observed_at:iso(stamp-2000),expires_at:iso(stamp+60000)},signature:'00'.repeat(64)};
await assert.rejects(()=>verifyActive(forged,activeOp,'LOCAL_DEVICE_INTENT',activeSource));
await assert.rejects(()=>verifyActive(forged,activeOp,'STATUS_POSSESSION',activeSource));
await assert.rejects(()=>verifyActive(forged,activeOp,'LOCAL_DEVICE_INTENT','b'.repeat(64)));
assert.equal(cryptoChecks,1); // first reaches actual signature verification; other two fail earlier
console.log('D1_R2_ACTIVE_PIN_NEGATIVES_3_PASS');
