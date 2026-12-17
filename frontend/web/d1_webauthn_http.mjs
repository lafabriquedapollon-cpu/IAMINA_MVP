// Native-account WebAuthn proof only. No storage, PRF secret, grant or lease.
// A caller must supply its current native bearer and lifecycle predicate.
// This module is not installed globally or activated by main.dart.
const fail=()=>new Error('D1_WEBAUTHN_CLIENT_REFUSED');
const require=ok=>{if(!ok)throw fail();};
const HEX=/^[0-9a-f]{64}$/;
const enc=new TextEncoder();
const b64=value=>{
  require(value instanceof ArrayBuffer || ArrayBuffer.isView(value));
  const bytes=value instanceof ArrayBuffer?new Uint8Array(value):
    new Uint8Array(value.buffer,value.byteOffset,value.byteLength);
  let text='';
  for(let i=0;i<bytes.length;i+=8192)text+=String.fromCharCode(...bytes.subarray(i,i+8192));
  return btoa(text).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/g,'');
};
function raw(value,max){
  require(typeof value==='string'&&value.length>0&&value.length<=Math.ceil(max*4/3)&&
          /^[A-Za-z0-9_-]+$/.test(value));
  const bytes=Uint8Array.from(atob(value.replace(/-/g,'+').replace(/_/g,'/')+
    '='.repeat((4-value.length%4)%4)),x=>x.charCodeAt(0));
  require(bytes.length<=max&&b64(bytes)===value);
  return bytes;
}
function keys(value,expected){
  return value!==null&&typeof value==='object'&&!Array.isArray(value)&&
    Object.keys(value).length===expected.length&&expected.every(k=>Object.hasOwn(value,k));
}
function credentialWire(value,creation){
  require(value instanceof PublicKeyCredential&&value.type==='public-key'&&
    value.id===b64(value.rawId)&&raw(value.id,1024).length>0);
  const r=value.response;
  const response=creation?{
    clientDataJSON:b64(r.clientDataJSON),attestationObject:b64(r.attestationObject),
  }:{
    clientDataJSON:b64(r.clientDataJSON),authenticatorData:b64(r.authenticatorData),
    signature:b64(r.signature),userHandle:r.userHandle===null?null:b64(r.userHandle),
  };
  const bytes=enc.encode(JSON.stringify({id:value.id,rawId:value.id,type:value.type,response}));
  require(bytes.length<=32768);
  return b64(bytes);
}
function options(value,enrollment){
  require(keys(value,['ceremonyId','createChallenge','proofChallenge','userHandle',
                     'credentialId','admissionAuthorized'])&&value.admissionAuthorized===false&&
          typeof value.ceremonyId==='string'&&HEX.test(value.ceremonyId));
  const proof=raw(value.proofChallenge,32),handle=raw(value.userHandle,32);
  require(proof.length===32&&handle.length===32);
  if(enrollment){
    const create=raw(value.createChallenge,32);
    require(create.length===32&&value.createChallenge!==value.proofChallenge&&value.credentialId===null);
    return {...value,proof,handle,create};
  }
  require(value.createChallenge===null);
  return {...value,proof,handle,credential:raw(value.credentialId,1024)};
}
async function boundedJson(response){
  require(response.body&&response.headers.get('content-type')?.split(';')[0]==='application/json');
  const reader=response.body.getReader(),decoder=new TextDecoder('utf-8',{fatal:true});
  let size=0,text='';
  try{
    while(true){
      const {done,value}=await reader.read();
      if(done)break;
      size+=value.byteLength;
      require(size<=8192);
      text+=decoder.decode(value,{stream:true});
    }
    return JSON.parse(text+decoder.decode());
  }finally{
    try{await reader.cancel();}catch(_){}
    reader.releaseLock();
  }
}
export function createNativeWebAuthnProof({origin,isPending}){
  const live=()=>require(isSecureContext&&location.protocol==='https:'&&
    location.origin===origin&&location.port===''&&window.top===window&&
    typeof isPending==='function'&&isPending()===true&&navigator.credentials&&
    document.visibilityState==='visible');
  let busy=false;
  async function post(action,body,token){
    live();
    const url=origin+'/api/v1/d1/webauthn/'+action;
    const serialized=JSON.stringify(body);
    require(enc.encode(serialized).length<=(action.endsWith('/finish')?98304:4096));
    const response=await fetch(url,{method:'POST',credentials:'omit',redirect:'error',
      cache:'no-store',headers:{'Content-Type':'application/json','Authorization':'Bearer '+token},
      body:serialized,signal:AbortSignal.timeout(12000)});
    live();require(response.status===200&&response.url===url);
    const result=await boundedJson(response);live();return result;
  }
  async function get(opts,id){
    live();
    const value=await navigator.credentials.get({
      publicKey:{challenge:opts.proof,rpId:location.hostname,
        allowCredentials:[{type:'public-key',id:raw(id,1024)}],
        userVerification:'required',timeout:30000},
      signal:AbortSignal.timeout(35000),
    });
    live();require(value instanceof PublicKeyCredential&&value.id===id);
    return value;
  }
  async function run(enrollment,token,password){
    require(!busy);busy=true;
    try{
      live();require(typeof token==='string'&&/^iamina\.[A-Za-z0-9_.:-]+$/.test(token)&&
        token.length<=4096&&typeof password==='string'&&password.length>0&&password.length<=1024);
      const scope=enrollment?'enroll':'assert';
      const q=options(await post(scope+'/begin',{password},token),enrollment);
      password=null;
      let registration=null,id=q.credentialId,spki=null;
      if(enrollment){
        const value=await navigator.credentials.create({
          publicKey:{challenge:q.create,rp:{id:location.hostname,name:'IAMINA'},
            user:{id:q.handle,name:q.userHandle,displayName:'IAMINA'},
            pubKeyCredParams:[{type:'public-key',alg:-7}],attestation:'none',
            authenticatorSelection:{authenticatorAttachment:'platform',residentKey:'required',
                                    userVerification:'required'},timeout:30000,extensions:{prf:{}}},
          signal:AbortSignal.timeout(35000),
        });
        live();
        // PRF must be advertised for this future vault credential. This is not
        // proof that PRF derived the right secret or that a vault is authorized.
        require(value instanceof PublicKeyCredential&&value.response.getPublicKeyAlgorithm()===-7&&
                value.getClientExtensionResults()?.prf?.enabled===true);
        id=value.id;spki=b64(value.response.getPublicKey());
        require(raw(spki,256).length>0);
        registration=credentialWire(value,true);
      }
      const a=await get(q,id);
      const auth=new Uint8Array(a.response.authenticatorData);
      require(auth.length>=37&&(auth[32]&5)===5);
      const count=new DataView(auth.buffer,auth.byteOffset,auth.byteLength).getUint32(33,false);
      const data={ceremonyId:q.ceremonyId,assertion:credentialWire(a,false)};
      if(enrollment)data.registration=registration;
      const result=await post(scope+'/finish',data,token);
      require(keys(result,['proofVerified','admissionAuthorized'])&&
              result.proofVerified===true&&result.admissionAuthorized===false);
      live();
      // Public metadata only. Caller must not persist or grant until the
      // separate PRF/cutover workflow has validated all remaining gates.
      return Object.freeze({proofVerified:true,admissionAuthorized:false,
        credentialId:id,signCount:count,
        ...(enrollment?{credential:Object.freeze({version:1,credentialId:id,publicKeySpki:spki,
          rpId:location.hostname,origin,signCount:count}),prfAdvertised:true}:{})});
    }catch(_){throw fail();}
    finally{busy=false;}
  }
  return Object.freeze({enroll:(token,password)=>run(true,token,password),
                        assert:(token,password)=>run(false,token,password)});
}
