import 'dart:async';
import 'dart:convert';

import 'package:amina/services/auth_service.dart';
import 'package:amina/services/offline_freshness.dart';
import 'package:amina/services/offline_time_observer.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/widgets.dart';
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

  test('B-TIME actual metadata is unpublished while pending and expires at 24h', () async {
    final response = Completer<http.Response>();
    var elapsed = Duration.zero;
    final auth = AuthService.forTesting(
      httpClient: MockClient((_) => response.future),
      timeObservation: () => OfflineTimeObservation(() => elapsed),
    );
    addTearDown(auth.dispose);
    await auth.initialize();
    expect(auth.nativeAdmissionFreshness, unknown);
    final pending = auth.signInWithEmail('a@example.invalid', 'fixture');
    elapsed = const Duration(hours: 23, minutes: 59, seconds: 59);
    expect(auth.nativeAdmissionFreshness, unknown);
    response.complete(login(a));
    await pending;
    expect(auth.nativeAdmissionFreshness, within);
    elapsed = const Duration(hours: 24);
    expect(auth.nativeAdmissionFreshness, expired);
    elapsed = Duration.zero;
    expect(auth.nativeAdmissionFreshness, expired);
  });

  test('B-TIME cached identity cannot restore temporal metadata', () async {
    FlutterSecureStorage.setMockInitialValues({
      tokenKey: token(a),
      bindingKey: jsonEncode({'token': token(a), 'user_id': a}),
    });
    final auth = AuthService(httpClient: MockClient((_) async {
      fail('unexpected HTTP');
    }));
    addTearDown(auth.dispose);
    await auth.initialize();
    expect(auth.boundNativeAccountId, a);
    expect(auth.nativeAdmissionFreshness, unknown);
  });

  test('B-TIME a failed replacement and logout remove actual metadata', () async {
    var calls = 0;
    final auth = AuthService(httpClient: MockClient((request) async {
      if (request.url.path.endsWith('/logout')) return http.Response('{}', 200);
      calls++;
      return calls == 2 ? http.Response('{}', 503) : login(calls == 1 ? a : b);
    }));
    addTearDown(auth.dispose);
    await auth.initialize();
    await auth.signInWithEmail('a@example.invalid', 'fixture');
    expect(auth.nativeAdmissionFreshness, within);
    final attempt = auth.signInWithEmail('b@example.invalid', 'fixture');
    expect(auth.nativeAdmissionFreshness, unknown);
    await expectLater(attempt, throwsA(isA<AuthSignInServiceUnavailable>()));
    expect(auth.nativeAdmissionFreshness, unknown);
    await auth.signInWithEmail('b@example.invalid', 'fixture');
    expect(auth.boundNativeAccountId, b);
    expect(auth.nativeAdmissionFreshness, within);
    final logout = auth.signOut();
    expect(auth.nativeAdmissionFreshness, unknown);
    await logout;
    expect(auth.nativeAdmissionFreshness, unknown);
  });

  test('B-TIME visibility loss during validation cannot be renewed by its response', () async {
    final response = Completer<http.Response>();
    final auth = AuthService(httpClient: MockClient((_) => response.future));
    addTearDown(auth.dispose);
    await auth.initialize();
    final pending = auth.signInWithEmail('a@example.invalid', 'fixture');
    auth.didChangeAppLifecycleState(AppLifecycleState.hidden);
    auth.didChangeAppLifecycleState(AppLifecycleState.resumed);
    response.complete(login(a));
    await pending;
    expect(auth.verifiedNativeAdmissionGeneration, isNotNull);
    expect(auth.nativeAdmissionFreshness, unknown);
    await auth.signInWithEmail('a@example.invalid', 'fixture');
    expect(auth.nativeAdmissionFreshness, within);
    auth.didChangeAppLifecycleState(AppLifecycleState.hidden);
    auth.didChangeAppLifecycleState(AppLifecycleState.resumed);
    expect(auth.nativeAdmissionFreshness, unknown);
  });

  test('B-TIME lifecycle loss sends retirement signal without changing identity generation', () async {
    final auth = AuthService(httpClient: MockClient((_) async => login(a)));
    addTearDown(auth.dispose);
    await auth.initialize();
    await auth.signInWithEmail('a@example.invalid', 'fixture');
    final generation = auth.verifiedNativeAdmissionGeneration;
    var notifications = 0;
    void retired() { notifications++; }
    auth.addAdmissionTransitionListener(retired);
    addTearDown(() => auth.removeAdmissionTransitionListener(retired));
    auth.didChangeAppLifecycleState(AppLifecycleState.hidden);
    expect(notifications, 1);
    expect(auth.verifiedNativeAdmissionGeneration, generation);
    expect(auth.nativeAdmissionFreshness, unknown);
    auth.didChangeAppLifecycleState(AppLifecycleState.resumed);
    expect(notifications, 1);
    await auth.signInWithEmail('a@example.invalid', 'fixture');
    expect(notifications, 2);
    expect(auth.nativeAdmissionFreshness, within);
  });
}
