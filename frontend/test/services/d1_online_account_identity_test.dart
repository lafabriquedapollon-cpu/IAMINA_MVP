import 'dart:async';
import 'dart:convert';
import 'package:amina/services/auth_service.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

// Independent storage oracle: every access, even a caught read, is recorded.
class ForbiddenStorage implements FlutterSecureStorage {
  int calls = 0;
  @override
  dynamic noSuchMethod(Invocation invocation) {
    calls++;
    throw StateError('Account-only mode attempted persistent storage');
  }
}
http.Response success(int owner) => http.Response(jsonEncode({
  'access_token': 'iamina.fixture_$owner:abc123:signature_$owner',
  'user': {'id': owner},
}), 200);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late ForbiddenStorage storage;
  setUp(() { storage = ForbiddenStorage(); });
  tearDown(() { expect(storage.calls, 0); });
  AuthService make(MockClient client) {
    final auth = AuthService(onlineAccountOnly: true, storage: storage,
        httpClient: client);
    addTearDown(auth.dispose);
    return auth;
  }
  Future<void> guest(AuthService auth) async {
    expect(auth.isAuthenticated, false);
    expect(auth.boundNativeAccountId, isNull);
    expect(auth.verifiedNativeAdmissionGeneration, isNull);
    expect(await auth.getIdToken(), isNull);
    expect(await auth.resolvePatientVaultScope(), isNull);
    expect(await auth.dormantDeviceVaultForProtectedStateProbe(), isNull);
  }

  test('fresh page has no cached, local, anonymous or audit identity', () async {
    final auth = make(MockClient((_) async => throw StateError('unexpected HTTP')));
    await auth.initialize();
    await guest(auth);
    await expectLater(auth.enrollLocalDevice(), throwsStateError);
    await expectLater(auth.signInAnonymously(), throwsStateError);
    expect(auth.enterAuditSession, throwsStateError);
    await guest(auth);
  });

  test('login identity remains in RAM and does not resolve a legacy vault', () async {
    final auth = make(MockClient((request) async {
      expect(request.url.path, '/api/v1/auth/login');
      return success(900001);
    }));
    await auth.initialize();
    await auth.signInWithEmail('a@example.invalid', 'fixture');
    expect(auth.isAuthenticated, true);
    expect(auth.boundNativeAccountId, 900001);
    expect(auth.verifiedNativeAdmissionGeneration, isNotNull);
    expect(await auth.getIdToken(), 'iamina.fixture_900001:abc123:signature_900001');
    expect(await auth.resolvePatientVaultScope(), isNull);
    final fresh = make(MockClient((_) async => throw StateError('unexpected HTTP')));
    await fresh.initialize();
    await guest(fresh);
    expect(await auth.refreshToken(), isNull);
    await guest(auth);
  });

  test('failed replacement login retires prior identity before network response', () async {
    final pending = Completer<http.Response>();
    final auth = make(MockClient((request) async {
      if (jsonDecode(request.body)['email'] == 'a@example.invalid') return success(900001);
      return pending.future;
    }));
    await auth.initialize();
    await auth.signInWithEmail('a@example.invalid', 'fixture');
    final replacement = auth.signInWithEmail('b@example.invalid', 'fixture');
    final failed = expectLater(replacement, throwsA(isA<AuthSignInServiceUnavailable>()));
    await guest(auth);
    pending.complete(http.Response('{}', 503));
    await failed;
    await guest(auth);
  });

  test('delayed login after logout cannot revive memory identity', () async {
    final pending = Completer<http.Response>();
    final auth = make(MockClient((_) => pending.future));
    await auth.initialize();
    final attempt = auth.signInWithEmail('a@example.invalid', 'fixture');
    final retired = expectLater(attempt, throwsA(isA<AuthTransitionRetired>()));
    await auth.signOut();
    pending.complete(success(900001));
    await retired;
    await guest(auth);
  });

  test('stale A response cannot displace authenticated B', () async {
    final a = Completer<http.Response>();
    final auth = make(MockClient((request) async {
      return jsonDecode(request.body)['email'] == 'a@example.invalid'
          ? a.future : success(900002);
    }));
    await auth.initialize();
    final old = auth.signInWithEmail('a@example.invalid', 'fixture');
    final retired = expectLater(old, throwsA(isA<AuthTransitionRetired>()));
    await auth.signInWithEmail('b@example.invalid', 'fixture');
    a.complete(success(900001));
    await retired;
    expect(auth.boundNativeAccountId, 900002);
    expect(await auth.resolvePatientVaultScope(), isNull);
  });

  test('logout immediately retires identity even when network revocation fails', () async {
    final auth = make(MockClient((request) async {
      if (request.url.path.endsWith('/logout')) throw StateError('synthetic offline');
      return success(900001);
    }));
    await auth.initialize();
    await auth.signInWithEmail('a@example.invalid', 'fixture');
    final logout = auth.signOut();
    await guest(auth);
    await logout;
    await guest(auth);
  });

  test('malformed account response never becomes an identity', () async {
    final auth = make(MockClient((_) async => http.Response('{"access_token":"invalid","user":{"id":900001}}', 200)));
    await auth.initialize();
    await expectLater(auth.signInWithEmail('a@example.invalid', 'fixture'), throwsStateError);
    await guest(auth);
  });
}
