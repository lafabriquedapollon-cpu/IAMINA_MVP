// Native release PRF acquisition. No fixture issuer, global bridge, vault grant,
// or public raw-PRF accessor. Import ONLY in the trusted product composition.
// Host obtains native bearer from the already verified AuthService and password
// from that one explicit identity submission; neither is persisted by this module.
const toBase64Url = (buffer) => {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary)
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/g, '');
};

const fromBase64Url = (value) => {
  const normalized = value.replace(/-/g, '+').replace(/_/g, '/');
  const padded = normalized + '='.repeat((4 - (normalized.length % 4)) % 4);
  const binary = atob(padded);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes;
};

const randomBytes = (length) => {
  const bytes = new Uint8Array(length);
  crypto.getRandomValues(bytes);
  return bytes;
};

const concat = (...arrays) => {
  const length = arrays.reduce((sum, array) => sum + array.length, 0);
  const output = new Uint8Array(length);
  let offset = 0;
  for (const array of arrays) {
    output.set(array, offset);
    offset += array.length;
  }
  return output;
};

const bytesEqual = (a, b) => {
  if (a.length !== b.length) return false;
  let mismatch = 0;
  for (let i = 0; i < a.length; i += 1) mismatch |= a[i] ^ b[i];
  return mismatch === 0;
};

const sha256 = async (bytes) =>
  new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));

const readUint32 = (bytes, offset) =>
  ((bytes[offset] << 24) |
    (bytes[offset + 1] << 16) |
    (bytes[offset + 2] << 8) |
    bytes[offset + 3]) >>> 0;

const assertClientData = (clientDataJson, expectedType, expectedChallenge) => {
  const bytes = new Uint8Array(clientDataJson);
  let parsed;
  try {
    parsed = JSON.parse(new TextDecoder().decode(bytes));
  } catch (_) {
    throw new Error('client_data_invalid');
  }
  if (parsed.type !== expectedType) throw new Error('client_type_mismatch');
  if (parsed.challenge !== toBase64Url(expectedChallenge)) {
    throw new Error('challenge_mismatch');
  }
  if (parsed.origin !== location.origin || (parsed.crossOrigin !== undefined && parsed.crossOrigin !== false)) throw new Error('origin_mismatch');
  return bytes;
};

const inspectAuthenticatorData = async (authenticatorData, rpId) => {
  const bytes = new Uint8Array(authenticatorData);
  if (bytes.length < 37) throw new Error('authenticator_data_short');

  const expectedRpHash = await sha256(new TextEncoder().encode(rpId));
  if (!bytesEqual(bytes.slice(0, 32), expectedRpHash)) {
    throw new Error('rp_id_hash_mismatch');
  }

  const flags = bytes[32];
  const userPresent = (flags & 0x01) !== 0;
  const userVerified = (flags & 0x04) !== 0;
  if (!userPresent) throw new Error('user_presence_missing');
  if (!userVerified) throw new Error('user_verification_missing');

  return {
    bytes,
    signCount: readUint32(bytes, 33),
  };
};

const readDerLength = (bytes, cursor) => {
  if (cursor.index >= bytes.length) throw new Error('signature_der_invalid');
  const first = bytes[cursor.index++];
  if ((first & 0x80) === 0) return first;
  const count = first & 0x7f;
  if (count === 0 || count > 2 || cursor.index + count > bytes.length) {
    throw new Error('signature_der_invalid');
  }
  let value = 0;
  for (let i = 0; i < count; i += 1) value = (value << 8) | bytes[cursor.index++];
  return value;
};

const normalizeDerInteger = (bytes) => {
  let value = bytes;
  while (value.length > 32 && value[0] === 0) value = value.slice(1);
  if (value.length > 32) throw new Error('signature_der_invalid');
  const output = new Uint8Array(32);
  output.set(value, 32 - value.length);
  return output;
};

