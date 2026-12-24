// ignore_for_file: experimental_member_use
import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:cryptography/cryptography.dart';
import 'package:drift/drift.dart';
import 'package:drift/remote.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/services/auth_service.dart';
import 'package:amina/services/patient_vault_session_controller.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_secure_storage/test/test_flutter_secure_storage_platform.dart';
import 'package:flutter_secure_storage_platform_interface/flutter_secure_storage_platform_interface.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:web/web.dart' as web;

import 'vault_key_envelope.dart';
import 'web_port_channel.dart';

@JS('window.__d1SyntheticRecoveryA')
external JSString get _recoveryFixtureA;
@JS('window.__d1SyntheticRecoveryB')
external JSString get _recoveryFixtureB;
@JS('window.__d1ProbeVaultDeks')
external set _probeVaultDeks(JSObject value);
@JS('window.__d1ProbeVaultDeks')
external JSObject get _probeVaultDeks;

final _runId = Uri.base.queryParameters['run'] ?? 'd1-worker-poc';
final _scopeA = PatientVaultScope.nativeDjango(734);
final _scopeB = PatientVaultScope.nativeDjango(812);
final _vaultA = _scopeA.databaseName;
final _vaultB = _scopeB.databaseName;
const _passA = 'synthetic-user-passphrase-A-2026';
const _passB = 'synthetic-user-passphrase-B-2026';
const _newPassA = 'synthetic-user-passphrase-A-rotated-2026';
const _wrongPass = 'synthetic-wrong-passphrase-2026';
const _wrongRecovery = 'synthetic-wrong-recovery-code-2026';
const _sentinelA = 'D1_SYNTHETIC_PATIENT_A_93ad';
const _sentinelB = 'D1_SYNTHETIC_PATIENT_B_71c4';

