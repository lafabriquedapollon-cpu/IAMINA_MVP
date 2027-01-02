// Private trusted product composition. Not a guest widget, login alternative,
// vault authority, storage provider or synthetic entry. AppLock/D1Runtime
// must still perform their ordinary proof/lease admission after prepare().
import 'dart:js_interop';

import 'app_lock_authenticator.dart';
import 'auth_service.dart';
import 'd1_product_credential_store.dart';
import 'd1_erasure_r2_wire.dart';
import 'dart:convert';

@JS('iaminaInstallProductReleaseBridge')
external _ProductReleaseController _install();

extension type _ProductReleaseController(JSObject _) implements JSObject {
  external JSBoolean prepare(JSNumber owner, JSNumber epoch, JSNumber generation,
      JSString nativeToken, JSString password, JSBoolean initial, JSFunction isCurrent);
  external void clear();
  external JSPromise<JSString> prepareTerminalDevice(JSNumber owner,JSNumber epoch,
      JSNumber generation,JSString credentialJson,JSString operation,JSFunction isCurrent);
  external JSPromise<JSString> probeTerminalDisposition(JSNumber owner,JSNumber epoch,
      JSNumber generation,JSFunction isCurrent);
  external JSPromise<JSString> eraseTerminalLocal(JSNumber owner,JSNumber epoch,
      JSNumber generation,JSString credentialJson,JSString operation,
      JSString signedIntent,JSBoolean confirmed,JSFunction isCurrent);
  external JSPromise<JSString> enroll(JSNumber owner, JSString nativeToken,
      JSString password, JSFunction isCurrent, JSFunction? onDiagnostic);
}

final class D1ProductNativeHostContext {
  final AuthService _auth;
  final _ProductReleaseController _controller;
  D1ProductNativeHostContext(this._auth) : _controller = _install() {
    _auth.addAdmissionTransitionListener(clear);
  }

  static final _nativeBearer = RegExp(
    r'^iamina\.[A-Za-z0-9_.-]+:[A-Za-z0-9]+:[A-Za-z0-9_-]+$',
  );

  Future<({int owner,int epoch,int generation,String token})> _binding() async {
    final owner=_auth.boundNativeAccountId;
    final generation=_auth.verifiedNativeAdmissionGeneration;
    final epoch=AuthService.authEpoch;
    if(owner==null||generation==null) {
      throw const AppLockException('vault_prf_possession_refused');
    }
    final token=await (kD1ProtectedNativeContinuationEnabled
        ? _auth.getProtectedProductNativeBearer() : _auth.getIdToken());
    if(token==null||!_nativeBearer.hasMatch(token)||
       !_current(owner,epoch,generation)) {
      throw const AppLockException('vault_prf_possession_refused');
    }
    return (owner:owner,epoch:epoch,generation:generation,token:token);
  }

  bool _current(int owner,int epoch,int generation) =>
      _auth.boundNativeAccountId==owner &&
      _auth.verifiedNativeAdmissionGeneration==generation &&
      AuthService.authEpoch==epoch;

  /// Invoke from the same explicit native identity submission and chosen
  /// lifecycle before D1RuntimeAdmission.admit(); never auto-select initial
  /// based on a failed open or missing browser state.
  Future<void> prepare(String password,{required bool initial}) async {
    final b=await _binding();
    final current=(()=>_current(b.owner,b.epoch,b.generation).toJS).toJS;
    if(!_controller.prepare(b.owner.toJS,b.epoch.toJS,b.generation.toJS,
        b.token.toJS,password.toJS,initial.toJS,current).toDart) {
      throw const AppLockException('vault_prf_possession_refused');
    }
    if(!_current(b.owner,b.epoch,b.generation)) {
      _controller.clear();
      throw const AppLockException('vault_prf_possession_refused');
    }
  }

