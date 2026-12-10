import 'dart:async';
import 'dart:convert';

import 'package:amina/core/domain/glucose_quantity_evidence.dart';
import 'package:amina/services/d1_runtime_admission.dart';
import 'package:amina/services/d1_read_only_presentation.dart';
import 'package:amina/services/d1_prf_possession.dart';
import 'package:amina/services/app_lock_authenticator.dart';
import 'package:amina/services/app_lock_service.dart';
import 'package:amina/services/d1_admission_guard_adapter.dart';
import 'package:amina/services/auth_service.dart';
import 'package:amina/services/offline_time_observer.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/material.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/features/navigation/d1_admitted_web_candidate.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const _a = 900001;
const _b = 900002;
const _credentialKey = 'iamina_app_lock_credential_v1';
const _requiredKey = 'iamina_app_lock_required_v1';
const _d1CredentialKey = 'iamina_d1_prf_credential_candidate_v1';
const _tokenKey = 'iamina_native_access_token';
const _bindingKey = 'iamina_native_account_binding_v1';
const _credential = AppLockCredential(
  credentialId: 'AQIDBA',
  publicKeySpki: 'BQYHCA',
  rpId: 'patient.example',
  origin: 'https://patient.example',
  signCount: 4,
);

const _d1Credential = AppLockCredential(
  credentialId: 'CQoLDA',
  publicKeySpki: 'DQ4PEA',
  rpId: 'patient.example',
  origin: 'https://patient.example',
  signCount: 2,
);

String _token(int owner) => 'iamina.fixture_$owner:abc123:signature_$owner';
http.Response _login(int owner) => http.Response(jsonEncode({
  'access_token': _token(owner),
  'user': {'id': owner},
}), 200);

class _Authenticator implements AppLockAuthenticator {
  int calls = 0;
  Completer<AppLockAssertion>? pending;
  @override
  Future<AppLockCapability> capability() async => AppLockCapability.supported;
  @override
  Future<AppLockCredential> enroll() async => _credential;
  @override
  Future<AppLockAssertion> unlock(AppLockCredential credential) async {
    calls++;
    return pending == null
        ? const AppLockAssertion(signCount: 5)
        : await pending!.future;
  }
}

// Stall only the credential counter persistence, using the real mock store
// for all operations. No ability to complete a ticket before it commits.
class _GatedStorage implements FlutterSecureStorage {
  final entered = Completer<void>();
  final release = Completer<void>();
  final bool failWrite;
  final _delegate = const FlutterSecureStorage();

  _GatedStorage({this.failWrite = false});

  Future<void> _write(String key, String? value) async {
    if (key == _credentialKey) {
      if (!entered.isCompleted) entered.complete();
      await release.future;
      if (failWrite) throw StateError('synthetic storage failure');
    }
    await _delegate.write(key: key, value: value);
  }