Future<void> main() async {
  _probeVaultDeks = <String, String>{}.jsify() as JSObject;
  final checks = <String, Object?>{};
  try {
    final phase = Uri.base.queryParameters['phase'] ?? 'all';
    final recoveryA = _recoveryFixtureA.toDart;
    final recoveryB = _recoveryFixtureB.toDart;
    if (phase == 'authLifecycle') {
      final apiRequests = await _runAuthLifecycle(checks);
      _publish({
        'status': 'PASS',
        'phase': phase,
        'checks': checks,
        'storage_names': {'vaultA': _vaultA, 'vaultB': _vaultB},
        'synthetic_api_requests': apiRequests,
      });
      return;
    }
    if (phase == 'seed' || phase == 'all') {
      await _createAndWrite(_scopeA, _passA, recoveryA, _sentinelA);
      checks['a_random_dek_and_two_wrappers'] = 'PASS';
      checks['write_a_via_app_database'] = 'PASS';
      await _createAndWrite(_scopeB, _passB, recoveryB, _sentinelB);
      checks['b_random_dek_and_two_wrappers'] = 'PASS';
      checks['write_b_via_app_database'] = 'PASS';
      checks['app_database_schema_v12'] = 'PASS';
    }
    if (phase == 'verify' || phase == 'all') {
      final wrappersA = _readEnvelopeStore(_vaultA);
      final wrappersB = _readEnvelopeStore(_vaultB);
      _checkEnvelopeParams(wrappersA, _vaultA);
      _checkEnvelopeParams(wrappersB, _vaultB);
      checks['envelopes_persisted_locally_with_bounded_argon2id_params'] =
          'PASS';

      final keyA = await _unlock(
        wrappersA['password'] as Map,
        _vaultA,
        'password',
        _passA,
      );
      final keyB = await _unlock(
        wrappersB['password'] as Map,
        _vaultB,
        'password',
        _passB,
      );
      checks['passphrase_unlock_a_b'] = 'PASS';
      checks['clear_dek_not_in_wrapper_storage'] =
          _clearDekAbsent(wrappersA, keyA) && _clearDekAbsent(wrappersB, keyB)
          ? 'PASS'
          : 'FAIL';
      _expect(
        checks['clear_dek_not_in_wrapper_storage'] == 'PASS',
        'clear DEK appeared in wrapper storage',
      );

      final aFirst = await _readVault(_scopeA, keyA);
      checks['reopen_a_first'] = 'PASS';
      checks['encrypted_app_database_v11_to_v12_migration'] = 'PASS';
      checks['v11_declaration_preserved_with_pending_defaults'] = 'PASS';
      final b = await _readVault(_scopeB, keyB);
      checks['reopen_b'] = 'PASS';
      checks['no_cross_vault_declaration_leak_to_b'] = 'PASS';
      final aSecond = await _readVault(_scopeA, keyA);
      _expect(aFirst == _sentinelA, 'A restore mismatch');
      _expect(b == _sentinelB, 'B restore mismatch');
      _expect(aSecond == _sentinelA, 'A restore after B mismatch');
      _expect(
        aFirst != _sentinelB && b != _sentinelA,
        'cross-vault data exposed',
      );
      checks['lifecycle_a_b_a'] = 'PASS';
      checks['synthetic_restore'] = 'PASS';

      var wrongPassRejected = false;
      try {
        await _unlock(
          wrappersA['password'] as Map,
          _vaultA,
          'password',
          _wrongPass,
        );
      } on Object {
        wrongPassRejected = true;
      }
      _expect(
        wrongPassRejected,
        'wrong passphrase unexpectedly unwrapped the DEK',
      );
      checks['wrong_passphrase_rejected'] = 'PASS';
      var wrongRecoveryRejected = false;
      try {
        await _unlock(
          wrappersA['recovery'] as Map,
          _vaultA,
          'recovery',
          _wrongRecovery,
        );
      } on Object {
        wrongRecoveryRejected = true;
      }
      _expect(
        wrongRecoveryRejected,
        'wrong recovery code unexpectedly unwrapped the DEK',
      );
      checks['wrong_recovery_code_rejected'] = 'PASS';

      final recoveredA = await _unlock(
        wrappersA['recovery'] as Map,
        _vaultA,
        'recovery',
        recoveryA,
      );
      _expect(
        _sameKey(recoveredA, keyA),
        'recovery wrapper opened a different DEK',
      );
      checks['recovery_unwrap_matches_original_dek'] = 'PASS';

      final rotatedPasswordEnvelope = await wrapVaultKey(
        vaultId: _vaultA,
        purpose: 'password',
        secret: _newPassA,
        vaultKey: recoveredA,
      );
      wrappersA['password'] = rotatedPasswordEnvelope;
      _writeEnvelopeStore(_vaultA, wrappersA);
      final afterRotationA = _readEnvelopeStore(_vaultA);
      checks['recovery_rewrapped_to_new_passphrase'] = 'PASS';

      var oldPassRejected = false;
      try {
        await _unlock(
          afterRotationA['password'] as Map,
          _vaultA,
          'password',
          _passA,
        );
      } on Object {
        oldPassRejected = true;
      }
      _expect(
        oldPassRejected,
        'old passphrase still opened the rotated envelope',
      );
      checks['old_passphrase_rejected_after_rotation'] = 'PASS';
      final rotatedA = await _unlock(
        afterRotationA['password'] as Map,
        _vaultA,
        'password',
        _newPassA,
      );
      final recoveredAgain = await _unlock(
        afterRotationA['recovery'] as Map,
        _vaultA,
        'recovery',
        recoveryA,
      );
      _expect(
        _sameKey(rotatedA, keyA) && _sameKey(recoveredAgain, keyA),
        'rotated password or recovery changed the DEK',
      );
      _expect(
        await _readVault(_scopeA, rotatedA) == _sentinelA,
        'vault data failed after key-envelope rotation',
      );
      checks['recovery_survives_rotation_and_data_restores'] = 'PASS';

      var wrongVaultKeyRejected = false;
      try {
        await _readVault(_scopeA, keyB);
      } on Object {
        wrongVaultKeyRejected = true;
      }
      _expect(wrongVaultKeyRejected, 'B DEK unexpectedly opened A');
      checks['cross_vault_dek_rejected'] = 'PASS';
      _expect(
        await _readVault(_scopeA, rotatedA) == _sentinelA,
        'A DEK failed after B-key rejection',
      );
      checks['correct_dek_after_wrong_key'] = 'PASS';

      for (final key in [keyA, keyB, recoveredA, rotatedA, recoveredAgain]) {
        key.fillRange(0, key.length, 0);
      }
    }
    _expect(
      phase == 'seed' || phase == 'verify' || phase == 'all',
      'unknown phase',
    );
    _publish({
      'status': 'PASS',
      'phase': phase,
      'checks': checks,
      'storage_names': {'vaultA': _vaultA, 'vaultB': _vaultB},
    });
  } on Object catch (error, stack) {
    _publish({
      'status': 'FAIL',
      'checks': checks,
      'error': '$error',
      'stack': '$stack',
    });
  }
}