  /// Explicit first native passkey setup only. The caller MUST persist this
  /// public credential metadata in the real owner's product-scoped storage
  /// after verifying generation, and must not use it to recover a lost vault.
  Future<({AppLockCredential credential,int owner,int epoch,int generation})> enrollFresh(String password,
      {void Function(String)? onDiagnostic}) async {
    final b=await _binding();
    final current=(()=>_current(b.owner,b.epoch,b.generation).toJS).toJS;
    final allowed=RegExp(r'^D1_ENROLL/(PREPARE|BEGIN|CREATE|CREATE_RESULT|GET|GET_RESULT|LOCAL_VERIFY|FINISH|FINISH_RESULT)/(OTHER|VISIBILITY|SESSION|NOT_ALLOWED|ABORT|SECURITY|INVALID_STATE)/(UNKNOWN|INTERNAL|NO_INTERNAL)$');
    final JSFunction? report=kD1ProtectedNativeContinuationEnabled&&onDiagnostic!=null
      ? ((JSString value){
          final code=value.toDart;
          if(allowed.hasMatch(code))onDiagnostic?.call(code);
        }).toJS:null;
    final raw=(await _controller.enroll(b.owner.toJS,b.token.toJS,
        password.toJS,current,report).toDart).toDart;
    if(!_current(b.owner,b.epoch,b.generation)) {
      throw const AppLockException('vault_prf_possession_refused');
    }
    return (credential:AppLockCredential.decode(raw),owner:b.owner,
      epoch:b.epoch,generation:b.generation);
  }

  // Source-only gate. No route wire/receipt issuer exists; host must not
  // offer or call erasure now. This method only observes this browser's local
  // disposition and returns no authoritative server receipt reference.
  static const r2TerminalLocalAvailable=true;
  Future<Map<String,String>> prepareTerminalDeviceB(D1ProductCredentialStore credentials,String operation) async {
    if(!r2TerminalLocalAvailable||!kD1R2ErasureUiApproved||!d1R2Uuid(operation)||Uri.base.origin!=d1R2Origin){
      throw const AppLockException('vault_prf_possession_refused');
    }
    final b=await _binding();
    if(b.owner!=201)throw const AppLockException('vault_prf_possession_refused');
    final raw=await credentials.readVerifiedRaw();
    if(raw==null||!_current(b.owner,b.epoch,b.generation))throw const AppLockException('vault_prf_possession_refused');
    final current=(()=>_current(b.owner,b.epoch,b.generation).toJS).toJS;
    final out=jsonDecode((await _controller.prepareTerminalDevice(b.owner.toJS,b.epoch.toJS,
        b.generation.toJS,raw.toJS,operation.toJS,current).toDart).toDart);
    if(!_current(b.owner,b.epoch,b.generation)||out is! Map<String,dynamic>||out.length!=9||
        out['operation']!=operation||!d1R2Token(out['deviceNonce'])||!d1R2Token(out['sourceDigest'])||!d1R2Token(out['snapshotDigest'])||
        out['diagnosticBuild']!='F12_IDB_DIAG_R1'||
        !{'ABSENT_CREATED','REUSED','EXPIRED_REPLACED'}.contains(out['diagnosticStage'])||
        !['createdAt','expiresAt','observedAt'].every((k)=>out[k] is String&&RegExp(r'^[0-9]{13}$').hasMatch(out[k] as String))){
      throw const AppLockException('vault_prf_possession_refused');
    }
    final created=int.parse(out['createdAt'] as String),expires=int.parse(out['expiresAt'] as String),
      observed=int.parse(out['observedAt'] as String);
    if(expires-created!=900000||observed<created||observed>=expires){
      throw const AppLockException('vault_prf_possession_refused');
    }
    return {'operation':operation,'deviceNonce':out['deviceNonce'] as String,'sourceDigest':out['sourceDigest'] as String,
      'snapshotDigest':out['snapshotDigest'] as String,'diagnosticBuild':out['diagnosticBuild'] as String,
      'diagnosticStage':out['diagnosticStage'] as String,'createdAt':out['createdAt'] as String,
      'expiresAt':out['expiresAt'] as String,'observedAt':out['observedAt'] as String};
  }
  /// F13 finite read-only diagnosis of the already dispatched synthetic B effect.
  /// Native identity only: no lease, passkey request, key material or repair.
  Future<Map<String,String>> probeTerminalDispositionB(D1ProductCredentialStore credentials) async {
    if(!kD1R2ErasureUiApproved||Uri.base.origin!=d1R2Origin){
      throw const AppLockException('vault_prf_possession_refused');
    }
    final generation=_auth.verifiedNativeAdmissionGeneration;
    if(_auth.boundNativeAccountId!=201||generation==null){
      throw const AppLockException('vault_prf_possession_refused');
    }
    final b=(owner:201,epoch:AuthService.authEpoch,generation:generation);
    if(!_current(b.owner,b.epoch,b.generation)){
      throw const AppLockException('vault_prf_possession_refused');
    }
    final current=(()=>_current(b.owner,b.epoch,b.generation).toJS).toJS;
    final raw=(await _controller.probeTerminalDisposition(
        b.owner.toJS,b.epoch.toJS,b.generation.toJS,current).toDart).toDart;
    final value=jsonDecode(raw);
    const fields={'version','journal','lifecycle','witness','marker','fence','counter'};
    const presence={'PRESENT','ABSENT','UNKNOWN'};
    if(!_current(b.owner,b.epoch,b.generation)||value is! Map<String,dynamic>||
        value.length!=fields.length||!fields.every(value.containsKey)||
        value['version']!='F13_LOCAL_READBACK_R1'||
        !presence.contains(value['journal'])||!presence.contains(value['lifecycle'])||
        !presence.contains(value['witness'])||!presence.contains(value['counter'])||
        !{'ABSENT','EXACT_SOURCE','MISMATCH','UNKNOWN'}.contains(value['marker'])||
        !{'ABSENT','TERMINAL_TOMBSTONE','B_RETIRED','B_ACTIVE','A_FENCE','UNKNOWN'}.contains(value['fence'])){
      throw const AppLockException('vault_prf_possession_refused');
    }
    final metadata=await credentials.hasTerminalBMetadata();
    if(!_current(b.owner,b.epoch,b.generation)){
      throw const AppLockException('vault_prf_possession_refused');
    }
    return {...value.map((k,v)=>MapEntry(k,v as String)),
      'metadata':metadata?'PRESENT':'ABSENT'};
  }

