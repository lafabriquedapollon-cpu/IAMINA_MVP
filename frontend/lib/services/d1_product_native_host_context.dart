// Private trusted product composition. Not a guest widget, login alternative,
// vault authority, storage provider or synthetic entry. AppLock/D1Runtime
// must still perform their ordinary proof/lease admission after prepare().
import 'dart:js_interop';

import 'app_lock_authenticator.dart';
import 'auth_service.dart';

@JS('iaminaInstallProductReleaseBridge')
external _ProductReleaseController _install();

extension type _ProductReleaseController(JSObject _) implements JSObject {
  external JSBoolean prepare(JSNumber owner, JSNumber epoch, JSNumber generation,
      JSString nativeToken, JSString password, JSBoolean initial, JSFunction isCurrent);
  external void clear();
  external JSPromise<JSString> enroll(JSNumber owner, JSString nativeToken,
      JSString password, JSFunction isCurrent);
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
  Future<({AppLockCredential credential,int owner,int epoch,int generation})> enrollFresh(String password) async {
    final b=await _binding();
    final current=(()=>_current(b.owner,b.epoch,b.generation).toJS).toJS;
    final raw=(await _controller.enroll(b.owner.toJS,b.token.toJS,
        password.toJS,current).toDart).toDart;
    if(!_current(b.owner,b.epoch,b.generation)) {
      throw const AppLockException('vault_prf_possession_refused');
    }
    return (credential:AppLockCredential.decode(raw),owner:b.owner,
      epoch:b.epoch,generation:b.generation);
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