Future<void> _createAndWrite(
  PatientVaultScope scope,
  String passphrase,
  String recoveryCode,
  String sentinel,
) async {
  final name = scope.databaseName;
  final dek = SecretKeyData.randomWithBuffer(
    Uint8List(32),
    overwriteWhenDestroyed: true,
  );
  final keyBytes = dek.bytes.toList();
  try {
    final wrappers = <String, Object?>{
      'password': await wrapVaultKey(
        vaultId: name,
        purpose: 'password',
        secret: passphrase,
        vaultKey: keyBytes,
      ),
      'recovery': await wrapVaultKey(
        vaultId: name,
        purpose: 'recovery',
        secret: recoveryCode,
        vaultKey: keyBytes,
      ),
    };
    _writeEnvelopeStore(name, wrappers);
    await _writeVault(scope, keyBytes, sentinel);
  } finally {
    keyBytes.fillRange(0, keyBytes.length, 0);
    dek.destroy();
  }
}

Future<List<int>> _unlock(
  Map envelope,
  String vaultId,
  String purpose,
  String secret,
) => unwrapVaultKey(
  envelope: Map<String, Object?>.from(envelope),
  expectedVaultId: vaultId,
  expectedPurpose: purpose,
  secret: secret,
);

Map<String, Object?> _readEnvelopeStore(String name) {
  final raw = web.window.localStorage.getItem(_storeKey(name));
  if (raw == null)
    throw StateError('missing local key-envelope record for $name');
  return Map<String, Object?>.from(jsonDecode(raw) as Map);
}

void _writeEnvelopeStore(String name, Map<String, Object?> envelope) {
  web.window.localStorage.setItem(_storeKey(name), jsonEncode(envelope));
}

String _storeKey(String name) => '$_runId-key-wrappers-$name';

void _checkEnvelopeParams(Map<String, Object?> wrappers, String vaultId) {
  for (final purpose in ['password', 'recovery']) {
    final envelope = Map<String, Object?>.from(wrappers[purpose] as Map);
    _expect(
      envelope['kdf'] == 'Argon2id' && envelope['memoryKiB'] == 19456,
      'unexpected KDF in $purpose wrapper',
    );
    _expect(
      envelope['iterations'] == 2 && envelope['parallelism'] == 1,
      'unexpected Argon2id cost parameters in $purpose wrapper',
    );
    _expect(envelope['cipher'] == 'AES-256-GCM', 'unexpected envelope cipher');
    _expect(
      envelope['vaultId'] == vaultId && envelope['purpose'] == purpose,
      'wrapper vault or purpose mismatch',
    );
  }
}

bool _clearDekAbsent(Map<String, Object?> wrappers, List<int> key) {
  final encodedHex = key
      .map((byte) => byte.toRadixString(16).padLeft(2, '0'))
      .join();
  return !jsonEncode(wrappers).contains(encodedHex);
}

bool _sameKey(List<int> left, List<int> right) {
  if (left.length != right.length) return false;
  var diff = 0;
  for (var i = 0; i < left.length; i++) {
    diff |= left[i] ^ right[i];
  }
  return diff == 0;
}