const derEcdsaToRaw = (signature) => {
  const bytes = new Uint8Array(signature);
  const cursor = { index: 0 };
  if (bytes[cursor.index++] !== 0x30) throw new Error('signature_der_invalid');
  const sequenceLength = readDerLength(bytes, cursor);
  if (cursor.index + sequenceLength !== bytes.length) {
    throw new Error('signature_der_invalid');
  }

  if (bytes[cursor.index++] !== 0x02) throw new Error('signature_der_invalid');
  const rLength = readDerLength(bytes, cursor);
  const rEnd = cursor.index + rLength;
  if (rEnd > bytes.length) throw new Error('signature_der_invalid');
  const r = normalizeDerInteger(bytes.slice(cursor.index, rEnd));
  cursor.index = rEnd;

  if (bytes[cursor.index++] !== 0x02) throw new Error('signature_der_invalid');
  const sLength = readDerLength(bytes, cursor);
  const sEnd = cursor.index + sLength;
  if (sEnd !== bytes.length) throw new Error('signature_der_invalid');
  const s = normalizeDerInteger(bytes.slice(cursor.index, sEnd));

  return concat(r, s);
};


const utf8 = new TextEncoder();
const require = (condition, code) => { if (!condition) throw new Error(code); };
const canonical = value => {
  require(typeof value === 'string' && /^[A-Za-z0-9_-]+$/.test(value), 'credential_invalid');
  const bytes = fromBase64Url(value);
  require(bytes.length > 0 && toBase64Url(bytes) === value, 'credential_invalid');
  return bytes;
};


const PRODUCT='/api/v1/d1/product/';
const ENROLL='/api/v1/d1/webauthn/enroll/';
const COUNTER_DB='iamina-d1-prf-counter-product-v1';
const COUNTER_STORE='credentials';
const R2_LOCAL_COUNTER_ERASURE_APPROVED=true;
const fail=()=>new Error('D1_PRODUCT_PRF_REFUSED');
const exact=(x,fields)=>x!==null&&typeof x==='object'&&!Array.isArray(x)&&
  Object.keys(x).length===fields.length&&fields.every(k=>Object.hasOwn(x,k));
const hex=x=>typeof x==='string'&&x.length===64&&/^[0-9a-f]{64}$/.test(x);
const hexBytes=b=>Array.from(b,x=>x.toString(16).padStart(2,'0')).join('');
const positive=x=>Number.isSafeInteger(x)&&x>0;
const uint32=x=>Number.isSafeInteger(x)&&x>=0&&x<=0xffffffff;
const must=x=>{if(!x)throw fail();};
const fields=['version','credentialId','publicKeySpki','rpId','origin','signCount'];
function credentialSnapshot(c){
  must(exact(c,fields)&&c.version===1&&c.origin===location.origin&&
    c.rpId===location.hostname&&uint32(c.signCount));
  must(typeof c.credentialId==='string'&&c.credentialId.length<=1366&&
    typeof c.publicKeySpki==='string'&&c.publicKeySpki.length<=342&&
    canonical(c.credentialId).length<=1024&&canonical(c.publicKeySpki).length<=256);
  return Object.freeze({...c});
}
const sameCredential=(a,b)=>!!a&&!!b&&fields.slice(0,-1).every(k=>a[k]===b[k]);
const counterValid=(r,c,owner)=>exact(r,[...fields,'owner','revision'])&&
  r.owner===owner&&sameCredential(r,c)&&positive(r.revision)&&uint32(r.signCount)&&r.signCount>=c.signCount;
