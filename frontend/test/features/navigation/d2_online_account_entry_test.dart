import 'dart:async';
import 'dart:convert';

import 'package:amina/features/navigation/d2_online_account_entry.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/auth_service.dart';
import 'package:amina/services/patient_vault_app_host.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

class NoStorage implements FlutterSecureStorage {
  int calls = 0;
  @override
  dynamic noSuchMethod(Invocation invocation) {
    calls++;
    throw StateError('No persistent credentials allowed');
  }
}

Widget app(AuthService auth, {bool registration = false}) => MaterialApp(
  locale: const Locale('fr'),
  supportedLocales: AppLocalizations.supportedLocales,
  localizationsDelegates: AppLocalizations.localizationsDelegates,
  home: D2OnlineAccountEntry(auth: auth, registrationAvailable: registration),
);

Future<void> openGate(WidgetTester t) async {
  await t.tap(find.byKey(const ValueKey('d2-guest-action:/ajouter')));
  await t.pumpAndSettle();
}
Future<void> fill(WidgetTester t) async {
  await t.enterText(find.byKey(const Key('d2-email')), 'fixture@example.invalid');
  await t.enterText(find.byKey(const Key('d2-password')), 'synthetic-only-secret');
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('explicit form login verifies identity, not vault; logout returns guest', (t) async {
    final storage = NoStorage();
    var logins = 0;
    var logouts = 0;
    final delayedLogout = Completer<http.Response>();
    final auth = AuthService(onlineAccountOnly: true, storage: storage,
        httpClient: MockClient((request) async {
      if (request.url.path.endsWith('/logout')) {
        logouts++;
        return delayedLogout.future;
      }
      expect(request.url.path, '/api/v1/auth/login');
      expect(jsonDecode(request.body)['email'], 'fixture@example.invalid');
      logins++;
      if (logins == 1) return http.Response('{}', 503);
      return http.Response(jsonEncode({
        'access_token': 'iamina.fixture_900001:abc123:signature_900001',
        'user': {'id': 900001},
      }), 200);
    }));
    addTearDown(auth.dispose);
    await auth.initialize();
    await t.pumpWidget(app(auth));
    await t.pumpAndSettle();
    await openGate(t);
    expect(logins, 0);
    expect(find.byKey(const Key('d2-toggle-register')), findsNothing);
    await t.tap(find.byKey(const Key('d2-cancel')));
    await t.pumpAndSettle();
    expect(logins, 0);
    await openGate(t);
    await fill(t);
    await t.tap(find.byKey(const Key('d2-submit')));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('d2-auth-failed')), findsOneWidget);
    expect(auth.isAuthenticated, false);
    await fill(t);
    await t.tap(find.byKey(const Key('d2-submit')));
    await t.pumpAndSettle();
    expect(logins, 2);
    expect(auth.boundNativeAccountId, 900001);
    expect(find.byKey(const Key('d2-pending-action')), findsOneWidget);
    expect(find.text('Ajouter une mesure'), findsOneWidget);
    expect(find.byKey(const Key('d2-admission-blocked')), findsOneWidget);
    expect(find.byType(PatientVaultAppHost), findsNothing);
    expect(await auth.resolvePatientVaultScope(), isNull);
    await t.tap(find.byKey(const Key('d2-end-session')));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('d2-guest-section')), findsOneWidget);
    expect(auth.isAuthenticated, false);
    expect(await auth.getIdToken(), isNull);
    expect(logouts, 1);
    delayedLogout.complete(http.Response('{}', 503));
    await t.pumpAndSettle();
    expect(auth.isAuthenticated, false);
    expect(storage.calls, 0);
  });

  testWidgets('J6 invalidated online identity clears verified presentation', (t) async {
    final storage = NoStorage();
    var requests = 0;
    final auth = AuthService(onlineAccountOnly: true, storage: storage,
        httpClient: MockClient((request) async {
      requests++;
      expect(request.url.path, '/api/v1/auth/login');
      return http.Response(jsonEncode({
        'access_token': 'iamina.fixture_900001:abc123:signature_900001',
        'user': {'id': 900001},
      }), 200);
    }));
    addTearDown(auth.dispose);
    await auth.initialize();
    await t.pumpWidget(app(auth));
    await t.pumpAndSettle();
    await openGate(t);
    await fill(t);
    await t.tap(find.byKey(const Key('d2-submit')));
    await t.pumpAndSettle();
    expect(auth.isAuthenticated, isTrue);
    expect(find.byKey(const Key('d2-admission-blocked')), findsOneWidget);
    expect(await auth.refreshToken(), isNull);
    await t.pumpAndSettle();
    expect(auth.isAuthenticated, isFalse);
    expect(await auth.getIdToken(), isNull);
    expect(find.byKey(const Key('d2-admission-blocked')), findsNothing);
    expect(find.byKey(const Key('d2-end-session')), findsNothing);
    expect(find.byKey(const Key('d2-pending-action')), findsNothing);
    expect(find.byKey(const Key('d2-guest-section')), findsOneWidget);
    expect(requests, 1);
    expect(storage.calls, 0);
  });


  testWidgets('registration is explicit and preserves intent without vault access', (t) async {
    final storage = NoStorage();
    var requests = 0;
    final auth = AuthService(onlineAccountOnly: true, storage: storage,
        httpClient: MockClient((request) async {
      requests++;
      expect(request.url.path, '/api/v1/auth/register');
      expect(jsonDecode(request.body)['email'], 'fixture@example.invalid');
      return http.Response(jsonEncode({
        'access_token': 'iamina.fixture_900001:abc123:signature_900001',
        'user': {'id': 900001},
      }), 201);
    }));
    addTearDown(auth.dispose);
    await auth.initialize();
    await t.pumpWidget(app(auth, registration: true));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const ValueKey('d2-guest-action:/companion')));
    await t.pumpAndSettle();
    expect(requests, 0);
    if (!kRemoteAccountEnrollmentEnabled) {
      expect(find.byKey(const Key('d2-toggle-register')), findsNothing);
      return;
    }
    await t.tap(find.byKey(const Key('d2-toggle-register')));
    await t.pumpAndSettle();
    expect(requests, 0);
    await fill(t);
    await t.tap(find.byKey(const Key('d2-submit')));
    await t.pumpAndSettle();
    expect(requests, 1);
    expect(auth.boundNativeAccountId, 900001);
    expect(find.text('Compagnon IA'), findsOneWidget);
    expect(find.byKey(const Key('d2-pending-action')), findsOneWidget);
    expect(find.byKey(const Key('d2-admission-blocked')), findsOneWidget);
    expect(find.byType(PatientVaultAppHost), findsNothing);
    expect(await auth.resolvePatientVaultScope(), isNull);
    expect(storage.calls, 0);
  });

  testWidgets('registration refusals never authenticate or fall back to login', (t) async {
    final storage = NoStorage();
    final statuses = <int>[503, 429, 409, 400, 201];
    final seen = <String>[];
    final auth = AuthService(onlineAccountOnly: true, storage: storage,
        httpClient: MockClient((request) async {
      seen.add(request.url.path);
      expect(request.method, 'POST');
      expect(request.url.path, '/api/v1/auth/register');
      final status = statuses[seen.length - 1];
      // A malformed 201 must fail closed, just like an explicit refusal.
      return http.Response('{}', status);
    }));
    addTearDown(auth.dispose);
    await auth.initialize();
    await t.pumpWidget(app(auth, registration: true));
    await t.pumpAndSettle();
    await openGate(t);
    if (!kRemoteAccountEnrollmentEnabled) {
      expect(find.byKey(const Key('d2-toggle-register')), findsNothing);
      expect(seen, isEmpty);
      return;
    }
    await t.tap(find.byKey(const Key('d2-toggle-register')));
    await t.pumpAndSettle();
    await fill(t);
    await t.tap(find.byKey(const Key('d2-cancel')));
    await t.pumpAndSettle();
    expect(seen, isEmpty);
    await openGate(t);
    await t.tap(find.byKey(const Key('d2-toggle-register')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('d2-submit')));
    await t.pumpAndSettle();
    expect(seen, isEmpty);
    for (var i = 0; i < statuses.length; i++) {
      await fill(t);
      await t.tap(find.byKey(const Key('d2-submit')));
      await t.pumpAndSettle();
      expect(seen.length, i + 1);
      expect(find.byKey(const Key('d2-auth-failed')), findsOneWidget);
      expect(find.byKey(const Key('d2-admission-blocked')), findsNothing);
      expect(find.byType(PatientVaultAppHost), findsNothing);
      expect(auth.isAuthenticated, isFalse);
      expect(auth.boundNativeAccountId, isNull);
      expect(await auth.getIdToken(), isNull);
      expect(await auth.resolvePatientVaultScope(), isNull);
      expect(t.widget<TextField>(find.byKey(const Key('d2-password'))).controller!.text, isEmpty);
      expect(storage.calls, 0);
    }
  });

  testWidgets('uninitialized or legacy service leaves identity submission disabled', (t) async {
    final storage = NoStorage();
    var requests = 0;
    final client = MockClient((_) async {requests++;return http.Response('{}', 503);});
    final uninitialized = AuthService(onlineAccountOnly: true, storage: storage,
        httpClient: client);
    final legacy = AuthService(storage: storage, httpClient: MockClient((_) async {
      requests++;return http.Response('{}', 503);
    }));
    addTearDown(uninitialized.dispose);
    addTearDown(legacy.dispose);
    for(final auth in [uninitialized,legacy]){
      await t.pumpWidget(const SizedBox());
      await t.pumpWidget(app(auth));
      await t.pumpAndSettle();
      await openGate(t);
      expect(find.byKey(const Key('d2-submit')), findsNothing);
    }
    expect(requests, 0);
    expect(storage.calls, 0);
  });
}
