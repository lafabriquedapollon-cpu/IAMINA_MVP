// Qualification-only cross-runtime witness: no HTTP, storage, raw PRF,
// production key, grant or runtime admission. All artifacts are synthetic.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {webcrypto} from 'node:crypto';
import {createSignedProvisioningAuthority} from './d1_prf_provision_authority_candidate.mjs';
const {subtle}=webcrypto;
const p=JSON.parse(readFileSync(0,'utf8'));
const e=p.expected;
const enc=new TextEncoder();
const bytes=s=>Buffer.from(s,'hex');
const hex=b=>Buffer.from(b).toString('hex');
const id=s=>typeof s==='string'&&/^[0-9a-f]{64}$/.test(s);
const key=await subtle.importKey('spki',Buffer.from(p.issuerSpki,'base64'),
  {name:'ECDSA',namedCurve:'P-256'},false,['verify']);
const requireOk=x=>{if(!x)throw new Error('qualification artifact refused');};
function parse(raw,n){
  requireOk(typeof raw==='string'&&raw.length<=4096&&/^[\x20-\x7e]+$/.test(raw));
  const a=JSON.parse(raw);
  requireOk(Array.isArray(a)&&a.length===n&&JSON.stringify(a)===raw);
  return a;
}
async function sig(key,raw,signature){
  requireOk(typeof signature==='string'&&/^[0-9a-f]{128}$/.test(signature));
  requireOk(await subtle.verify({name:'ECDSA',hash:'SHA-256'},key,bytes(signature),enc.encode(raw)));
}
// Test-only validation against independently supplied fixture expectations.
// The return value is a boolean observation, not an admission capability.
async function witness(input,expected,issuer=key){
  requireOk(input.qualificationRedeemed===true&&input.admissionAuthorized===false);
  const t=parse(input.ticket,11),r=parse(input.receipt,13);
  requireOk(t[0]==='IAMINA-D1-NATIVE-PROVISION-QUALIFICATION-V2'&&
    r[0]==='IAMINA-D1-NATIVE-PROVISION-QUALIFICATION-REDEEMED-V2');
  const common=[expected.owner,expected.profile,expected.origin,expected.session,expected.credential];
  requireOk(common.every((v,i)=>t[i+1]===v&&r[i+1]===v));
  requireOk(t[6]===expected.birth&&r[7]===expected.birth&&r[6]===expected.binding);
  requireOk(id(t[7])&&id(r[10])&&t[7]!==r[10]&&id(t[8])&&
    t[8]===expected.operation&&r[8]===expected.operation);
  requireOk(r[9]===hex(await subtle.digest('SHA-256',enc.encode(input.ticket))));
  requireOk([t[9],t[10],r[11],r[12]].every(Number.isSafeInteger)&&
    t[9]<=r[11]&&r[11]<r[12]&&r[12]===t[10]&&t[10]===expected.expires&&
    t[10]-t[9]===60000);
  await sig(issuer,input.ticket,input.ticketSignature);
  await sig(issuer,input.receipt,input.receiptSignature);
  return true;
}
assert.equal(await witness(p,e),true);
for(const [field,value] of Object.entries({owner:e.owner+1,profile:e.profile+1,
  origin:'https://wrong.example.invalid',session:'0'.repeat(64),credential:'0'.repeat(64),
  binding:'0'.repeat(64),birth:'0'.repeat(64),operation:'0'.repeat(64),expires:e.expires+1})){
  await assert.rejects(()=>witness(p,{...e,[field]:value}));
}
const mutate=(s,i,value)=>{const a=JSON.parse(s);a[i]=value;return JSON.stringify(a);};
for(const delta of [{admissionAuthorized:true},{qualificationRedeemed:false},
  {receipt:mutate(p.receipt,0,'IAMINA-D1-FRESH-PROVISION-V1')},
  {receipt:mutate(p.receipt,10,JSON.parse(p.ticket)[7])},
  {ticketSignature:'00'.repeat(64)},{receiptSignature:'00'.repeat(64)}]){
  await assert.rejects(()=>witness({...p,...delta},e));
}
const wrong=await subtle.generateKey({name:'ECDSA',namedCurve:'P-256'},false,['sign','verify']);
await assert.rejects(()=>witness(p,e,wrong.publicKey));
// V1 fixture issuer has a deliberately different ticket domain and schema.
// A valid V2 signature must not be interpreted as a V1 vault grant.
if(!globalThis.CryptoKey)globalThis.CryptoKey=webcrypto.CryptoKey;
globalThis.location=new URL(e.origin);
const v1Context={owner:900001,binding:JSON.stringify(['fixture-id','fixture-spki',location.hostname,location.origin]),
  epoch:1,generation:1,nonce:'1'.repeat(64)};
let redemptions=0;
const legacy=createSignedProvisioningAuthority({verificationKey:key,redeem:async()=>{redemptions++;return true;}});
for(const [ticket,signature] of [[p.ticket,p.ticketSignature],[p.receipt,p.receiptSignature]]){
  await assert.rejects(()=>legacy.authorize({ticket,signature:new Uint8Array(bytes(signature))},v1Context,()=>true));
}
assert.equal(redemptions,0);
console.log('D1_NATIVE_RECEIPT_INTEROP_PASS: signed V2 ticket/receipt, independent bindings, tamper/foreign issuer and V1 grant refused');
