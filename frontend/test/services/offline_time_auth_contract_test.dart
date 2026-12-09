import 'dart:async';
import 'dart:convert';

import 'package:amina/services/auth_service.dart';
import 'package:amina/services/offline_freshness.dart';
import 'package:amina/services/offline_time_observer.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

// Test-only observation of the existing auth publication boundary.
// Does not authorize a session, create a vault, or modify AuthService.
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const a = 900001;
  const b = 900002;
  const within = OfflineFreshness.withinCeiling;
  const unknown = OfflineFreshness.unknown;
  const expired = OfflineFreshness.expired;
  const tokenKey = 'iamina_native_access_token';
  const bindingKey = 'iamina_native_account_binding_v1';
  String token(int owner) => 'iamina.fixture_$owner:abc123:signature_$owner';
  http.Response login(int owner) => http.Response(
    jsonEncode({
      'access_token': token(owner),
      'user': {'id': owner},
    }),
    200,
  );

  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  test('cached identity does not publish fresh validation', () async {
    FlutterSecureStorage.setMockInitialValues({
      tokenKey: token(a),
      bindingKey: jsonEncode({'token': token(a), 'user_id': a}),
    });
    final auth = AuthService(
      httpClient: MockClient((_) async {
        fail('Initialization must not use network in this fixture');
      }),
    );
    addTearDown(auth.dispose);
    await auth.initialize();
    expect(auth.boundNativeAccountId, a);
    expect(auth.verifiedNativeAdmissionGeneration, isNull);
  });

  test(
    'pending response cannot publish validation; elapsed includes delay',
    () async {
      final response = Completer<http.Response>();
      final auth = AuthService(httpClient: MockClient((_) => response.future));
      addTearDown(auth.dispose);
      await auth.initialize();
      var elapsed = Duration.zero;
      // Conservative test anchor: request begins before a validation response.
      final observation = OfflineTimeObservation(() => elapsed);
      final signIn = auth.signInWithEmail('a@example.invalid', 'fixture');
      expect(auth.verifiedNativeAdmissionGeneration, isNull);
      elapsed = const Duration(hours: 23);
      response.complete(login(a));
      await signIn;
      expect(auth.boundNativeAccountId, a);
      expect(auth.verifiedNativeAdmissionGeneration, isNotNull);
      expect(observation.observe(), within);
      elapsed = const Duration(hours: 24);
      expect(observation.observe(), expired);
    },
  );

  test(
    'identity transition invalidates the preceding observation synchronously',
    () async {
      Completer<http.Response>? delayed;
      final auth = AuthService(
        httpClient: MockClient((request) async {
          if (request.url.path.endsWith('/logout')) {
            return http.Response('{}', 200);
          }
          if (delayed != null) return delayed.future;
          return login(a);
        }),
      );
      addTearDown(auth.dispose);
      await auth.initialize();
      await auth.signInWithEmail('a@example.invalid', 'fixture');
      final before = auth.verifiedNativeAdmissionGeneration;
      expect(before, isNotNull);
      final observation = OfflineTimeObservation(() => Duration.zero);
      auth.addAdmissionTransitionListener(observation.invalidateContinuity);
      addTearDown(
        () => auth.removeAdmissionTransitionListener(
          observation.invalidateContinuity,
        ),
      );
      expect(observation.observe(), within);
      delayed = Completer<http.Response>();
      final transition = auth.signInWithEmail('b@example.invalid', 'fixture');
      expect(auth.verifiedNativeAdmissionGeneration, isNull);
      expect(observation.observe(), unknown);
      delayed.complete(login(b));
      await transition;
      expect(auth.boundNativeAccountId, b);
      expect(auth.verifiedNativeAdmissionGeneration, isNotNull);
      expect(auth.verifiedNativeAdmissionGeneration, isNot(before));
      expect(observation.observe(), unknown);
    },
  );

  test('logout retires observation before pending HTTP completes', () async {
    final logout = Completer<http.Response>();
    final auth = AuthService(
      httpClient: MockClient((request) async {
        if (request.url.path.endsWith('/logout')) return logout.future;
        return login(a);
      }),
    );
    addTearDown(auth.dispose);
    await auth.initialize();
    await auth.signInWithEmail('a@example.invalid', 'fixture');
    final observation = OfflineTimeObservation(() => Duration.zero);
    auth.addAdmissionTransitionListener(observation.invalidateContinuity);
    addTearDown(
      () => auth.removeAdmissionTransitionListener(
        observation.invalidateContinuity,
      ),
    );
    expect(observation.observe(), within);
    final pending = auth.signOut();
    expect(auth.verifiedNativeAdmissionGeneration, isNull);
    expect(observation.observe(), unknown);
    logout.complete(http.Response('{}', 200));
    await pending;
    expect(auth.verifiedNativeAdmissionGeneration, isNull);
    expect(observation.observe(), unknown);
  });
}