async function counterTxn(c,owner,write,pending,work){
  pending();
  const db=await new Promise((resolve,reject)=>{
    const r=indexedDB.open(COUNTER_DB,1);let blocked=false;
    r.onupgradeneeded=()=>r.result.createObjectStore(COUNTER_STORE);
    r.onsuccess=()=>{if(blocked){r.result.close();return;}r.result.onversionchange=()=>r.result.close();resolve(r.result);};
    r.onblocked=()=>{blocked=true;reject(fail());};r.onerror=()=>reject(fail());
  });
  try{
    pending();
    const result=await new Promise((resolve,reject)=>{
      const tx=write?db.transaction(COUNTER_STORE,'readwrite',{durability:'strict'}):
        db.transaction(COUNTER_STORE,'readonly');
      let result;
      tx.oncomplete=()=>resolve(result);tx.onabort=()=>reject(fail());
      if(write&&tx.durability!=='strict'){tx.abort();return;}
      const store=tx.objectStore(COUNTER_STORE),get=store.get(c.credentialId);
      get.onsuccess=()=>{try{pending();result=work(get.result,store);}catch(_){tx.abort();}};
    });
    pending();return result;
  }finally{db.close();}
}
// Dormant, B-only counter removal following strict journal retirement/CAS.
// Never use on a failed open, missing counter or initial enrollment.
export async function eraseBTerminalCounter(credential,isCurrent){
  const pending=()=>must(R2_LOCAL_COUNTER_ERASURE_APPROVED&&
    location.origin==='https://iamina-review.vercel.app'&&document.visibilityState==='visible'&&
    typeof isCurrent==='function'&&isCurrent()===true);
  pending();const stored=credentialSnapshot(credential);
  await counterTxn(stored,201,true,pending,(actual,db)=>{
    pending();must(counterValid(actual,stored,201));db.delete(stored.credentialId);
  });
  await counterTxn(stored,201,false,pending,actual=>{pending();must(actual===undefined);});
  pending();return true;
}
async function postNative(path,body,token,pending){
  must([PRODUCT+'initial/begin',PRODUCT+'initial/finish',
    PRODUCT+'open/begin',PRODUCT+'open/finish',ENROLL+'begin',ENROLL+'finish'].includes(path));
  pending();
  const signal=new AbortController(),timer=setTimeout(()=>signal.abort(),6000);
  try{
    const response=await fetch(path,{method:'POST',credentials:location.origin==='https://iamina-review.vercel.app'?'same-origin':'omit',redirect:'error',
      cache:'no-store',signal:signal.signal,headers:{'Content-Type':'application/json',
        Authorization:'Bearer '+token},body:JSON.stringify(body)});
    pending();
    must(response.status===200&&response.url===location.origin+path&&
      response.headers.get('content-type')?.split(';')[0]==='application/json'&&response.body);
    const reader=response.body.getReader(),chunks=[];let size=0;
    try{
      for(;;){const {done,value}=await reader.read();pending();if(done)break;
        size+=value.length;must(size<=32768);chunks.push(value);}
    }finally{reader.releaseLock();}
    const bytes=new Uint8Array(size);let off=0;
    for(const chunk of chunks){bytes.set(chunk,off);off+=chunk.length;}
    pending();return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
  }catch(_){throw fail();}
  finally{clearTimeout(timer);signal.abort();}
}
function assertionEnvelope(assertion,id,handle){
  must(assertion instanceof PublicKeyCredential&&
    bytesEqual(new Uint8Array(assertion.rawId),id)&&assertion.id===toBase64Url(id));
  const r=assertion.response;
  const response={clientDataJSON:toBase64Url(r.clientDataJSON),
    authenticatorData:toBase64Url(r.authenticatorData),signature:toBase64Url(r.signature)};
  if(r.userHandle!==null&&r.userHandle!==undefined){
    must(bytesEqual(new Uint8Array(r.userHandle),handle));
    response.userHandle=toBase64Url(r.userHandle);
  }
  // Never serialize getClientExtensionResults(), PRF output or wrapping key.
  return toBase64Url(utf8.encode(JSON.stringify({id:assertion.id,
    rawId:assertion.id,type:'public-key',response})));
}
async function checkReceipt(r,{owner,token,ceremonyId,initial,id,spki}){
  must(exact(r,['productLifecycleVerified','admissionAuthorized','owner','profileAnchor',
    'origin','sessionDigest','credentialDigest','bindingDigest','ceremonyId','operationId','initialConsumedNow'])&&
    r.productLifecycleVerified===true&&r.admissionAuthorized===false&&r.owner===owner&&
    positive(r.profileAnchor)&&r.origin===location.origin&&r.ceremonyId===ceremonyId&&
    r.initialConsumedNow===initial&&[r.sessionDigest,r.credentialDigest,r.bindingDigest,r.operationId].every(hex));
  const digest=hexBytes(await sha256(utf8.encode(JSON.stringify([
    'IAMINA-D1-HTTP-SESSION-V1',location.origin,token]))));
  const bindingBytes=new Uint8Array(4+id.length+spki.length);
  new DataView(bindingBytes.buffer).setUint32(0,id.length);
  bindingBytes.set(id,4);bindingBytes.set(spki,4+id.length);
  must(r.sessionDigest===digest&&r.bindingDigest===hexBytes(await sha256(bindingBytes)));
  return Object.freeze({...r});
}