Future<void> _writeVault(
  PatientVaultScope scope,
  List<int> key,
  String sentinel,
) async {
  final name = scope.databaseName;
  final vault = await _openVault(name, key);
  final database = AppDatabase.testPatientVault(
    vault.connection.executor,
    scope,
  );
  try {
    await database
        .into(database.logEntries)
        .insert(
          LogEntriesCompanion.insert(
            createdAt: DateTime.utc(2026, 4, 10),
            bloodSugar: 123.4,
            clientUuid: sentinel,
          ),
        );
    final rows = await database.select(database.logEntries).get();
    _expect(
      rows.length == 1 &&
          rows.single.clientUuid == sentinel &&
          rows.single.bloodSugar == 123.4,
      'AppDatabase synthetic write mismatch: $rows',
    );
    final version = await database.customSelect('PRAGMA user_version').get();
    _expect(
      version.single.read<int>('user_version') == 12,
      'AppDatabase schema version is not 12: $version',
    );
    final treatmentColumns = await database
        .customSelect('PRAGMA table_info(patient_treatment_declarations_v1)')
        .get();
    final columnNames = treatmentColumns
        .map((row) => row.read<String>('name'))
        .toSet();
    _expect(
      columnNames.containsAll({
        'sync_status',
        'base_server_updated_at',
        'local_generation',
      }),
      'D7 v12 treatment declaration columns missing: $columnNames',
    );
    if (scope.databaseName == _vaultA) {
      await _prepareV11MigrationFixture(database);
    }
  } finally {
    await database.close();
    await vault.waitForWorkerClose();
  }
}

Future<String> _readVault(PatientVaultScope scope, List<int> key) async {
  final name = scope.databaseName;
  final vault = await _openVault(name, key);
  final database = AppDatabase.testPatientVault(
    vault.connection.executor,
    scope,
  );
  try {
    final rows = await database.select(database.logEntries).get();
    _expect(
      rows.length == 1,
      'expected one AppDatabase row, found ${rows.length}',
    );
    _expect(rows.single.bloodSugar == 123.4, 'synthetic glucose value changed');
    final version = await database
        .customSelect('PRAGMA user_version')
        .getSingle();
    _expect(
      version.read<int>('user_version') == 12,
      'AppDatabase did not reach schema v12: $version',
    );
    if (scope.databaseName == _vaultA) {
      final declaration = await database.customSelect('''
        SELECT declaration_state, codes_json, provenance, sync_status,
               base_server_updated_at, local_generation
        FROM patient_treatment_declarations_v1
        WHERE user_id = ${scope.nativeDjangoUserId}
      ''').getSingle();
      _expect(
        declaration.read<String>('declaration_state') == 'declared',
        'v11 declaration state was lost',
      );
      _expect(
        declaration.read<String>('codes_json') == '["insulin"]',
        'v11 declaration payload was lost',
      );
      _expect(
        declaration.read<String>('provenance') == 'patient_declared',
        'v11 declaration provenance changed',
      );
      _expect(
        declaration.read<String>('sync_status') == 'pending',
        'v11 declaration was silently acknowledged',
      );
      _expect(
        declaration.read<String?>('base_server_updated_at') == null,
        'v11 declaration gained a server timestamp',
      );
      _expect(
        declaration.read<int>('local_generation') == 1,
        'v11 declaration generation default changed',
      );
    } else {
      final declarations = await database
          .customSelect('SELECT * FROM patient_treatment_declarations_v1')
          .get();
      _expect(declarations.isEmpty, 'A declaration leaked into vault B');
    }
    return rows.single.clientUuid;
  } finally {
    await database.close();
    await vault.waitForWorkerClose();
  }
}

