import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'app_lock_authenticator.dart';
import 'auth_service.dart';

/// Public passkey metadata only; neither key material, token nor a vault grant.
/// No legacy/candidate fallback, delete, reset or replacement method.
/// The native identity is captured before each async operation.
final class D1ProductCredentialStore {
  final AuthService _auth;
  final FlutterSecureStorage _storage;
  D1ProductCredentialStore(this._auth,
      {FlutterSecureStorage storage = const FlutterSecureStorage()})
      : _storage=storage;

  static const _maxSafe=9007199254740991;
  static const _r2TerminalMetadataErasureApproved=true;
  static final _b64=RegExp(r'^[A-Za-z0-9_-]+$');
  static Never _refuse()=>throw const AppLockException('vault_prf_provisioning_required');

  ({int owner,int epoch,int generation}) _binding(){
    final owner=_auth.boundNativeAccountId, generation=_auth.verifiedNativeAdmissionGeneration;
    if(!kIsWeb||Uri.base.scheme!='https'||owner==null||owner<=0||owner>_maxSafe||generation==null) {
      _refuse();
    }
    return (owner:owner,epoch:AuthService.authEpoch,generation:generation);
  }

  bool _current(({int owner,int epoch,int generation}) b)=>
      _auth.boundNativeAccountId==b.owner &&
      _auth.verifiedNativeAdmissionGeneration==b.generation &&
      AuthService.authEpoch==b.epoch;

  String _key(int owner)=>'iamina_d1_product_prf_credential_v1_owner_$owner';

  bool _canonical(String value,int max){
    if(value.isEmpty||value.length>(max*4+2)~/3||!_b64.hasMatch(value))return false;
    try{
      final decoded=base64Url.decode(base64Url.normalize(value));
      return decoded.length<=max&&base64Url.encode(decoded).replaceAll('=','')==value;
    }catch(_){return false;}
  }

  AppLockCredential _validate(String raw){
    final object=jsonDecode(raw);
    const keys={'version','credentialId','publicKeySpki','rpId','origin','signCount'};
    if(object is! Map<String,dynamic>||object.length!=keys.length||!keys.every(object.containsKey)){
      _refuse();
    }
    final c=AppLockCredential.decode(raw);
    if(c.version!=1||c.origin!=Uri.base.origin||c.rpId!=Uri.base.host||
        c.signCount<0||c.signCount>0xffffffff||
        !_canonical(c.credentialId,1024)||!_canonical(c.publicKeySpki,256)) {
      _refuse();
    }
    return c;
  }

  /// Null means only absent metadata. It never constitutes proof of fresh
  /// native account or permission to initialize or enroll.
  Future<String?> readVerifiedRaw() async {
    final b=_binding();
    final raw=await _storage.read(key:_key(b.owner));
    if(!_current(b))_refuse();
    if(raw==null)return null;
    _validate(raw);
    return raw;
  }

  /// F13 public metadata key presence only, never read/decrypt the value.
  Future<bool> hasTerminalBMetadata() async {
    final b=_binding();
    if(!_r2TerminalMetadataErasureApproved||b.owner!=201||
        Uri.base.origin!='https://iamina-review.vercel.app'||!_current(b))_refuse();
    final present=await _storage.containsKey(key:_key(201));
    if(!_current(b))_refuse();
    return present;
  }

  /// Dormant terminal B metadata removal, only after the private JS
  /// journal/counter strict-delete observation. Never call to recover a vault.
  Future<void> eraseTerminalBMetadata(String expectedRaw) async {
    final b=_binding();
    if(!_r2TerminalMetadataErasureApproved||b.owner!=201||
        Uri.base.origin!='https://iamina-review.vercel.app')_refuse();
    _validate(expectedRaw);
    final key=_key(201);
    if(!_current(b)||(await _storage.read(key:key))!=expectedRaw||!_current(b))_refuse();
    await _storage.delete(key:key);
    if(!_current(b)||(await _storage.read(key:key))!=null||!_current(b))_refuse();
  }

  /// Called only following the explicit native enrollment response in the
  /// real host. Refuse replacement, even if the prior metadata is malformed.
  Future<void> persistEnrollment(
    ({AppLockCredential credential,int owner,int epoch,int generation}) enrollment,
  ) async {
    final b=_binding();
    if(b.owner!=enrollment.owner||b.epoch!=enrollment.epoch||
        b.generation!=enrollment.generation) {
      _refuse();
    }
    final raw=enrollment.credential.encode();
    _validate(raw);
    final key=_key(b.owner);
    if(await _storage.read(key:key)!=null||!_current(b))_refuse();
    await _storage.write(key:key,value:raw);
    // A write for A may finish after A retires; never select it for B.
    // No attempt to erase, replace or repair metadata on that outcome.
    if(!_current(b)||(await _storage.read(key:key))!=raw||!_current(b))_refuse();
  }
}