  @override
  dynamic noSuchMethod(Invocation invocation) {
    final key = invocation.namedArguments[#key];
    if (invocation.memberName == #read && key is String) {
      return _delegate.read(key: key);
    }
    if (invocation.memberName == #write && key is String) {
      return _write(key, invocation.namedArguments[#value] as String?);
    }
    if (invocation.memberName == #delete && key is String) {
      return _delegate.delete(key: key);
    }
    return super.noSuchMethod(invocation);
  }
}

class _Fixture {
  late final AuthService auth;
  late final AppLockService lock;
  final authenticator = _Authenticator();
  Duration elapsed = Duration.zero;
  Duration timeElapsed = Duration.zero;
  Completer<http.Response>? pendingLogin;

  Future<void> start({bool signIn = true, FlutterSecureStorage? lockStorage,
      D1PrfAcquirer? prf, bool watchTime = false}) async {
    auth = AuthService.forTesting(watchTime: watchTime, timeObservation: () {
      final start = timeElapsed;
      return OfflineTimeObservation(() => timeElapsed - start);
    }, httpClient: MockClient((request) async {
      if (request.url.path.endsWith('/logout')) return http.Response('{}', 200);
      final email = jsonDecode(request.body)['email'];
      if (pendingLogin != null) return await pendingLogin!.future;
      return _login(email == 'b@example.invalid' ? _b : _a);
    }));
    await auth.initialize();
    if (signIn) await auth.signInWithEmail('a@example.invalid', 'fixture');
    lock = AppLockService(authService: auth, authenticator: authenticator,
        storage: lockStorage, d1PrfAcquirer: prf,
        admissionElapsedForTesting: () => elapsed);
    await lock.initialize();
    addTearDown(() { lock.dispose(); auth.dispose(); });
  }
}


const _runtimeUuid = 'ac123456-1234-4abc-8def-000000000001';
final class _RuntimeLease implements D1DurableRuntimeLease {
  @override
  final D1RuntimeIdentity identity;
  @override
  final String acquisitionId;
  _RuntimeLease(this.identity, this.acquisitionId);
  bool current = true;
  int retireCalls = 0;
  int reads = 0;
  bool failRetirement = false;
  final readEntered = Completer<void>();
  Completer<GlucoseQuantityEvidence?>? delayedRead;
  @override
  Future<bool> verifyCurrent() async => delayedVerify == null ? current : await delayedVerify!.future;
  Completer<bool>? delayedVerify;
  @override
  Future<GlucoseQuantityEvidence?> readEvidence(String uuid) async {
    reads++;
    if (!readEntered.isCompleted) readEntered.complete();
    return delayedRead == null
      ? GlucoseQuantityEvidence.userEntry(originalValue: 7.83,
          declaredUnit: GlucoseSourceUnit.mmolL)
      : await delayedRead!.future;
  }
  @override
  Future<void> retire() async {
    retireCalls++;
    if (failRetirement) throw StateError('synthetic retirement failure');
    current = false;
  }
}

final class _RuntimeBackend implements D1DurableRuntimeBackend {
  int calls = 0;
  var entered = Completer<D1RuntimeAcquisition>();
  D1RuntimeAcquisition? lastAcquisition;
  Completer<D1DurableRuntimeLease>? delayed;
  _RuntimeLease? last;
  bool takePrf = false;
  D1PrfPossession? possession;
  @override
  Future<D1DurableRuntimeLease> acquire(D1RuntimeAcquisition acquisition) async {
    calls++;
    expect(acquisition.isPending, isTrue);
    expect(acquisition.isSessionCurrent, isFalse);
    lastAcquisition = acquisition;
    if (takePrf) {
      possession = acquisition.takePrfPossession();
      expect(acquisition.takePrfPossession,
          throwsA(isA<D1RuntimeAdmissionException>()));
    }
    if (!entered.isCompleted) entered.complete(acquisition);
    if (delayed != null) return delayed!.future;
    return last = _RuntimeLease(acquisition.identity, acquisition.acquisitionId);
  }
}

final class _PrfPossession implements D1PrfPossession {
  @override
  bool isLive = true;
  @override
  void revoke() { isLive = false; }
}

final class _Prf implements D1PrfAcquirer {
  int calls = 0;
  bool refuse = false;
  bool Function()? pending;
  AppLockCredential? credential;
  int? owner;
  String? acquiredId;
  final entered = Completer<void>();
  Completer<D1PrfPossession>? delayed;
  _PrfPossession? last;
  @override
  Future<D1PrfPossession> acquire(AppLockCredential c, int o,
      bool Function() isPending, {String? acquisitionId}) async {
    acquiredId = acquisitionId;
    calls++;
    credential = c;
    owner = o;
    pending = isPending;
    if (!entered.isCompleted) entered.complete();
    if (refuse) throw StateError('fixture refusal');
    return delayed == null ? (last = _PrfPossession()) : await delayed!.future;
  }
}

Matcher get _refusal => throwsA(isA<AppLockException>());

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => FlutterSecureStorage.setMockInitialValues({
    _credentialKey: _credential.encode(), _requiredKey: 'required',
    _d1CredentialKey: _d1Credential.encode(),
  }));

  test('fresh assertion is persisted before a one-shot owner capability', () async {
    final f = _Fixture();
    await f.start();
    await f.lock.unlock();
    expect(f.authenticator.calls, 1);
    final proof = await f.lock.issueVaultAdmissionProof();
    expect(f.authenticator.calls, 2);
    expect(AppLockCredential.decode((await const FlutterSecureStorage()
        .read(key: _credentialKey))!).signCount, 5);
    f.lock.consumeVaultAdmissionProof(proof, owner: _a);
    expect(() => f.lock.consumeVaultAdmissionProof(proof, owner: _a), _refusal);
  });

  test('wrong owner burns proof; another service cannot consume it', () async {
    final f = _Fixture();
    await f.start();
    final proof = await f.lock.issueVaultAdmissionProof();
    final foreign = AppLockService(authService: f.auth,
        authenticator: _Authenticator());
    addTearDown(foreign.dispose);
    await foreign.initialize();
    expect(() => foreign.consumeVaultAdmissionProof(proof, owner: _a), _refusal);
    expect(() => f.lock.consumeVaultAdmissionProof(proof, owner: _b), _refusal);
    expect(() => f.lock.consumeVaultAdmissionProof(proof, owner: _a), _refusal);
  });

  test('monotonic deadline at 30 seconds; no clock rollback acceptance', () async {
    final f = _Fixture();
    await f.start();
    final first = await f.lock.issueVaultAdmissionProof();
    f.elapsed = const Duration(milliseconds: 29999);
    f.lock.consumeVaultAdmissionProof(first, owner: _a);
    final expired = await f.lock.issueVaultAdmissionProof();
    f.elapsed += const Duration(seconds: 30);
    expect(() => f.lock.consumeVaultAdmissionProof(expired, owner: _a), _refusal);
    final rollback = await f.lock.issueVaultAdmissionProof();
    f.elapsed -= const Duration(seconds: 1);
    expect(() => f.lock.consumeVaultAdmissionProof(rollback, owner: _a), _refusal);
  });

  test('expired platform assertion cannot mint a new ticket', () async {
    final f = _Fixture();
    await f.start();
    final pending = Completer<AppLockAssertion>();
    f.authenticator.pending = pending;
    final issue = f.lock.issueVaultAdmissionProof();
    final rejected = expectLater(issue, _refusal);
    f.elapsed = const Duration(seconds: 30);
    pending.complete(const AppLockAssertion(signCount: 6));
    await rejected;
  });

  test('cached bearer and local-only identity never qualify', () async {
    FlutterSecureStorage.setMockInitialValues({
      _credentialKey: _credential.encode(), _requiredKey: 'required',
      _tokenKey: _token(_a),
      _bindingKey: jsonEncode({'token': _token(_a), 'user_id': _a}),
    });
    final f = _Fixture();
    await f.start(signIn: false);
    expect(f.auth.boundNativeAccountId, _a);
    expect(f.auth.verifiedNativeAdmissionGeneration, isNull);
    await expectLater(f.lock.issueVaultAdmissionProof(), _refusal);
    await f.auth.signOut();
    await f.auth.enrollLocalDevice();
    await expectLater(f.lock.issueVaultAdmissionProof(), _refusal);
    expect(f.authenticator.calls, 0);
  });

  test('new identity attempt retires old ticket before HTTP response', () async {
    final f = _Fixture();
    await f.start();
    final proof = await f.lock.issueVaultAdmissionProof();
    f.pendingLogin = Completer<http.Response>();
    final transition = f.auth.signInWithEmail('b@example.invalid', 'fixture');
    expect(f.auth.verifiedNativeAdmissionGeneration, isNull);
    expect(() => f.lock.consumeVaultAdmissionProof(proof, owner: _a), _refusal);
    await expectLater(f.lock.issueVaultAdmissionProof(), _refusal);
    f.pendingLogin!.complete(_login(_b));
    await transition;
    final b = await f.lock.issueVaultAdmissionProof();
    f.lock.consumeVaultAdmissionProof(b, owner: _b);
  });

  test('lock, background even with grace, and replacement retire tickets', () async {
    final f = _Fixture();
    await f.start();
    final first = await f.lock.issueVaultAdmissionProof();
    f.lock.lock();
    expect(() => f.lock.consumeVaultAdmissionProof(first, owner: _a), _refusal);
    final second = await f.lock.issueVaultAdmissionProof();
    f.lock.noteBackgrounded();
    expect(() => f.lock.consumeVaultAdmissionProof(second, owner: _a), _refusal);
    await expectLater(f.lock.issueVaultAdmissionProof(), _refusal);
    f.lock.noteResumed();
    final third = await f.lock.issueVaultAdmissionProof();
    final fourth = await f.lock.issueVaultAdmissionProof();
    expect(() => f.lock.consumeVaultAdmissionProof(third, owner: _a), _refusal);
    f.lock.consumeVaultAdmissionProof(fourth, owner: _a);
  });

  test('background and resume while assertion pending do not mint ticket', () async {
    final f = _Fixture();
    await f.start();
    final pending = Completer<AppLockAssertion>();
    f.authenticator.pending = pending;
    final issue = f.lock.issueVaultAdmissionProof();
    final rejected = expectLater(issue, _refusal);
    f.lock.noteBackgrounded();
    f.lock.noteResumed();
    pending.complete(const AppLockAssertion(signCount: 6));
    await rejected;
  });

  test('logout and audit retire authority and reject new tickets', () async {
    final f = _Fixture();
    await f.start();
    final proof = await f.lock.issueVaultAdmissionProof();
    await f.auth.signOut();
    expect(() => f.lock.consumeVaultAdmissionProof(proof, owner: _a), _refusal);
    await expectLater(f.lock.issueVaultAdmissionProof(), _refusal);
    await f.auth.signInWithEmail('a@example.invalid', 'fixture');
    final audit = await f.lock.issueVaultAdmissionProof();
    f.auth.enterAuditSession();
    expect(() => f.lock.consumeVaultAdmissionProof(audit, owner: _a), _refusal);
    await expectLater(f.lock.issueVaultAdmissionProof(), _refusal);
  });

  test('lock during secure counter persistence retires pending issuance', () async {
    final storage = _GatedStorage();
    final f = _Fixture();
    await f.start(lockStorage: storage);
    final issue = f.lock.issueVaultAdmissionProof();
    final rejected = expectLater(issue, _refusal);
    await storage.entered.future;
    expect(f.lock.isUnlocked, isFalse);
    f.lock.lock();
    storage.release.complete();
    await rejected;
    expect(f.lock.isUnlocked, isFalse);
    expect(AppLockCredential.decode((await const FlutterSecureStorage()
        .read(key: _credentialKey))!).signCount, 5);
  });

  test('failed credential counter persistence cannot mint a ticket', () async {
    final storage = _GatedStorage(failWrite: true);
    final f = _Fixture();
    await f.start(lockStorage: storage);
    final issue = f.lock.issueVaultAdmissionProof();
    final rejected = expectLater(issue, throwsStateError);
    await storage.entered.future;
    storage.release.complete();
    await rejected;
    expect(f.lock.isUnlocked, isFalse);
    expect(AppLockCredential.decode((await const FlutterSecureStorage()
        .read(key: _credentialKey))!).signCount, 4);
  });

  test('concurrent issuance retires both pending attempts; retry succeeds', () async {
    final f = _Fixture();
    await f.start();
    final pending = Completer<AppLockAssertion>();
    f.authenticator.pending = pending;
    final issue = f.lock.issueVaultAdmissionProof();
    final rejected = expectLater(issue, _refusal);
    await expectLater(f.lock.issueVaultAdmissionProof(), _refusal);
    pending.complete(const AppLockAssertion(signCount: 6));
    await rejected;
    f.authenticator.pending = null;
    final retry = await f.lock.issueVaultAdmissionProof();
    f.lock.consumeVaultAdmissionProof(retry, owner: _a);
  });

  test('detach invalidates a ticket before any later resume', () async {
    final f = _Fixture();
    await f.start();
    final proof = await f.lock.issueVaultAdmissionProof();
    f.lock.noteDetached();
    f.lock.noteResumed();
    expect(() => f.lock.consumeVaultAdmissionProof(proof, owner: _a), _refusal);
    final retry = await f.lock.issueVaultAdmissionProof();
    f.lock.consumeVaultAdmissionProof(retry, owner: _a);
  });

  test('live guard retirement is synchronous before a new login response', () async {
    final f = _Fixture();
    await f.start();
    final epoch = AuthService.authEpoch;
    final guard = f.lock.consumeVaultAdmissionProof(
        await f.lock.issueVaultAdmissionProof(), owner: _a);
    expect(guard.claim(_a, epoch), isTrue);
    var calls = 0;
    expect(guard.watchRetirement(_a, epoch, () { calls++; }), isTrue);
    expect(guard.watchRetirement(_a, epoch, () { fail('second watcher'); }), isFalse);
    expect(guard.activate(_a, epoch), isTrue);
    expect(guard.checkSession(_a, epoch), isTrue);
    f.pendingLogin = Completer<http.Response>();
    final transition = f.auth.signInWithEmail('b@example.invalid', 'fixture');
    expect(calls, 1);
    expect(guard.checkSession(_a, epoch), isFalse);
    expect(guard.activate(_a, epoch), isFalse);
    f.pendingLogin!.complete(_login(_b));
    await transition;
    f.lock.lock();
    expect(calls, 1);
  });

  test('pending guard retires on background and cannot revive on resume', () async {
    final f = _Fixture();
    await f.start();
    final epoch = AuthService.authEpoch;
    final guard = f.lock.consumeVaultAdmissionProof(
        await f.lock.issueVaultAdmissionProof(), owner: _a);
    expect(guard.claim(_a, epoch), isTrue);
    var calls = 0;
    expect(guard.watchRetirement(_a, epoch, () { calls++; }), isTrue);
    f.lock.noteBackgrounded();
    expect(calls, 1);
    f.lock.noteResumed();
    expect(guard.checkPending(_a, epoch), isFalse);
    expect(guard.activate(_a, epoch), isFalse);
    expect(guard.checkSession(_a, epoch), isFalse);
    f.lock.noteDetached();
    expect(calls, 1);
  });

  test('replacement proof retires old active guard exactly once', () async {
    final f = _Fixture();
    await f.start();
    final epoch = AuthService.authEpoch;
    final guard = f.lock.consumeVaultAdmissionProof(
        await f.lock.issueVaultAdmissionProof(), owner: _a);
    expect(guard.claim(_a, epoch), isTrue);
    var calls = 0;
    expect(guard.watchRetirement(_a, epoch, () { calls++; }), isTrue);
    expect(guard.activate(_a, epoch), isTrue);
    final replacement = f.lock.consumeVaultAdmissionProof(
        await f.lock.issueVaultAdmissionProof(), owner: _a);
    expect(calls, 1);
    expect(guard.checkSession(_a, epoch), isFalse);
    expect(replacement.claim(_a, epoch), isTrue);
    expect(replacement.activate(_a, epoch), isTrue);
    expect(replacement.checkSession(_a, epoch), isTrue);
  });

  test('adapter rejects unknown phases and routes one-shot guard through retirement', () async {
    final f = _Fixture();
    await f.start();
    final epoch = AuthService.authEpoch;
    final adapter = D1AdmissionGuardAdapter(f.lock.consumeVaultAdmissionProof(
      await f.lock.issueVaultAdmissionProof(), owner: _a));
    expect(adapter.dispatch('unknown', _a, epoch), isFalse);
    expect(adapter.dispatch('session', _a, epoch), isFalse);
    expect(adapter.dispatch('pending', _a, epoch), isFalse);
    expect(adapter.dispatch('claim', _a, epoch), isTrue);
    expect(adapter.dispatch('claim', _a, epoch), isFalse);
    expect(adapter.dispatch('watch', _a, epoch), isFalse);
    var retired = 0;
    expect(adapter.dispatch('watch', _a, epoch, onRetired: () { retired++; }), isTrue);
    expect(adapter.dispatch('watch', _a, epoch, onRetired: () { fail('second watcher'); }), isFalse);
    expect(adapter.dispatch('pending', _b, epoch), isFalse);
    expect(adapter.dispatch('pending', _a, epoch + 1), isFalse);
    expect(adapter.dispatch('pending', _a, epoch), isTrue);
    expect(adapter.dispatch('activate', _a, epoch), isTrue);
    expect(adapter.dispatch('session', _a, epoch), isTrue);
    f.lock.lock();
    expect(retired, 1);
    expect(adapter.dispatch('session', _a, epoch), isFalse);
    expect(adapter.dispatch('activate', _a, epoch), isFalse);
    f.lock.noteDetached();
    expect(retired, 1);
  });

  test('identity change during platform assertion rejects issuance', () async {
    final f = _Fixture();
    await f.start();
    final pending = Completer<AppLockAssertion>();
    f.authenticator.pending = pending;
    final issue = f.lock.issueVaultAdmissionProof();
    final rejected = expectLater(issue, _refusal);
    await f.auth.signInWithEmail('b@example.invalid', 'fixture');
    pending.complete(const AppLockAssertion(signCount: 6));
    await rejected;
    expect(f.lock.isUnlocked, isFalse);
  });

  test('CONV-03B1 guest cannot reach durable backend', () async {
    final f = _Fixture();
    await f.start(signIn: false);
    final backend = _RuntimeBackend();
    await expectLater(D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit(),
        throwsA(isA<D1RuntimeAdmissionException>()));
    expect(backend.calls, 0);
  });

  test('CONV-03B1 fresh identity and assertion expose only guarded evidence', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend();
    final session = await D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit();
    expect(f.authenticator.calls, 1);
    expect(session.isActive, isTrue);
    final result = await session.readEvidence(_runtimeUuid);
    expect(result!.originalRawValue, 7.83);
    expect(result.originalUnit, GlucoseSourceUnit.mmolL);
    f.lock.lock();
    expect(session.isActive, isFalse);
    await expectLater(session.readEvidence(_runtimeUuid),
        throwsA(isA<D1RuntimeAdmissionException>()));
    expect(backend.last!.reads, 1);
    expect(backend.last!.retireCalls, 1);
  });