// Internal acquisition for the release-owned vault closure only. This result
// is NOT a D1RuntimeSession, must never cross Dart/JS UI, and cannot be used
// if the native guard retired. The trusted host immediately consumes it.
export async function acquireNativeProductPrf({
  credential,owner,nativeToken,password,initial,isPending,
}){
  let raw;
  const pending=()=>must(typeof isPending==='function'&&isPending()===true&&
    document.visibilityState==='visible');
  try{
    pending();
    must(globalThis.isSecureContext===true&&location.protocol==='https:'&&window.top===window&&
      globalThis.crypto?.subtle&&globalThis.indexedDB&&globalThis.PublicKeyCredential&&
      navigator.credentials&&positive(owner)&&typeof initial==='boolean'&&
      typeof nativeToken==='string'&&nativeToken.length<=4096&&
      /^iamina\.[A-Za-z0-9_.-]+:[A-Za-z0-9]+:[A-Za-z0-9_-]+$/.test(nativeToken)&&
      typeof password==='string'&&password.length>0&&password.length<=1024);
    const stored=credentialSnapshot(credential);
    const id=canonical(stored.credentialId),spki=canonical(stored.publicKeySpki);
    // Never attempt initial as fallback to missing/failed open. Intent must
    // come from the explicit release workflow, not from storage absence.
    const prior=await counterTxn(stored,owner,false,pending,r=>{
      if(initial){must(r===undefined);return undefined;}
      must(counterValid(r,stored,owner));return Object.freeze({...r});
    });
    const expected=prior?.signCount??stored.signCount;
    const path=PRODUCT+(initial?'initial':'open');
    const begin=await postNative(path+'/begin',{password},nativeToken,pending);
    password=null;pending();
    must(exact(begin,['ceremonyId','proofChallenge','userHandle','credentialId','admissionAuthorized'])&&
      hex(begin.ceremonyId)&&begin.admissionAuthorized===false&&
      begin.credentialId===stored.credentialId);
    const challenge=canonical(begin.proofChallenge),handle=canonical(begin.userHandle);
    must(challenge.length===32&&handle.length===32);
    const salt=await sha256(utf8.encode(JSON.stringify([
      'IAMINA-D1-PRF-WRAP-V1',owner,stored.origin,stored.rpId,stored.credentialId,
    ])));
    pending();
    const assertion=await navigator.credentials.get({publicKey:{
      challenge,rpId:stored.rpId,allowCredentials:[{type:'public-key',id,transports:['internal']}],
      userVerification:'required',timeout:30000,extensions:{prf:{eval:{first:salt}}},
    }});
    must(assertion instanceof PublicKeyCredential);
    const output=assertion.getClientExtensionResults()?.prf;
    if(output?.results?.first instanceof ArrayBuffer)raw=new Uint8Array(output.results.first);
    pending();
    must(bytesEqual(new Uint8Array(assertion.rawId),id));
    const response=assertion.response;
    const client=assertClientData(response.clientDataJSON,'webauthn.get',challenge);
    const auth=await inspectAuthenticatorData(response.authenticatorData,stored.rpId);
    pending();
    const clientHash=await sha256(client);
    const publicKey=await crypto.subtle.importKey('spki',spki,
      {name:'ECDSA',namedCurve:'P-256'},false,['verify']);
    pending();
    const verified=await crypto.subtle.verify({name:'ECDSA',hash:'SHA-256'},
      publicKey,derEcdsaToRaw(response.signature),concat(auth.bytes,clientHash));
    pending();
    must(verified&&uint32(auth.signCount)&&
      ((expected===0&&auth.signCount===0)||auth.signCount>expected)&&
      output?.enabled!==false&&raw?.length===32);
    // Key remains nonextractable and private. Finish uses precisely the SAME
    // assertion, not a second browser prompt or PRF-substitute.
    const material=await crypto.subtle.importKey('raw',raw,'HKDF',false,['deriveKey']);
    raw.fill(0);pending();
    const wrappingKey=await crypto.subtle.deriveKey({
      name:'HKDF',hash:'SHA-256',salt,info:utf8.encode('IAMINA-D1-PRF-AES-KW-256-V1'),
    },material,{name:'AES-KW',length:256},false,['wrapKey','unwrapKey']);
    pending();
    const receipt=await checkReceipt(await postNative(path+'/finish',{
      ceremonyId:begin.ceremonyId,assertion:assertionEnvelope(assertion,id,handle),
    },nativeToken,pending),{owner,token:nativeToken,ceremonyId:begin.ceremonyId,initial,id,spki});
    pending();
    // Native result is confirmed before local CAS. If a local write fails
    // after server consumption, do not recreate or reissue. Recovery or refusal.
    await counterTxn(stored,owner,true,pending,(actual,store)=>{
      if(initial){
        must(actual===undefined);
        store.add({...stored,owner,signCount:auth.signCount,revision:1},stored.credentialId);
      }else{
        must(counterValid(actual,stored,owner)&&actual.revision===prior.revision&&
          actual.signCount===prior.signCount&&actual.revision<Number.MAX_SAFE_INTEGER);
        store.put({...stored,owner,signCount:auth.signCount,revision:actual.revision+1},stored.credentialId);
      }
      return true;
    });
    pending();
    return Object.freeze({wrappingKey,receipt,binding:JSON.stringify([
      stored.credentialId,stored.publicKeySpki,stored.rpId,stored.origin,
    ])});
  }catch(_){throw fail();}
  finally{raw?.fill(0);password=null;nativeToken=null;}
}