Future<void> _prepareV11MigrationFixture(AppDatabase database) async {
  final ownerId = _scopeA.nativeDjangoUserId!;
  await database
      .into(database.patientProfiles)
      .insert(
        PatientProfilesCompanion.insert(
          userId: Value(ownerId),
          updatedAt: DateTime.utc(2026, 12, 24),
        ),
      );
  await database.customStatement(
    'DROP TABLE patient_treatment_declarations_v1',
  );
  await database.customStatement('''
    CREATE TABLE patient_treatment_declarations_v1 (
      user_id INTEGER NOT NULL PRIMARY KEY,
      declaration_state TEXT NOT NULL CHECK (declaration_state IN
        ('not_answered', 'unsure', 'declared', 'none_declared')),
      codes_json TEXT NOT NULL,
      declaration_version INTEGER NOT NULL DEFAULT 1 CHECK (declaration_version = 1),
      provenance TEXT NOT NULL CHECK (provenance = 'patient_declared'),
      updated_at_utc TEXT NOT NULL,
      FOREIGN KEY (user_id) REFERENCES patient_profiles(user_id) ON DELETE CASCADE
    )
  ''');
  await database.customStatement('''
    INSERT INTO patient_treatment_declarations_v1
      (user_id, declaration_state, codes_json, declaration_version,
       provenance, updated_at_utc)
    VALUES ($ownerId, 'declared', '["insulin"]', 1,
            'patient_declared', '2026-12-24T10:00:00Z')
  ''');
  await database.customStatement('PRAGMA user_version = 11');
  final version = await database
      .customSelect('PRAGMA user_version')
      .getSingle();
  _expect(
    version.read<int>('user_version') == 11,
    'could not prepare synthetic v11 migration fixture: $version',
  );
}

Future<_VaultConnection> _openVault(String name, List<int> keyBytes) async {
  final key = keyBytes
      .map((byte) => byte.toRadixString(16).padLeft(2, '0'))
      .join();
  _probeVaultDeks.setProperty(name.toJS, key.toJS);
  final worker = web.Worker(
    Uri.base.resolve('d1_encrypted_vault_worker.dart.js').toString().toJS,
  );
  final driftChannel = web.MessageChannel();
  final controlChannel = web.MessageChannel();
  final done = Completer<void>();
  final workerError = Completer<Object>();
  controlChannel.port1.start();
  web.EventStreamProviders.messageEvent.forTarget(controlChannel.port1).listen((
    event,
  ) {
    final message = jsonDecode((event.data as JSString).toDart) as Map;
    if (message['state'] == 'closed' && !done.isCompleted) done.complete();
    if (message['state'] == 'error' && !workerError.isCompleted) {
      workerError.complete(StateError(message['error'] as String));
    }
  });
  driftChannel.port1.start();
  worker.postMessage(
    <String, Object?>{'databaseName': name, 'key': key}.jsify(),
    [driftChannel.port2, controlChannel.port2].toJS,
  );
  try {
    final remoteFuture = connectToRemoteAndInitialize(
      driftChannel.port1.asDriftChannel(),
      serialize: true,
    );
    final connection = await Future.any<DatabaseConnection>([
      remoteFuture,
      workerError.future.then<DatabaseConnection>((error) => throw error),
    ]).timeout(const Duration(seconds: 30));
    return _VaultConnection(worker, controlChannel.port1, done, connection);
  } on Object {
    worker.terminate();
    rethrow;
  }
}