  test('CONV-03C admitted D5 display keeps original evidence and refuses after lock', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend();
    final session = await D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit();
    final mg = await session.readDisplay(_runtimeUuid, GlucoseSourceUnit.mgDl);
    final mmol = await session.readDisplay(_runtimeUuid, GlucoseSourceUnit.mmolL);
    expect(mg!.numericText, '141');
    expect(mg.unit, GlucoseSourceUnit.mgDl);
    expect(mmol!.numericText, '7.8');
    expect(mmol.unit, GlucoseSourceUnit.mmolL);
    final evidence = await session.readEvidence(_runtimeUuid);
    expect(evidence!.originalRawValue, 7.83);
    expect(evidence.originalUnit, GlucoseSourceUnit.mmolL);
    f.lock.lock();
    await expectLater(session.readDisplay(_runtimeUuid, GlucoseSourceUnit.mgDl),
        throwsA(isA<D1RuntimeAdmissionException>()));
    expect(backend.last!.reads, 3);
    expect(backend.last!.retireCalls, 1);
  });

  test('CONV-03C late projection never escapes A-B-A or retires successor', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend();
    final admission = D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend);
    final a = await admission.admit();
    final old = backend.last!;
    old.delayedRead = Completer<GlucoseQuantityEvidence?>();
    final projection = a.readDisplay(_runtimeUuid, GlucoseSourceUnit.mgDl);
    final refused = expectLater(projection, throwsA(isA<D1RuntimeAdmissionException>()));
    await old.readEntered.future.timeout(const Duration(seconds: 5));
    await f.auth.signInWithEmail('b@example.invalid', 'fixture');
    final b = await admission.admit();
    await f.auth.signInWithEmail('a@example.invalid', 'fixture');
    final next = await admission.admit();
    old.delayedRead!.complete(GlucoseQuantityEvidence.userEntry(
        originalValue: 7.83, declaredUnit: GlucoseSourceUnit.mmolL));
    await refused;
    expect(b.isActive, isFalse);
    expect(next.isActive, isTrue);
    expect(backend.last!.retireCalls, 0);
    expect(old.retireCalls, 1);
    await next.retire();
  });

  test('CONV-03C absent evidence is not a fabricated display', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend();
    final session = await D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit();
    final lease = backend.last!;
    lease.delayedRead = Completer<GlucoseQuantityEvidence?>();
    final work = session.readDisplay(_runtimeUuid, GlucoseSourceUnit.mgDl);
    await lease.readEntered.future.timeout(const Duration(seconds: 5));
    lease.delayedRead!.complete(null);
    expect(await work, isNull);
    expect(session.isActive, isTrue);
    await session.retire();
  });

  test('CONV-03B1 late acquisition after lock is retired, never published', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend()..delayed = Completer<D1DurableRuntimeLease>();
    final pending = D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit();
    final refused = expectLater(pending, throwsA(isA<D1RuntimeAdmissionException>()));
    final acquisition = await backend.entered.future;
    f.lock.lock();
    expect(acquisition.isCancelled, isTrue);
    expect(acquisition.isPending, isFalse);
    await acquisition.cancelled;
    final lease = _RuntimeLease(acquisition.identity, acquisition.acquisitionId);
    backend.delayed!.complete(lease);
    await refused;
    expect(lease.retireCalls, 1);
    expect(lease.reads, 0);
  });

  test('CONV-03B1 wrong durable identity is refused without touching foreign lease', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend()..delayed = Completer<D1DurableRuntimeLease>();
    final pending = D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit();
    final refused = expectLater(pending, throwsA(isA<D1RuntimeAdmissionException>()));
    final acquisition = await backend.entered.future;
    final foreign = _RuntimeLease((owner: _b, epoch: acquisition.identity.epoch,
        generation: acquisition.identity.generation), acquisition.acquisitionId);
    backend.delayed!.complete(foreign);
    await refused;
    expect(foreign.retireCalls, 0);
    expect(foreign.reads, 0);
  });

  test('CONV-03B1 A-B-A late read cannot escape or retire successor', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend();
    final admission = D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend);
    final a = await admission.admit();
    final old = backend.last!;
    old.delayedRead = Completer<GlucoseQuantityEvidence?>();
    final reading = a.readEvidence(_runtimeUuid);
    final refused = expectLater(reading, throwsA(isA<D1RuntimeAdmissionException>()));
    await old.readEntered.future.timeout(const Duration(seconds: 5));
    await f.auth.signInWithEmail('b@example.invalid', 'fixture');
    expect(a.isActive, isFalse);
    final b = await admission.admit();
    await f.auth.signInWithEmail('a@example.invalid', 'fixture');
    expect(b.isActive, isFalse);
    final next = await admission.admit();
    old.delayedRead!.complete(GlucoseQuantityEvidence.userEntry(
        originalValue: 7.83, declaredUnit: GlucoseSourceUnit.mmolL));
    await refused;
    expect(next.isActive, isTrue);
    expect(backend.last!.retireCalls, 0);
    expect(old.retireCalls, 1);
    await next.retire();
  });

  test('CONV-03B1 durable fence loss prevents read despite local unlock', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend();
    final session = await D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit();
    backend.last!.current = false;
    await expectLater(session.readEvidence(_runtimeUuid),
        throwsA(isA<D1RuntimeAdmissionException>()));
    expect(backend.last!.reads, 0);
    expect(session.isActive, isFalse);
  });

  test('CONV-03B1 cached identity cannot reach durable backend', () async {
    FlutterSecureStorage.setMockInitialValues({
      _credentialKey: _credential.encode(), _requiredKey: 'required',
      _tokenKey: _token(_a),
      _bindingKey: jsonEncode({'token': _token(_a), 'user_id': _a}),
    });
    final f = _Fixture();
    await f.start(signIn: false);
    final backend = _RuntimeBackend();
    expect(f.auth.boundNativeAccountId, _a);
    await expectLater(D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit(),
        throwsA(isA<D1RuntimeAdmissionException>()));
    expect(backend.calls, 0);
    expect(f.authenticator.calls, 0);
  });

  test('CONV-03B1 expired durable acquisition cannot publish session', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend()..delayed = Completer<D1DurableRuntimeLease>();
    final pending = D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit();
    final refused = expectLater(pending, throwsA(isA<D1RuntimeAdmissionException>()));
    final acquisition = await backend.entered.future;
    f.elapsed = const Duration(seconds: 30);
    final lease = _RuntimeLease(acquisition.identity, acquisition.acquisitionId);
    backend.delayed!.complete(lease);
    await refused;
    expect(lease.retireCalls, 1);
    expect(lease.reads, 0);
  });

  test('CONV-03B1 failed retirement remains visible and cannot reopen local authority', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend();
    final session = await D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit();
    final lease = backend.last!..failRetirement = true;
    await expectLater(session.retire(), throwsA(isA<D1RuntimeAdmissionException>()));
    expect(session.durableRetirementFailed, isTrue);
    expect(session.isActive, isFalse);
    lease.failRetirement = false;
    await session.retire();
    expect(session.durableRetirementFailed, isFalse);
    expect(session.isActive, isFalse);
    expect(lease.retireCalls, 2);
  });

  test('CONV-03B2a.1 same identity replacement has distinct acquisition fence', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend();
    final admission = D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend);
    final first = await admission.admit();
    final firstRequest = backend.lastAcquisition!;
    final firstLease = backend.last!;
    expect(firstRequest.isPending, isFalse);
    expect(firstRequest.isSessionCurrent, isTrue);
    final second = await admission.admit();
    final secondRequest = backend.lastAcquisition!;
    expect(secondRequest.identity, firstRequest.identity);
    expect(secondRequest.acquisitionId, isNot(firstRequest.acquisitionId));
    expect(secondRequest.acquisitionId, matches(RegExp(r'^[a-f0-9]{64}$')));
    expect(firstRequest.isCancelled, isTrue);
    await firstRequest.cancelled;
    expect(first.isActive, isFalse);
    expect(second.isActive, isTrue);
    await first.retire();
    expect(firstLease.retireCalls, 1);
    expect(backend.last!.retireCalls, 0);
    await second.retire();
    expect(secondRequest.isCancelled, isTrue);
    expect(secondRequest.isSessionCurrent, isFalse);
  });

  test('CONV-03B2a.1 same owner stale acquisition is never read or revoked', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend();
    final admission = D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend);
    final first = await admission.admit();
    final oldLease = backend.last!;
    final oldRequest = backend.lastAcquisition!;
    backend.delayed = Completer<D1DurableRuntimeLease>();
    backend.entered = Completer<D1RuntimeAcquisition>();
    final pending = admission.admit();
    final refused = expectLater(pending, throwsA(isA<D1RuntimeAdmissionException>()));
    final next = await backend.entered.future.timeout(const Duration(seconds: 5));
    expect(next.acquisitionId, isNot(oldRequest.acquisitionId));
    expect(next.identity, oldRequest.identity);
    expect(first.isActive, isFalse);
    await first.retire();
    expect(oldLease.retireCalls, 1);
    backend.delayed!.complete(oldLease);
    await refused;
    expect(next.isCancelled, isTrue);
    expect(oldLease.retireCalls, 1);
    expect(oldLease.reads, 0);
  });

  test('B2a.3b one PRF proof and opaque one-shot handle, no legacy fallback', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    expect(f.lock.isUnlocked, isFalse);
    final backend = _RuntimeBackend()..takePrf = true;
    final session = await D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    expect(prf.calls, 1);
    expect(f.authenticator.calls, 0);
    expect(prf.owner, _a);
    expect(prf.credential!.credentialId, _d1Credential.credentialId);
    expect(prf.credential!.signCount, _d1Credential.signCount);
    expect(backend.possession, same(prf.last));
    expect(prf.acquiredId, backend.lastAcquisition!.acquisitionId);
    expect(backend.possession!.isLive, isTrue);
    expect(session.isActive, isTrue);
    expect(f.lock.isUnlocked, isFalse);
    expect(() => backend.lastAcquisition!.takePrfPossession(), throwsA(isA<D1RuntimeAdmissionException>()));
    await session.retire();
    expect(prf.last!.isLive, isFalse);
    expect(session.isActive, isFalse);
  });

  test('B2a.3b default legacy mode refuses PRF before invoking backend', () async {
    final f = _Fixture();
    await f.start();
    final prf = _Prf();
    final backend = _RuntimeBackend()..takePrf = true;
    await expectLater(D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit(), _refusal);
    expect(prf.calls, 0);
    expect(f.authenticator.calls, 0);
    expect(backend.calls, 0);
  });

  test('B2a.3b absent PRF never calls backend or legacy authenticator', () async {
    final f = _Fixture();
    final prf = _Prf()..refuse = true;
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    await expectLater(D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit(), _refusal);
    expect(f.authenticator.calls, 0);
    expect(backend.calls, 0);
  });

  test('B2a.3b lock during PRF rejects late handle and revokes it', () async {
    final f = _Fixture();
    final prf = _Prf()..delayed = Completer<D1PrfPossession>();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final result = D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final refused = expectLater(result, _refusal);
    await prf.entered.future;
    expect(prf.pending!(), isTrue);
    f.lock.lock();
    expect(prf.pending!(), isFalse);
    final late = _PrfPossession();
    prf.delayed!.complete(late);
    await refused;
    expect(late.isLive, isFalse);
    expect(backend.calls, 0);
  });

  test('B2a.3b backend without possession cannot activate', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend();
    await expectLater(D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit(),
        throwsA(isA<D1RuntimeAdmissionException>()));
    expect(prf.last!.isLive, isFalse);
    expect(backend.last!.retireCalls, 1);
  });

  test('B2a.3b wrong owner burns ticket and revokes PRF handle', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final proof = await f.lock.issuePrfVaultAdmissionProof(prf);
    expect(() => f.lock.consumeVaultAdmissionProof(proof, owner: _b), _refusal);
    expect(prf.last!.isLive, isFalse);
    expect(() => f.lock.consumeVaultAdmissionProof(proof, owner: _a), _refusal);
  });

  test('B2a.3b replacement revokes old handle without touching successor', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final admission = D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf);
    final first = await admission.admit();
    final old = prf.last!;
    final next = await admission.admit();
    expect(old.isLive, isFalse);
    expect(first.isActive, isFalse);
    expect(prf.last!.isLive, isTrue);
    await first.retire();
    expect(next.isActive, isTrue);
    expect(prf.last!.isLive, isTrue);
    f.lock.noteBackgrounded();
    expect(prf.last!.isLive, isFalse);
    expect(next.isActive, isFalse);
  });

  test('B2a.3b expiry before PRF ACK rejects and revokes late handle', () async {
    final f = _Fixture();
    final prf = _Prf()..delayed = Completer<D1PrfPossession>();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final result = D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final refused = expectLater(result, _refusal);
    await prf.entered.future;
    f.elapsed = const Duration(seconds: 30);
    expect(prf.pending!(), isFalse);
    final late = _PrfPossession();
    prf.delayed!.complete(late);
    await refused;
    expect(late.isLive, isFalse);
    expect(backend.calls, 0);
  });

  test('B2a.3b identity transition before PRF ACK destroys the late handle', () async {
    final f = _Fixture();
    final prf = _Prf()..delayed = Completer<D1PrfPossession>();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final result = D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final refused = expectLater(result, _refusal);
    await prf.entered.future;
    f.pendingLogin = Completer<http.Response>();
    final transition = f.auth.signInWithEmail('b@example.invalid', 'fixture');
    expect(prf.pending!(), isFalse);
    final late = _PrfPossession();
    prf.delayed!.complete(late);
    await refused;
    expect(late.isLive, isFalse);
    expect(backend.calls, 0);
    f.pendingLogin!.complete(_login(_b));
    await transition;
  });

  test('B2a.3b lock after handle handoff before durable lease ACK', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()
      ..takePrf = true
      ..delayed = Completer<D1DurableRuntimeLease>();
    final pending = D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final refused = expectLater(pending, throwsA(isA<D1RuntimeAdmissionException>()));
    final request = await backend.entered.future;
    expect(backend.possession!.isLive, isTrue);
    f.lock.lock();
    expect(request.isCancelled, isTrue);
    expect(backend.possession!.isLive, isFalse);
    final lease = _RuntimeLease(request.identity, request.acquisitionId);
    backend.delayed!.complete(lease);
    await refused;
    expect(lease.retireCalls, 1);
    expect(lease.reads, 0);
  });

  test('B2b.1 dedicated admission reopens from lock with immutable floor', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final admission = D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf);
    final first = await admission.admit();
    final old = prf.last!;
    f.lock.lock();
    expect(old.isLive, isFalse);
    expect(first.isActive, isFalse);
    final second = await admission.admit();
    expect(second.isActive, isTrue);
    expect(f.authenticator.calls, 0);
    expect(prf.calls, 2);
    expect(prf.credential!.signCount, _d1Credential.signCount);
    const store = FlutterSecureStorage();
    expect(await store.read(key: _d1CredentialKey), _d1Credential.encode());
    expect(await store.read(key: _credentialKey), _credential.encode());
    expect(f.lock.isUnlocked, isFalse);
    await second.retire();
  });

  test('B2b.1 dedicated mode rejects all legacy mutation and admission paths', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend();
    expect(f.lock.canOptOutOfAppLock, isFalse);
    for (final action in <Future<void> Function()>[
      f.lock.unlock, f.lock.configure, f.lock.recoverWithVerifiedRemoteAccount,
      f.lock.continueWithoutAppLock, f.lock.enableForCurrentVault,
      f.lock.disableForCurrentVault,
    ]) {
      await expectLater(action(), _refusal);
    }
    await expectLater(f.lock.issueVaultAdmissionProof(), _refusal);
    await expectLater(D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit(), _refusal);
    expect(backend.calls, 0);
    expect(f.authenticator.calls, 0);
    expect(prf.calls, 0);
    const store = FlutterSecureStorage();
    expect(await store.read(key: _d1CredentialKey), _d1Credential.encode());
    expect(await store.read(key: _credentialKey), _credential.encode());
  });

  test('B2b.1 missing dedicated credential refuses without copying legacy', () async {
    FlutterSecureStorage.setMockInitialValues({
      _credentialKey: _credential.encode(), _requiredKey: 'required',
    });
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    expect(f.lock.recoveryRequired, isTrue);
    expect(f.lock.isConfigured, isFalse);
    await expectLater(D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit(), _refusal);
    expect(prf.calls, 0);
    expect(backend.calls, 0);
    expect(await const FlutterSecureStorage().read(key: _d1CredentialKey), isNull);
  });

  test('B2b.1 same legacy credential or public key cannot provision candidate', () async {
    for (final shared in <AppLockCredential>[
      _credential,
      const AppLockCredential(credentialId: 'ERITFA',
          publicKeySpki: 'BQYHCA', rpId: 'patient.example',
          origin: 'https://patient.example', signCount: 2),
    ]) {
      FlutterSecureStorage.setMockInitialValues({
        _credentialKey: _credential.encode(), _requiredKey: 'required',
        _d1CredentialKey: shared.encode(),
      });
      final f = _Fixture();
      final prf = _Prf();
      await f.start(prf: prf);
      expect(f.lock.recoveryRequired, isTrue);
      final backend = _RuntimeBackend()..takePrf = true;
      await expectLater(D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit(), _refusal);
      expect(prf.calls, 0);
      expect(backend.calls, 0);
    }
  });

  test('B2b.1 foreign acquirer refused before assertion', () async {
    final f = _Fixture();
    final prf = _Prf(), foreign = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    await expectLater(D1RuntimeAdmission(f.auth, f.lock, backend, prf: foreign).admit(), _refusal);
    expect(prf.calls, 0);
    expect(foreign.calls, 0);
    expect(backend.calls, 0);
  });

  test('B2b.1 legacy counter advancement cannot replace dedicated floor', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    const store = FlutterSecureStorage();
    await store.write(key: _credentialKey, value: _credential.copyWith(signCount: 900).encode());
    await f.lock.initialize();
    final backend = _RuntimeBackend()..takePrf = true;
    final session = await D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    expect(prf.credential!.signCount, _d1Credential.signCount);
    expect(prf.credential!.credentialId, _d1Credential.credentialId);
    expect(f.authenticator.calls, 0);
    expect(AppLockCredential.decode((await store.read(key: _credentialKey))!).signCount, 900);
    await session.retire();
  });

  test('B2b.1 ambiguous legacy encoding fails closed before candidate assertion', () async {
    const ambiguous = AppLockCredential(
      credentialId: 'CQoLDA==', publicKeySpki: 'BQYHCA',
      rpId: 'patient.example', origin: 'https://patient.example', signCount: 4,
    );
    FlutterSecureStorage.setMockInitialValues({
      _credentialKey: ambiguous.encode(), _requiredKey: 'required',
      _d1CredentialKey: _d1Credential.encode(),
    });
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    expect(f.lock.recoveryRequired, isTrue);
    final backend = _RuntimeBackend()..takePrf = true;
    await expectLater(D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit(), _refusal);
    expect(prf.calls, 0);
    expect(backend.calls, 0);
  });

  test('C2 read-only presentation projects only its admitted record', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final session = await D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final view = D1ReadOnlyPresentation(session: session, uuid: _runtimeUuid, onChange: () {});
    addTearDown(view.close);
    await view.read(GlucoseSourceUnit.mgDl);
    expect(view.display!.numericText, '141');
    await view.read(GlucoseSourceUnit.mmolL);
    expect(view.display!.numericText, '7.8');
    view.close();
    expect(view.display, isNull);
    expect(view.active, isFalse);
    await view.read(GlucoseSourceUnit.mgDl);
    expect(backend.last!.reads, 2);
    expect(f.authenticator.calls, 0);
  });

  test('C2 lock invalidation clears an existing presentation without polling', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final session = await D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final invalidated = Completer<void>();
    late D1ReadOnlyPresentation view;
    view = D1ReadOnlyPresentation(session: session, uuid: _runtimeUuid,
        onChange: () { if (!view.active && !invalidated.isCompleted) invalidated.complete(); });
    addTearDown(view.close);
    await view.read(GlucoseSourceUnit.mgDl);
    expect(view.display, isNotNull);
    f.lock.lock();
    expect(view.display, isNull);
    await invalidated.future.timeout(const Duration(seconds: 1));
    expect(view.active, isFalse);
  });

  test('C2 late read after lock cannot republish evidence', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final session = await D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final view = D1ReadOnlyPresentation(session: session, uuid: _runtimeUuid, onChange: () {});
    addTearDown(view.close);
    final lease = backend.last!;
    lease.delayedRead = Completer<GlucoseQuantityEvidence?>();
    final pending = view.read(GlucoseSourceUnit.mgDl);
    await lease.readEntered.future;
    f.lock.lock();
    lease.delayedRead!.complete(GlucoseQuantityEvidence.userEntry(
        originalValue: 7.83, declaredUnit: GlucoseSourceUnit.mmolL));
    await pending;
    expect(view.display, isNull);
    expect(view.active, isFalse);
  });

  test('C2 a lost durable fence removes controls even before any read', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final session = await D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final view = D1ReadOnlyPresentation(session: session, uuid: _runtimeUuid, onChange: () {});
    addTearDown(view.close);
    backend.last!.current = false;
    await view.confirmCurrent();
    expect(view.active, isFalse);
    expect(view.display, isNull);
    expect(backend.last!.reads, 0);
  });

  test('C2 stalled durable verification clears rendered evidence', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final session = await D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final view = D1ReadOnlyPresentation(session: session, uuid: _runtimeUuid, onChange: () {});
    addTearDown(view.close);
    await view.read(GlucoseSourceUnit.mgDl);
    expect(view.display, isNotNull);
    backend.last!.delayedVerify = Completer<bool>();
    await view.confirmCurrent().timeout(const Duration(seconds: 4));
    expect(view.active, isFalse);
    expect(view.display, isNull);
    backend.last!.delayedVerify!.complete(true);
    await Future<void>.delayed(Duration.zero);
    expect(view.display, isNull);
  });

  test('C2 stalled read is bounded and late completion cannot republish', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final session = await D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final view = D1ReadOnlyPresentation(session: session, uuid: _runtimeUuid, onChange: () {});
    addTearDown(view.close);
    final lease = backend.last!;
    lease.delayedRead = Completer<GlucoseQuantityEvidence?>();
    await view.read(GlucoseSourceUnit.mgDl).timeout(const Duration(seconds: 7));
    expect(view.active, isFalse);
    expect(view.display, isNull);
    lease.delayedRead!.complete(GlucoseQuantityEvidence.userEntry(
        originalValue: 7.83, declaredUnit: GlucoseSourceUnit.mmolL));
    await Future<void>.delayed(Duration.zero);
    expect(view.display, isNull);
  });

  test('C2 invalid record selection refuses without reading the backend', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final session = await D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final view = D1ReadOnlyPresentation(session: session, uuid: 'invalid', onChange: () {});
    addTearDown(view.close);
    await view.read(GlucoseSourceUnit.mgDl);
    expect(view.active, isFalse);
    expect(view.display, isNull);
    expect(backend.last!.reads, 0);
  });

  testWidgets('C2 replacing admission composition clears evidence and retires the old lease', (tester) async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final first = _RuntimeBackend()..takePrf = true;
    final second = _RuntimeBackend()..takePrf = true;
    final a = D1RuntimeAdmission(f.auth, f.lock, first, prf: prf);
    final b = D1RuntimeAdmission(f.auth, f.lock, second, prf: prf);
    Widget host(D1RuntimeAdmission admission) => MaterialApp(
      locale: const Locale('fr'),
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      home: D1AdmittedWebCandidate(auth: f.auth, lock: f.lock, admission: admission),
    );
    await tester.pumpWidget(host(a));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Ouvrir le coffre'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('mg/dL'));
    await tester.pumpAndSettle();
    expect(find.text('141 mg/dL'), findsOneWidget);
    final old = first.last!;
    await tester.pumpWidget(host(b));
    await tester.pumpAndSettle();
    expect(find.text('141 mg/dL'), findsNothing);
    expect(find.text('Ouvrir le coffre'), findsOneWidget);
    expect(old.current, isFalse);
    expect(second.calls, 0);
    await tester.tap(find.text('Ouvrir le coffre'));
    await tester.pumpAndSettle();
    expect(second.calls, 1);
    expect(find.text('141 mg/dL'), findsNothing);
    await tester.pumpWidget(const SizedBox());
    await tester.pumpAndSettle();
  });


  test('B-TIME 24h ceiling refuses before assertion or backend acquisition', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend();
    f.timeElapsed = const Duration(hours: 24);
    await expectLater(D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit(),
        _refusal);
    expect(f.authenticator.calls, 0);
    expect(backend.calls, 0);
  });

  test('B-TIME missing continuity refuses even with verified identity', () async {
    final f = _Fixture();
    await f.start();
    f.auth.didChangeAppLifecycleState(AppLifecycleState.hidden);
    f.auth.didChangeAppLifecycleState(AppLifecycleState.resumed);
    expect(f.auth.verifiedNativeAdmissionGeneration, isNotNull);
    final backend = _RuntimeBackend();
    await expectLater(D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit(),
        _refusal);
    expect(f.authenticator.calls, 0);
    expect(backend.calls, 0);
  });

  test('B-TIME expiry during acquisition retires rather than publishes', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend()..delayed = Completer<D1DurableRuntimeLease>();
    f.timeElapsed = const Duration(hours: 23, minutes: 59, seconds: 59);
    final pending = D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit();
    final refused = expectLater(pending, throwsA(isA<D1RuntimeAdmissionException>()));
    final acquisition = await backend.entered.future;
    f.timeElapsed = const Duration(hours: 24);
    expect(acquisition.isPending, isFalse);
    final lease = _RuntimeLease(acquisition.identity, acquisition.acquisitionId);
    backend.delayed!.complete(lease);
    await refused;
    expect(lease.retireCalls, 1);
    expect(lease.reads, 0);
  });

  test('B-TIME existing session and display cannot deliver after ceiling', () async {
    final f = _Fixture();
    await f.start();
    final backend = _RuntimeBackend();
    f.timeElapsed = const Duration(hours: 23, minutes: 59, seconds: 59);
    final session = await D1RuntimeAdmission.legacyFixture(f.auth, f.lock, backend).admit();
    final view = D1ReadOnlyPresentation(session: session, uuid: _runtimeUuid, onChange: () {});
    addTearDown(view.close);
    await view.read(GlucoseSourceUnit.mgDl);
    expect(view.display, isNotNull);
    f.timeElapsed = const Duration(hours: 24);
    expect(session.isActive, isFalse);
    expect(view.display, isNull);
    await view.confirmCurrent();
    await session.retire();
    expect(view.active, isFalse);
    expect(backend.last!.reads, 1);
    expect(backend.last!.retireCalls, 1);
  });

  test('B-TIME PRF expiry before assertion refuses without reaching backend', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    f.timeElapsed = const Duration(hours: 24);
    await expectLater(D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit(), _refusal);
    expect(prf.calls, 0);
    expect(backend.calls, 0);
  });

  test('B-TIME PRF expiry during assertion revokes late possession', () async {
    final f = _Fixture();
    final prf = _Prf()..delayed = Completer<D1PrfPossession>();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final pending = D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final refused = expectLater(pending, _refusal);
    await prf.entered.future;
    f.timeElapsed = const Duration(hours: 24);
    expect(prf.pending!(), isFalse);
    final late = _PrfPossession();
    prf.delayed!.complete(late);
    await refused;
    expect(late.isLive, isFalse);
    expect(backend.calls, 0);
  });

  test('B-TIME dedicated PRF acquisition expires before lease publication', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true
        ..delayed = Completer<D1DurableRuntimeLease>();
    final pending = D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final refused = expectLater(pending, throwsA(isA<D1RuntimeAdmissionException>()));
    final acquisition = await backend.entered.future;
    f.timeElapsed = const Duration(hours: 24);
    expect(acquisition.isPending, isFalse);
    final lease = _RuntimeLease(acquisition.identity, acquisition.acquisitionId);
    backend.delayed!.complete(lease);
    await refused;
    expect(prf.last!.isLive, isFalse);
    expect(lease.retireCalls, 1);
    expect(lease.reads, 0);
  });

  test('B-TIME dedicated PRF late read never publishes after expiry', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf);
    final backend = _RuntimeBackend()..takePrf = true;
    final session = await D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final lease = backend.last!;
    lease.delayedRead = Completer<GlucoseQuantityEvidence?>();
    final reading = session.readEvidence(_runtimeUuid);
    final refused = expectLater(reading, throwsA(isA<D1RuntimeAdmissionException>()));
    await lease.readEntered.future;
    f.timeElapsed = const Duration(hours: 24);
    lease.delayedRead!.complete(GlucoseQuantityEvidence.userEntry(
        originalValue: 7.83, declaredUnit: GlucoseSourceUnit.mmolL));
    await refused;
    expect(prf.last!.isLive, isFalse);
    expect(lease.retireCalls, 1);
  });

  test('B-TIME explicit watch automatically retires PRF session without interaction', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf, watchTime: true);
    final backend = _RuntimeBackend()..takePrf = true;
    final session = await D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final lease = backend.last!;
    f.timeElapsed = const Duration(hours: 24);
    await session.locallyRetired.timeout(const Duration(seconds: 3));
    await session.retire();
    expect(prf.last!.isLive, isFalse);
    expect(session.isActive, isFalse);
    expect(lease.retireCalls, 1);
    expect(lease.reads, 0);
  });

  test('B-TIME automatic retirement clears rendered projection without interaction', () async {
    final f = _Fixture();
    final prf = _Prf();
    await f.start(prf: prf, watchTime: true);
    final backend = _RuntimeBackend()..takePrf = true;
    final session = await D1RuntimeAdmission(f.auth, f.lock, backend, prf: prf).admit();
    final cleared = Completer<void>();
    late final D1ReadOnlyPresentation view;
    view = D1ReadOnlyPresentation(session: session, uuid: _runtimeUuid, onChange: () {
      if (!view.active && !cleared.isCompleted) cleared.complete();
    });
    addTearDown(view.close);
    await view.read(GlucoseSourceUnit.mgDl);
    expect(view.display, isNotNull);
    f.timeElapsed = const Duration(hours: 24);
    await cleared.future.timeout(const Duration(seconds: 3));
    await session.retire();
    expect(view.display, isNull);
    expect(prf.last!.isLive, isFalse);
    expect(backend.last!.retireCalls, 1);
  });
}
