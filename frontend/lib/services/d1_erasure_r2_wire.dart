// R2 protected synthetic B erasure wire, source-only. No HTTP, storage or issuer.
import 'dart:convert';
import 'dart:js_interop';

const kD1R2ErasureUiApproved=false;
const d1R2Origin='https://iamina-review.vercel.app';
const d1R2Scope='PROTECTED_DEV';
const d1R2Backup='RETAINED_RECOVERY_ONLY_NO_RESTORE';
const d1R2Confirmation='ERASE_SYNTHETIC_B_ONLY';
const d1R2ErasePath='/api/v1/account/rights/erase';
const d1R2StatusPath='/api/v1/account/rights/erase-status';
const d1R2EvidencePath='/api/v1/account/rights/erase-evidence';
const d1R2StatusPossession='STATUS_POSSESSION';
const d1R2DeviceIntent='LOCAL_DEVICE_INTENT';
const d1R2LocalObserved='LOCAL_B_DISPOSITION';
const d1R2AUnchanged='LOCAL_A_UNCHANGED';
const d1R2EvidenceKinds={d1R2StatusPossession,d1R2DeviceIntent,d1R2LocalObserved};
@JS('iaminaD1R2VerifySignedEvidence')
external JSPromise<JSString> _verifyR2SignedEvidence(JSString raw,JSString operation,JSString kind,JSString source);
const d1R2Prepare='prepare';
const d1R2Custody='custody';
const d1R2LocalDisposition='local-disposition';

bool _exact(Map<String,dynamic> v,Set<String> keys)=>
    v.length==keys.length&&v.keys.every(keys.contains);
bool d1R2Uuid(dynamic value)=>value is String&&
    value!='00000000-0000-0000-0000-000000000000'&&
    RegExp(r'^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$').hasMatch(value);
bool d1R2Token(dynamic value)=>value is String&&RegExp(r'^[a-f0-9]{64}$').hasMatch(value);
bool d1R2Password(String value)=>value.isNotEmpty&&value.length<=1024;
Never _refuse()=>throw const FormatException('R2_WIRE_REFUSED');

Map<String,dynamic> d1R2PrepareBody(String password,bool confirmed){
  if(!confirmed||!d1R2Password(password))_refuse();
  return {'action':d1R2Prepare,'password':password,'confirmation':d1R2Confirmation};
}
Map<String,dynamic> d1R2StatusBody(String operation,String capability){
  if(!d1R2Uuid(operation)||!d1R2Token(capability))_refuse();
  return {'operation':operation,'status_capability':capability};
}
class D1R2Pending {
  final String operation;
  final String capability;
  const D1R2Pending._(this.operation,this.capability);
  static D1R2Pending parse(Map<String,dynamic> v){
    if(!_exact(v,{'operation','status','scope','status_capability','backup_disposition'})||
        v['status']!='PENDING'||v['scope']!=d1R2Scope||v['backup_disposition']!=d1R2Backup||
        !d1R2Uuid(v['operation'])||!d1R2Token(v['status_capability']))_refuse();
    return D1R2Pending._(v['operation'] as String,v['status_capability'] as String);
  }
}
enum D1R2Status { pending, reviewRequired, completed }
D1R2Status d1R2ParseStatus(Map<String,dynamic> v){
  if(!_exact(v,{'status','scope','backup_disposition','retention_days'})||
      v['scope']!=d1R2Scope||v['backup_disposition']!=d1R2Backup||
      v['retention_days'] is! int||v['retention_days']!=30)_refuse();
  return switch(v['status']){
    'PENDING'=>D1R2Status.pending,
    'REVIEW_REQUIRED'=>D1R2Status.reviewRequired,
    'COMPLETED'=>D1R2Status.completed,
    _=>_refuse(),
  };
}
// Exact future route shape, no evidence issuer; caller must possess an opaque
// receipt provided by the independently verified private receipt adapter.
// No concrete subtype or constructor call is approved in this candidate.
final class D1R2TrustedEvidence {
  final String operation,reference,kind,sourceDigest,_raw;
  final DateTime _expires;
  final bool Function() _current;
  const D1R2TrustedEvidence._(this.operation,this.reference,this.kind,
    this.sourceDigest,this._raw,this._expires,this._current);
  bool get current=>_current()&&DateTime.now().toUtc().isBefore(_expires);
  String get action=>switch(kind){
    d1R2StatusPossession=>d1R2Custody,d1R2LocalObserved=>d1R2LocalDisposition,_=>_refuse(),
  };
  // Signed evidence only, never a private key or raw user proof. The local
  // controller independently reverifies this envelope before any effect.
  String get signedLocalIntent {
    if(kind!=d1R2DeviceIntent||!current)_refuse();
    return _raw;
  }
  static Future<D1R2TrustedEvidence> verify(Map<String,dynamic> envelope,
      String operation,String kind,bool Function() current,{String? expectedSource}) async {
    if(!kD1R2ErasureUiApproved||!current()||!d1R2Uuid(operation)||
        !d1R2EvidenceKinds.contains(kind)||
        (kind==d1R2DeviceIntent&&!d1R2Token(expectedSource)))_refuse();
    final raw=jsonEncode(envelope);
    if(raw.length>8192)_refuse();
    final checked=(_verifyR2SignedEvidence(raw.toJS,operation.toJS,kind.toJS,
      (expectedSource??'').toJS).toDart);
    final v=jsonDecode((await checked).toDart);
    if(!current()||v is! Map<String,dynamic>||!_exact(v,{'reference','operation','kind','sourceDigest','expiresAt'})||
        v['operation']!=operation||v['kind']!=kind||!d1R2Uuid(v['reference'])||
        !d1R2Token(v['sourceDigest'])||(expectedSource!=null&&v['sourceDigest']!=expectedSource)||
        v['expiresAt'] is! String)_refuse();
    final expires=DateTime.tryParse(v['expiresAt'] as String);
    if(expires==null||!DateTime.now().toUtc().isBefore(expires))_refuse();
    return D1R2TrustedEvidence._(operation,v['reference'] as String,kind,
      v['sourceDigest'] as String,raw,expires,current);
  }
}
Map<String,dynamic> d1R2EvidenceReadBody(String password,String operation,String kind){
  if(!d1R2Password(password)||!d1R2Uuid(operation)||!d1R2EvidenceKinds.contains(kind))_refuse();
  return {'operation':operation,'password':password,'kind':kind};
}
Map<String,dynamic> d1R2EvidenceBody(String password,D1R2TrustedEvidence receipt){
  if(!kD1R2ErasureUiApproved||!receipt.current||!d1R2Password(password)||
      !d1R2Uuid(receipt.operation)||!d1R2Uuid(receipt.reference)||
      !{d1R2Custody,d1R2LocalDisposition}.contains(receipt.action))_refuse();
  return {'action':receipt.action,'password':password,'operation':receipt.operation,'receipt':receipt.reference};
}
String d1R2ParseEvidenceResponse(String action,Map<String,dynamic> v){
  final expected=action==d1R2Custody?'PENDING_LOCAL':
    action==d1R2LocalDisposition?'PENDING_TERMINAL':_refuse();
  if(!_exact(v,{'status','scope'})||v['scope']!=d1R2Scope||v['status']!=expected)_refuse();
  return expected;
}