Future<List<String>> _runAuthLifecycle(Map<String, Object?> checks) async {
  final wrappersA = _readEnvelopeStore(_vaultA);
  final wrappersB = _readEnvelopeStore(_vaultB);
  final keyA = await _unlock(
    wrappersA['password'] as Map,
    _vaultA,
    'password',
    _newPassA,
  );
  final keyB = await _unlock(
    wrappersB['password'] as Map,
    _vaultB,
    'password',
    _passB,
  );
  final secureValues = <String, String>{};
  FlutterSecureStoragePlatform.instance = TestFlutterSecureStoragePlatform(
    secureValues,
  );
  final apiRequests = <String>[];
  final api = MockClient((request) async {
    final uri = request.url;
    apiRequests.add('${request.method} ${uri.path}');
    if (request.method == 'POST' && uri.path == '/api/v1/auth/login') {
      final body = jsonDecode(request.body) as Map<String, dynamic>;
      final email = body['email'];
      if (email == 'a@synthetic.invalid') {
        return http.Response(
          jsonEncode({
            'access_token': 'iamina.synthetic:734:tokenA',
            'user': {'id': 734},
          }),
          200,
        );
      }
      if (email == 'b@synthetic.invalid') {
        return http.Response(
          jsonEncode({
            'access_token': 'iamina.synthetic:812:tokenB',
            'user': {'id': 812},
          }),
          200,
        );
      }
      return http.Response('unknown synthetic identity', 401);
    }
    if (request.method == 'POST' && uri.path == '/api/v1/auth/logout') {
      return http.Response('', 204);
    }
    throw StateError('Unexpected HTTP request: ${request.method} ${uri.path}');
  });
  final auth = AuthService(
    storage: const FlutterSecureStorage(),
    httpClient: api,
  );
  await auth.initialize();
  final opened = <_VaultConnection>[];
  final controller = PatientVaultSessionController(
    authChanges: auth,
    resolveScope: auth.resolvePatientVaultScope,
    openDatabase: (scope) {
      final ownerId = scope.nativeDjangoUserId;
      final key = switch (ownerId) {
        734 => keyA,
        812 => keyB,
        _ => throw StateError('Unexpected synthetic owner id: $ownerId'),
      };
      final vault = _openVaultSync(scope.databaseName, key);
      opened.add(vault);
      return AppDatabase.testPatientVault(vault.connection.executor, scope);
    },
  );

  try {
    await _waitForSession(controller, null);
    _expect(
      !controller.hasVault && opened.isEmpty,
      'unowned session opened an encrypted vault',
    );
    checks['no_active_vault_without_authenticated_owner'] = 'PASS';

    await auth.signInWithEmail('a@synthetic.invalid', 'synthetic-password-A');
    await _waitForSession(controller, _scopeA);
    _expect(
      auth.isRemoteCredentialVerified,
      'synthetic A admission was not verified',
    );
    _expect(
      controller.activeScope?.nativeDjangoUserId == 734,
      'A identity did not resolve to owner 734',
    );
    _expect(
      await _activeSentinel(controller) == _sentinelA,
      'A vault data was not recovered through the session controller',
    );
    checks['authenticated_a_opens_only_a_vault'] = 'PASS';

    final logoutA = auth.signOut();
    final aRetiredImmediately =
        controller.activeDatabase == null && controller.activeScope == null;
    _expect(
      aRetiredImmediately,
      'A vault remained published after logout began',
    );
    await logoutA;
    await _waitForSession(controller, null);
    await _waitForClosed(opened, 1);
    checks['logout_a_retires_vault_before_async_completion'] = 'PASS';

    await auth.signInWithEmail('b@synthetic.invalid', 'synthetic-password-B');
    await _waitForSession(controller, _scopeB);
    _expect(
      controller.activeScope?.nativeDjangoUserId == 812,
      'B identity did not resolve to owner 812',
    );
    _expect(
      await _activeSentinel(controller) == _sentinelB,
      'B vault did not restore its own synthetic row',
    );
    final bRows = await _activeRows(controller);
    _expect(!bRows.contains(_sentinelA), 'A row leaked into B session');
    checks['identity_change_a_to_b_isolates_writes_and_reads'] = 'PASS';

    final logoutB = auth.signOut();
    _expect(
      controller.activeDatabase == null && controller.activeScope == null,
      'B vault remained published after logout began',
    );
    await logoutB;
    await _waitForSession(controller, null);
    await _waitForClosed(opened, 2);

    await auth.signInWithEmail('a@synthetic.invalid', 'synthetic-password-A');
    await _waitForSession(controller, _scopeA);
    _expect(
      await _activeSentinel(controller) == _sentinelA,
      'A row failed to restore after B logout and return',
    );
    final restoredARows = await _activeRows(controller);
    _expect(
      !restoredARows.contains(_sentinelB),
      'B row leaked into restored A session',
    );
    checks['b_logout_then_a_restore_preserves_owner_data'] = 'PASS';

    final logoutAAgain = auth.signOut();
    _expect(
      controller.activeDatabase == null && controller.activeScope == null,
      'restored A vault remained published after logout began',
    );
    await logoutAAgain;
    await _waitForSession(controller, null);
    await _waitForClosed(opened, 3);
    _expect(
      apiRequests.join('|') ==
          'POST /api/v1/auth/login|POST /api/v1/auth/logout|'
              'POST /api/v1/auth/login|POST /api/v1/auth/logout|'
              'POST /api/v1/auth/login|POST /api/v1/auth/logout',
      'unexpected synthetic API request trace: $apiRequests',
    );
    checks['all_identity_api_calls_fully_mocked_and_expected'] = 'PASS';
    checks['all_worker_connections_closed_at_logout'] = 'PASS';
    return List<String>.unmodifiable(apiRequests);
  } finally {
    controller.dispose();
    auth.dispose();
    keyA.fillRange(0, keyA.length, 0);
    keyB.fillRange(0, keyB.length, 0);
    for (final vault in opened) {
      if (!vault.done.isCompleted) {
        try {
          await vault.connection.executor.close();
        } catch (_) {}
      }
      await vault.waitForWorkerClose();
    }
  }
}