  Future<String> eraseTerminalLocalB(D1ProductCredentialStore credentials,D1R2TrustedEvidence intent,bool confirmed) async {
    if(!r2TerminalLocalAvailable||!kD1R2ErasureUiApproved||!confirmed||
        intent.kind!=d1R2DeviceIntent||!intent.current||Uri.base.origin!=d1R2Origin){
      throw const AppLockException('vault_prf_possession_refused');
    }
    final b=await _binding();
    if(b.owner!=201){
      throw const AppLockException('vault_prf_possession_refused');
    }
    final raw=await credentials.readVerifiedRaw();
    if(raw==null||!_current(b.owner,b.epoch,b.generation)){
      throw const AppLockException('vault_prf_possession_refused');
    }
    final current=(()=>_current(b.owner,b.epoch,b.generation).toJS).toJS;
    final observed=(await _controller.eraseTerminalLocal(b.owner.toJS,b.epoch.toJS,
        b.generation.toJS,raw.toJS,intent.operation.toJS,intent.signedLocalIntent.toJS,confirmed.toJS,current).toDart).toDart;
    if(observed!='LOCAL_JOURNAL_COUNTER_OBSERVED_ABSENT'||
        !_current(b.owner,b.epoch,b.generation)){
      throw const AppLockException('vault_prf_possession_refused');
    }
    await credentials.eraseTerminalBMetadata(raw);
    if(!_current(b.owner,b.epoch,b.generation)){
      throw const AppLockException('vault_prf_possession_refused');
    }
    return 'LOCAL_B_OBSERVED_ABSENT';
  }

  /// Clear unconsumed, ephemeral native context on every cancellation,
  /// identity transition or lifecycle retirement. Active possession is
  /// separately retired via existing AppLock/D1Runtime guards.
  bool matchesEnrollment(({AppLockCredential credential,int owner,int epoch,int generation}) value) =>
      _current(value.owner,value.epoch,value.generation);
  void clear() => _controller.clear();
  void dispose() {
    _auth.removeAdmissionTransitionListener(clear);
    clear();
  }
}
