// Product-release-only entry, imported before the Flutter bootstrap.
// This one-shot controller is returned to the trusted Dart host, never placed
// in the global bridge API. The bridge itself exposes opaque operations only.
import {createProductReleaseBridge} from './d1_product_release_bridge.mjs';
import {enrollNativeProductCredential} from './d1_product_prf_native.mjs';

let issued=false;
const fail=()=>new Error('D1_PRODUCT_BRIDGE_UNAVAILABLE');
const require=x=>{if(!x)throw fail();};
const pos=x=>Number.isSafeInteger(x)&&x>0;
const uint=x=>Number.isSafeInteger(x)&&x>=0;
const hex=x=>typeof x==='string'&&x.length===64&&/^[0-9a-f]{64}$/.test(x);
const native=x=>typeof x==='string'&&x.length<=4096&&
  /^iamina\.[A-Za-z0-9_.-]+:[A-Za-z0-9]+:[A-Za-z0-9_-]+$/.test(x);

function install(){
  require(!issued&&isSecureContext===true&&location.protocol==='https:'&&window.top===window&&
    !Object.hasOwn(globalThis,'iaminaD1PrfBridge'));
  let pendingContext=null;
  const clear=()=>{pendingContext=null;};
  const bridge=createProductReleaseBridge({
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
  const enroll=async(owner,nativeToken,password,isCurrent)=>{
    require(pendingContext===null&&pos(owner)&&native(nativeToken)&&
      typeof password==='string'&&password.length>0&&password.length<=1024&&
      typeof isCurrent==='function'&&isCurrent()===true);
    return JSON.stringify(await enrollNativeProductCredential({
      owner,nativeToken,password,isPending:isCurrent,
    }));
  };
  document.addEventListener('visibilitychange',()=>{if(document.visibilityState!=='visible')clear();});
  document.addEventListener('freeze',clear);window.addEventListener('pagehide',clear);
  return Object.freeze({prepare,clear,enroll});
}
Object.defineProperty(globalThis,'iaminaInstallProductReleaseBridge',{
  value:install,writable:false,configurable:false,
});