// Explicit first native enrollment only. Never invoke on failed product open
// or missing local storage for an already registered account. Server performs
// the existing one-key registration and distinct assertion verification.
export async function enrollNativeProductCredential({owner,nativeToken,password,isPending,onDiagnostic}){
  const diagnostic=typeof onDiagnostic==='function';
  const pending=()=>must(typeof isPending==='function'&&isPending()===true&&
    document.visibilityState==='visible');
  let stage='PREPARE',transport='UNKNOWN';
  // Null/absent attachment is a compliant browser representation; an
  // explicitly cross-platform attachment is never accepted in Review.
  const platformCompatible=c=>c.authenticatorAttachment==null||
    c.authenticatorAttachment==='platform';
  try{
    pending();must(isSecureContext===true&&location.protocol==='https:'&&window.top===window&&
      globalThis.crypto?.subtle&&globalThis.PublicKeyCredential&&navigator.credentials&&positive(owner)&&
      typeof nativeToken==='string'&&nativeToken.length<=4096&&
      /^iamina\.[A-Za-z0-9_.-]+:[A-Za-z0-9]+:[A-Za-z0-9_-]+$/.test(nativeToken)&&
      typeof password==='string'&&password.length>0&&password.length<=1024);
    stage='BEGIN';
    const begin=await postNative(ENROLL+'begin',{password},nativeToken,pending);
    password=null;pending();
    must(exact(begin,['ceremonyId','createChallenge','proofChallenge','userHandle',
      'credentialId','admissionAuthorized'])&&hex(begin.ceremonyId)&&
      begin.credentialId===null&&begin.admissionAuthorized===false);
    const challenge=canonical(begin.createChallenge),proofChallenge=canonical(begin.proofChallenge),
      handle=canonical(begin.userHandle);
    must(challenge.length===32&&proofChallenge.length===32&&handle.length===32&&
      !bytesEqual(challenge,proofChallenge));
    stage='CREATE';
    const registration=await navigator.credentials.create({publicKey:{
      challenge,rp:{id:location.hostname,name:'IAMINA'},user:{id:handle,
        name:'IAMINA '+String(owner),displayName:'IAMINA'},
      pubKeyCredParams:[{type:'public-key',alg:-7}],timeout:30000,
      authenticatorSelection:{authenticatorAttachment:'platform',residentKey:'required',
        requireResidentKey:true,userVerification:'required'},
      attestation:'none',extensions:{prf:{}},
    }});
    stage='CREATE_RESULT';
    pending();must(registration instanceof PublicKeyCredential);
    if(diagnostic)must(platformCompatible(registration));
    const id=new Uint8Array(registration.rawId),r=registration.response;
    must(id.length>0&&id.length<=1024&&registration.id===toBase64Url(id)&&
      typeof r.getPublicKey==='function'&&r.getPublicKeyAlgorithm()===-7);
    const spki=new Uint8Array(r.getPublicKey());
    must(spki.length>0&&spki.length<=256);
    assertClientData(r.clientDataJSON,'webauthn.create',challenge);
    const registrationWire=toBase64Url(utf8.encode(JSON.stringify({
      id:registration.id,rawId:registration.id,type:'public-key',
      response:{clientDataJSON:toBase64Url(r.clientDataJSON),
        attestationObject:toBase64Url(r.attestationObject)},
    })));
    // transports is an optional discovery hint, not an identity constraint.
    // Preserve internal if actually reported; otherwise omit the unavailable
    // hint, never advertise a different one. Exact ID, RP, UV, signature stay.
    if(diagnostic&&typeof r.getTransports==='function'){
      try{
        const actual=r.getTransports();
        if(Array.isArray(actual))transport=actual.includes('internal')?'INTERNAL':'NO_INTERNAL';
      }catch(_){/* Optional hint unavailable; no fallback credential. */}
    }
    const descriptor={type:'public-key',id,
      ...(!diagnostic||transport==='INTERNAL'?{transports:['internal']}:{})};
    stage='GET';
    const assertion=await navigator.credentials.get({publicKey:{
      challenge:proofChallenge,rpId:location.hostname,allowCredentials:[descriptor],
      userVerification:'required',timeout:30000,
    }});
    stage='GET_RESULT';
    pending();must(assertion instanceof PublicKeyCredential&&bytesEqual(new Uint8Array(assertion.rawId),id));
    if(diagnostic)must(platformCompatible(assertion));
    stage='LOCAL_VERIFY';
    const a=assertion.response,client=assertClientData(a.clientDataJSON,'webauthn.get',proofChallenge);
    const auth=await inspectAuthenticatorData(a.authenticatorData,location.hostname);
    const clientHash=await sha256(client);
    const publicKey=await crypto.subtle.importKey('spki',spki,
      {name:'ECDSA',namedCurve:'P-256'},false,['verify']);
    pending();must(await crypto.subtle.verify({name:'ECDSA',hash:'SHA-256'},
      publicKey,derEcdsaToRaw(a.signature),concat(auth.bytes,clientHash)));
    pending();
    stage='FINISH';
    const result=await postNative(ENROLL+'finish',{ceremonyId:begin.ceremonyId,
      registration:registrationWire,assertion:assertionEnvelope(assertion,id,handle)},
      nativeToken,pending);
    stage='FINISH_RESULT';
    pending();must(exact(result,['proofVerified','admissionAuthorized'])&&
      result.proofVerified===true&&result.admissionAuthorized===false);
    // Public credential metadata only; store by real owner in the trusted
    // product credential store after native generation is rechecked.
    return Object.freeze({version:1,credentialId:toBase64Url(id),publicKeySpki:toBase64Url(spki),
      rpId:location.hostname,origin:location.origin,signCount:auth.signCount});
  }catch(error){
    if(diagnostic){
      // Fixed enums only. Never serialize exception text, public credential
      // identifier, user handle, token, password, signature or provider.
      let reason='OTHER';
      try{
        if(document.visibilityState!=='visible')reason='VISIBILITY';
        else if(typeof isPending!=='function'||isPending()!==true)reason='SESSION';
        else if(error?.name==='NotAllowedError')reason='NOT_ALLOWED';
        else if(error?.name==='AbortError')reason='ABORT';
        else if(error?.name==='SecurityError')reason='SECURITY';
        else if(error?.name==='InvalidStateError')reason='INVALID_STATE';
      }catch(_){/* No arbitrary exception content. */}
      try{onDiagnostic('D1_ENROLL/'+stage+'/'+reason+'/'+transport);}catch(_){}
    }
    throw fail();
  }
  finally{password=null;nativeToken=null;}
}
