// Test-only Flutter Web entry point. Never wired into main.dart or deployed.
// Native authentication and JS proof only. No patient provider, vault, PRF
// secret, persistent storage, or admission authority.
import 'dart:convert';
import 'dart:js_interop';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:amina/services/auth_service.dart';
import 'package:amina/services/firebase_migration_policy.dart';

@JS('d1FlutterStage')
external set _stage(JSString value);

@JS('d1RunNativeFlutter')
external set _runFn(JSFunction fn);
@JS('d1FlutterNativeProof')
external JSPromise<JSString> _nativeProof(JSString action, JSString token,
    JSString password, JSFunction pending);

class _MemoryStorage implements FlutterSecureStorage {
  final values = <String, String>{};
  Future<String?> _read(String key) async => values[key];
  Future<void> _write(String key, String? value) async {
    if (value == null) { values.remove(key); } else { values[key] = value; }
  }
  Future<void> _delete(String key) async { values.remove(key); }
  @override
  dynamic noSuchMethod(Invocation invocation) {
    final key = invocation.namedArguments[#key];
    if (key is String) {
      if (invocation.memberName == #read) return _read(key);
      if (invocation.memberName == #write) {
        return _write(key, invocation.namedArguments[#value] as String?);
      }
      if (invocation.memberName == #delete) return _delete(key);
    }
    return super.noSuchMethod(invocation);
  }
}

void require(bool ok) { if (!ok) throw StateError('qualification refused'); }

Future<Map<String, dynamic>> proof(String action, String token, String password,
    bool Function() pending) async {
  final raw = await _nativeProof(action.toJS, token.toJS, password.toJS,
      (() => pending().toJS).toJS).toDart;
  return jsonDecode(raw.toDart) as Map<String, dynamic>;
}

bool verified(Map<String, dynamic> p) =>
    p['proofVerified'] == true && p['admissionAuthorized'] == false &&
    p['credentialId'] is String && (p['credentialId'] as String).isNotEmpty;

void main() {
  _stage = 'entered'.toJS;
  WidgetsFlutterBinding.ensureInitialized();
  _stage = 'binding_ready'.toJS;
  // This is a dedicated artifact, not a supported hosted build mode.
  if (!const bool.fromEnvironment('IAMINA_NATIVE_FLUTTER_CI') ||
      kFirebaseMigrationEnabled || kRemoteAccountEnrollmentEnabled ||
      !kRemoteAccountSignInEnabled ||
      Uri.base.origin != 'https://iamina-review-qa0000001.vercel.app') {
    _stage = 'gate_refused'.toJS;
    return;
  }
  _stage = 'gate_pass'.toJS;
  runApp(const SizedBox.shrink());
  var started = false;
  Future<String> run(String emailA, String emailB, String password) async {
    if (started || emailA != 'd1-wa-http@example.invalid' ||
        emailB != 'd1-wa-http-b@example.invalid') return '{"refused":true}';
    started = true;
    final sa = _MemoryStorage(), sb = _MemoryStorage();
    final a = AuthService(storage: sa), b = AuthService(storage: sb);
    try {
      await a.initialize();
      await b.initialize();
      require(!a.isAuthenticated && !b.isAuthenticated);
      await a.signInWithEmail(emailA, password);
      await b.signInWithEmail(emailB, password);
      final ta = (await a.getIdToken())!, tb = (await b.getIdToken())!;
      final oa = a.boundNativeAccountId, ob = b.boundNativeAccountId;
      final ga = a.verifiedNativeAdmissionGeneration, gb = b.verifiedNativeAdmissionGeneration;
      require(oa != null && ob != null && oa != ob && ta != tb && ga != null && gb != null);
      bool liveA() => a.boundNativeAccountId == oa && a.verifiedNativeAdmissionGeneration == ga;
      bool liveB() => b.boundNativeAccountId == ob && b.verifiedNativeAdmissionGeneration == gb;
      final ea = await proof('enroll', ta, password, liveA);
      final eb = await proof('enroll', tb, password, liveB);
      final aa = await proof('assert', ta, password, liveA);
      await a.signOut();
      final localRetired = !liveA() && !a.isAuthenticated && a.boundNativeAccountId == null &&
          a.verifiedNativeAdmissionGeneration == null && await a.getIdToken() == null &&
          !sa.values.containsKey('iamina_native_access_token') &&
          !sa.values.containsKey('iamina_native_account_binding_v1') &&
          !sa.values.containsKey('iamina_local_session_v1');
      final stale = await proof('assert', ta, password, liveA);
      // Negative test only: use the retired synthetic token with an otherwise
      // live test predicate to observe the server's independent refusal.
      final revoked = await proof('assert', ta, password, () => true);
      final ab = await proof('assert', tb, password, liveB);
      final again = await proof('assert', tb, password, liveB);
      final results = [ea, eb, aa, ab, again];
      return jsonEncode({
        'distinct': ea['credentialId'] != eb['credentialId'],
        'sameA': aa['credentialId'] == ea['credentialId'],
        'sameB': ab['credentialId'] == eb['credentialId'] && again['credentialId'] == eb['credentialId'],
        'proof': results.every(verified),
        'revoked': revoked['refused'] == true,
        'logout': localRetired,
        'identityBound': liveB() && await b.getIdToken() == tb,
        'localRetired': localRetired,
        'staleRefused': stale['refused'] == true,
        'noAdmission': results.every((p) => p['admissionAuthorized'] == false),
      });
    } catch (_) {
      return '{"refused":true}';
    } finally {
      a.dispose(); b.dispose();
    }
  }
  _runFn = ((JSString a, JSString b, JSString password) =>
      run(a.toDart, b.toDart, password.toDart).then((v) => v.toJS).toJS).toJS;
  _stage = 'ready'.toJS;
}
