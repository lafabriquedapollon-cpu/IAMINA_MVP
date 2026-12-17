// CONV-05C.1: strictly synthetic, loopback-only main.dart qualification.
// No production auth, clinical provider, Drift, sync, or mutation probe.
import 'dart:convert';
import 'dart:js_interop';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import '../features/navigation/d1_admitted_web_candidate.dart';
import '../features/navigation/d2_native_credential_fields.dart';
import '../core/theme/amina_visual_language.dart';
import '../core/theme/app_theme.dart';
import '../l10n/app_localizations.dart';
import 'auth_service.dart';
import 'app_lock_service.dart';
import 'app_lock_authenticator.dart';
import 'd1_cutover_policy.dart';
import 'd1_prf_possession_web.dart';
import 'd1_prf_runtime_backend_web.dart';
import 'd1_runtime_admission.dart';
import 'firebase_migration_policy.dart';

@JS('d1StartSyntheticEntry')
external set _startFn(JSFunction function);
@JS('d1InspectAdmittedForm')
external set _inspectAdmittedFormFn(JSFunction function);
@JS('iaminaD1PrfBridge')
external JSObject? get _bridge;

class _MemorySecureStorage implements FlutterSecureStorage {
  final Map<String, String> values = {};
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


class _RefuseLegacyAuthenticator implements AppLockAuthenticator {
  @override
  Future<AppLockCapability> capability() async => AppLockCapability.unavailable;
  @override
  Future<AppLockCredential> enroll() async =>
      throw const AppLockException('legacy_enrollment_refused');
  @override
  Future<AppLockAssertion> unlock(AppLockCredential credential) async =>
      throw const AppLockException('legacy_unlock_refused');
}

bool _eligible() =>
    kD1CutoverCandidate && kD1SyntheticEntryCandidate &&
    !kFirebaseMigrationEnabled && Uri.base.scheme == 'http' &&
    Uri.base.host == '127.0.0.1' && Uri.base.path == '/entry/';

void registerD1SyntheticEntry() {
  if (!_eligible()) return;
  final admittedRoot = GlobalKey();
  var starting = false, started = false;
  _inspectAdmittedFormFn = ((JSString fixture) {
    final owner = fixture.toDart;
    if (owner != 'a' && owner != 'b') throw ArgumentError('synthetic fixture required');
    final result = <String, Object?>{
      'cancelPrimaryFocus': false,
      'submitPrimaryFocus': false,
      'emailPresent': false, 'emailLength': null, 'emailMatches': false,
      'passwordPresent': false, 'passwordLength': null, 'passwordMatches': false,
    };
    void inspect(Element element) {
      final widget = element.widget;
      // FocusNode.debugLabel is stripped in release builds. Inspect the actual
      // live node identity instead; do not infer focus from a debug string.
      if (widget is IconButton && widget.key == const Key('d2-cancel')) {
        result['cancelPrimaryFocus'] = widget.focusNode?.hasPrimaryFocus ?? false;
      } else if (widget is FilledButton && widget.key == const Key('d2-submit')) {
        result['submitPrimaryFocus'] = widget.focusNode?.hasPrimaryFocus ?? false;
      }
      if (widget is D2NativeCredentialFields) {
        result['emailPresent'] = true;
        result['emailLength'] = widget.email.text.length;
        result['emailMatches'] = widget.email.text == '$owner@example.invalid';
        result['passwordPresent'] = true;
        result['passwordLength'] = widget.password.text.length;
        result['passwordMatches'] = widget.password.text == 'synthetic';
      } else if (widget is TextField) {
        final key = widget.key;
        final value = widget.controller?.text;
        if (key == const Key('d2-email')) {
          result['emailPresent'] = true;
          result['emailLength'] = value?.length;
          result['emailMatches'] = value == '$owner@example.invalid';
        } else if (key == const Key('d2-password')) {
          result['passwordPresent'] = true;
          result['passwordLength'] = value?.length;
          result['passwordMatches'] = value == 'synthetic';
        }
      }
      element.visitChildren(inspect);
    }
    admittedRoot.currentContext?.visitChildElements(inspect);
    return jsonEncode(result).toJS;
  }).toJS;

  Future<String> start(String raw, bool arabic) async {
    if (!_eligible() || starting || started) return 'REFUSED';
    starting = true;
    try {
      if (_bridge == null) return 'REFUSED';
      final credential = AppLockCredential.decode(raw);
      if (credential.origin != Uri.base.origin ||
          credential.rpId != Uri.base.host) return 'REFUSED';
      final storage = _MemorySecureStorage();
      storage.values['iamina_d1_prf_credential_candidate_v1'] = credential.encode();
      final auth = AuthService(storage: storage, httpClient: MockClient((request) async {
        if (request.method != 'POST' || request.url.path != '/api/v1/auth/login') {
          return http.Response('{}', 403);
        }
        final body = jsonDecode(request.body);
        if (body is! Map || body['password'] != 'synthetic') return http.Response('{}', 403);
        final email = body['email'];
        final id = email == 'a@example.invalid' ? 900001 :
            email == 'b@example.invalid' ? 900002 : null;
        if (id == null) return http.Response('{}',403);
        return http.Response(jsonEncode({'access_token':'iamina.fixture_$id:abc123:signature_$id',
          'user':{'id':id}}),200);
      }));
      await auth.initialize();
      const prf = D1WebPrfAcquirer();
      final lock = AppLockService(authService: auth, storage: storage,
        authenticator: _RefuseLegacyAuthenticator(), d1PrfAcquirer: prf);
      await lock.initialize();
      if (!lock.isConfigured || lock.isUnlocked || auth.boundNativeAccountId != null) {
        return 'REFUSED';
      }
      final admission = D1RuntimeAdmission(auth, lock,
          const D1WebPrfRuntimeBackend(prf), prf: prf);
      final base = AminaVisualLanguage.harmonize(AminaTheme.light);
      final family = arabic ? 'NotoSansArabic' : 'Inter';
      runApp(MaterialApp(
        debugShowCheckedModeBanner: false,
        theme: base.copyWith(
          textTheme: base.textTheme.apply(fontFamily: family, fontFamilyFallback: kOfflineFontFallbacks),
          primaryTextTheme: base.primaryTextTheme.apply(fontFamily: family, fontFamilyFallback: kOfflineFontFallbacks),
        ),
        locale: Locale(arabic ? 'ar' : 'fr'),
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        home: D1AdmittedWebCandidate(key: admittedRoot,
            auth: auth, lock: lock, admission: admission),
      ));
      started = true;
      return 'PASS';
    } catch (_) {
      return 'REFUSED';
    } finally {
      starting = false;
    }
  }
  _startFn = ((JSString credential, JSBoolean arabic) =>
      start(credential.toDart, arabic.toDart).then((v) => v.toJS).toJS).toJS;
}