Future<void> _waitForSession(
  PatientVaultSessionController controller,
  PatientVaultScope? expected,
) async {
  final deadline = DateTime.now().add(const Duration(seconds: 15));
  while (DateTime.now().isBefore(deadline)) {
    final scope = controller.activeScope;
    if (!controller.isResolving &&
        (expected == null
            ? scope == null
            : scope?.databaseName == expected.databaseName)) {
      return;
    }
    await Future<void>.delayed(const Duration(milliseconds: 10));
  }
  throw StateError(
    'session did not settle: expected ${expected?.databaseName}, '
    'actual ${controller.activeScope?.databaseName}, '
    'resolving=${controller.isResolving}',
  );
}

Future<List<String>> _activeRows(
  PatientVaultSessionController controller,
) async {
  final database = controller.activeDatabase;
  if (database == null) throw StateError('no active database');
  final rows = await database.select(database.logEntries).get();
  return rows.map((row) => row.clientUuid).toList();
}

Future<String> _activeSentinel(PatientVaultSessionController controller) async {
  final rows = await _activeRows(controller);
  _expect(rows.length == 1, 'expected one synthetic row, found $rows');
  return rows.single;
}

Future<void> _waitForClosed(List<_VaultConnection> opened, int count) async {
  for (final vault in opened.take(count)) {
    await vault.waitForWorkerClose();
  }
}

_VaultConnection _openVaultSync(String name, List<int> keyBytes) {
  final key = keyBytes
      .map((byte) => byte.toRadixString(16).padLeft(2, '0'))
      .join();
  _probeVaultDeks.setProperty(name.toJS, key.toJS);
  final worker = web.Worker(
    Uri.base.resolve('d1_encrypted_vault_worker.dart.js').toString().toJS,
  );
  final driftChannel = web.MessageChannel();
  final controlChannel = web.MessageChannel();
  final done = Completer<void>();
  controlChannel.port1.start();
  web.EventStreamProviders.messageEvent.forTarget(controlChannel.port1).listen((
    event,
  ) {
    final message = jsonDecode((event.data as JSString).toDart) as Map;
    if ((message['state'] == 'closed' || message['state'] == 'error') &&
        !done.isCompleted) {
      done.complete();
    }
  });
  driftChannel.port1.start();
  worker.postMessage(
    <String, Object?>{'databaseName': name, 'key': key}.jsify(),
    [driftChannel.port2, controlChannel.port2].toJS,
  );
  // The app's scoped factory is synchronous. Match Drift's recommended
  // DatabaseConnection.delayed pattern so the first controller query awaits
  // the actual worker handshake and its SQLite dialect metadata.
  final remoteConnection = connectToRemoteAndInitialize(
    driftChannel.port1.asDriftChannel(),
    serialize: true,
  );
  final connection = DatabaseConnection.delayed(remoteConnection);
  return _VaultConnection(worker, controlChannel.port1, done, connection);
}

void _expect(bool condition, String message) {
  if (!condition) throw StateError(message);
}

void _publish(Map<String, Object?> result) {
  web.document.body?.textContent = jsonEncode(result);
}

class _VaultConnection {
  final web.Worker worker;
  final web.MessagePort controlPort;
  final Completer<void> done;
  final DatabaseConnection connection;
  bool _released = false;

  _VaultConnection(this.worker, this.controlPort, this.done, this.connection);

  Future<void> close() async {
    await connection.executor.close();
    await waitForWorkerClose();
  }

  Future<void> waitForWorkerClose() async {
    if (_released) return;
    await done.future.timeout(const Duration(seconds: 10));
    controlPort.close();
    worker.terminate();
    _released = true;
  }
}
