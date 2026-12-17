import 'dart:async';
import 'package:amina/data/drift/database.dart';
import 'package:amina/services/sync_service.dart';
import 'package:mocktail/mocktail.dart';
import '../mocks.dart';
import 'package:amina/data/drift/local_backup.dart';
import 'package:amina/data/drift/dashboard_trend_queries.dart';
import 'package:amina/features/journal/journal_queries.dart';
import 'package:amina/data/drift/document_undo_reconciler.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/services/sync_api_contract.dart';
import 'package:drift/drift.dart' as drift;
import 'package:drift/native.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  const a = '00000000-0000-4000-8000-000000000001';
  const b = '00000000-0000-4000-8000-000000000002';
  const c = '00000000-0000-4000-8000-000000000003';
  const d = '00000000-0000-4000-8000-000000000004';
  late AppDatabase db;
  late bool active;
  setUp(() {
    db = AppDatabase.testPatientVault(
      NativeDatabase.memory(), PatientVaultScope.nativeDjango(42),
    );
    active = true;
  });
  tearDown(() => db.close());
  Future<int> insert(String uuid, {String status = 'pending', String source = 'manual'}) {
    return db.into(db.logEntries).insert(LogEntriesCompanion.insert(
      clientUuid: uuid, createdAt: DateTime.utc(2026, 8, 20), bloodSugar: 126,
      source: drift.Value(source), syncStatus: drift.Value(status),
    ));
  }
  DocumentUndoStatus receipt(int patient, List<String> ids, List<String> undone) {
    return parseDocumentUndoStatus(<String, Object>{
      'patient_id': patient, 'checked_ids': ids, 'undone_ids': undone,
    }, expectedPatientId: patient, requestedIds: ids);
  }
  DocumentUndoReconciler reconciler(DocumentUndoLookup lookup, {int patient = 42}) {
    return DocumentUndoReconciler(db: db, patientId: patient,
      isSessionActive: () => active, lookup: lookup);
  }

  test('real Drift retains values, blocks pending and synced exact UUIDs', () async {
    final first = await insert(a);
    final second = await insert(b, status: 'synced', source: 'import');
    final untouched = await insert(c);
    final versioned = await insert(d, status: 'd5_candidate_local');
    final original = (await db.getLogById(first))!;
    final result = await reconciler((patient, ids) async {
      expect(patient, 42);
      expect(ids, [a, b, c]);
      return receipt(patient, ids, [a, b]);
    }).reconcilePage();
    expect(result.checked, 3);
    expect(result.quarantined, 2);
    expect(await db.getLogById(first), original.copyWith(
      syncStatus: documentUndoConflictStatus, errorSync: true));
    expect((await db.getLogById(second))!.syncStatus, documentUndoConflictStatus);
    expect((await db.getLogById(untouched))!.syncStatus, 'pending');
    expect((await db.getLogById(versioned))!.syncStatus, 'd5_candidate_local');
    expect((await db.getPendingLogs()).map((row) => row.clientUuid), [c]);
  });
  test('retired session after network never mutates local rows', () async {
    final id = await insert(a);
    final before = await db.getLogById(id);
    final response = Completer<DocumentUndoStatus>();
    final dispatched = Completer<void>();
    final running = reconciler((patient, ids) {
      dispatched.complete();
      return response.future;
    }).reconcilePage();
    final assertion = expectLater(running, throwsStateError);
    await dispatched.future;
    active = false;
    response.complete(receipt(42, [a], [a]));
    await assertion;
    expect(await db.getLogById(id), before);
  });
  test('wrong owner refused before network', () async {
    await insert(a);
    var called = false;
    await expectLater(reconciler((patient, ids) async {
      called = true;
      return receipt(patient, ids, []);
    }, patient: 43).reconcilePage(), throwsStateError);
    expect(called, isFalse);
  });
  test('changed snapshot rolls back whole page and retains independent edit', () async {
    final first = await insert(a);
    final second = await insert(b);
    final before = await db.getLogById(first);
    await expectLater(reconciler((patient, ids) async {
      await db.updateLog(second, const LogEntriesCompanion(
        bloodSugar: drift.Value(140)));
      return receipt(patient, ids, [a, b]);
    }).reconcilePage(), throwsStateError);
    expect(await db.getLogById(first), before);
    expect((await db.getLogById(second))!.bloodSugar, 140);
    expect((await db.getLogById(second))!.syncStatus, 'pending');
  });
  test('foreign and partial receipts never mutate', () async {
    final id = await insert(a);
    final before = await db.getLogById(id);
    await expectLater(reconciler((patient, ids) async {
      return receipt(43, ids, [a]);
    }).reconcilePage(), throwsStateError);
    await expectLater(reconciler((patient, ids) async {
      return receipt(patient, [b], [b]);
    }).reconcilePage(), throwsStateError);
    expect(await db.getLogById(id), before);
  });
  test('repeat keeps quarantine without requeue', () async {
    final id = await insert(a);
    final run = reconciler((patient, ids) async => receipt(patient, ids, [a]));
    expect((await run.reconcilePage()).quarantined, 1);
    final after = await db.getLogById(id);
    expect((await run.reconcilePage()).checked, 0);
    expect(await db.getLogById(id), after);
    expect(await db.getPendingLogs(), isEmpty);
  });

  test('conflict is excluded from clinical reads and stale ACK cannot promote it', () async {
    final id = await insert(a, status: 'synced');
    await insert(b);
    await reconciler((patient, ids) async => receipt(patient, ids, [a]))
        .reconcilePage();
    final conflicted = await db.getLogById(id);
    await db.markLogAsSynced(id);
    await db.reportSyncFailure(id, 1);
    expect(await db.getLogById(id), conflicted);
    await expectLater(db.updateLog(id, const LogEntriesCompanion(
      bloodSugar: drift.Value(140))), throwsStateError);
    await expectLater(db.deleteLog(id), throwsStateError);
    expect((await db.getDocumentUndoConflicts()).single.clientUuid, a);
    expect(await db.getClinicalLogById(id), isNull);
    expect(await db.countClinicalLogs(), 1);
    expect(await db.countLogs(), 2);
    final start = DateTime.utc(2026, 8, 19);
    final end = DateTime.utc(2026, 8, 21);
    expect((await db.getRecentLogs()).map((r) => r.clientUuid), [b]);
    expect((await db.watchRecentLogs().first).map((r) => r.clientUuid), [b]);
    expect((await db.watchLogsInRange(start, end).first)
        .any((r) => r.clientUuid == a), isFalse);
    expect((await db.watchAllJournalLogs().first).map((r) => r.clientUuid), [b]);
    expect((await db.watchJournalLogsInRange(start, end).first)
        .map((r) => r.clientUuid), [b]);
    expect((await db.watchDashboardTrendLogs(start, end).first)
        .map((r) => r.clientUuid), [b]);
  });

  test('same-vault stale backup cannot erase conflict or independent values', () async {
    await db.into(db.patientProfiles).insert(PatientProfilesCompanion.insert(
      userId: const drift.Value(42), updatedAt: DateTime.utc(2026, 8, 20),
    ));
    final id = await insert(a);
    final oldBackup = await LocalBackup.exportVaultJson(db);
    await db.updateLog(id, const LogEntriesCompanion(
      bloodSugar: drift.Value(140),
    ));
    await reconciler((patient, ids) async => receipt(patient, ids, [a]))
        .reconcilePage();
    final before = await db.getLogById(id);
    await expectLater(LocalBackup.restoreVaultJson(db, oldBackup), throwsStateError);
    expect(await db.getLogById(id), before);
    final current = await LocalBackup.exportVaultJson(db);
    await LocalBackup.restoreVaultJson(db, current);
    expect(await db.getLogById(id), before);
    expect(await db.getPendingLogs(), isEmpty);
  });

  test('new native vault requires online verification and preserves undone backup values', () async {
    await db.into(db.patientProfiles).insert(PatientProfilesCompanion.insert(
      userId: const drift.Value(42), updatedAt: DateTime.utc(2026, 8, 20),
    ));
    await insert(a);
    await insert(b, status: 'synced');
    final raw = await LocalBackup.exportVaultJson(db);
    final target = AppDatabase.testPatientVault(
      NativeDatabase.memory(), PatientVaultScope.nativeDjango(42),
    );
    addTearDown(target.close);
    await expectLater(LocalBackup.restoreVaultJson(target, raw), throwsStateError);
    expect(await target.countLogs(), 0);
    await expectLater(LocalBackup.restoreVaultJson(target, raw,
      lookupUndoStatus: (patient, ids) async => receipt(43, ids, [a]),
      isSessionActive: () => true,
    ), throwsStateError);
    expect(await target.countLogs(), 0);
    await LocalBackup.restoreVaultJson(target, raw,
      lookupUndoStatus: (patient, ids) async => receipt(patient, ids, [a]),
      isSessionActive: () => true,
    );
    expect((await target.getDocumentUndoConflicts()).single.clientUuid, a);
    expect((await target.getDocumentUndoConflicts()).single.bloodSugar, 126);
    expect((await target.getRecentLogs()).single.clientUuid, b);
    expect(await target.getPendingLogs(), isEmpty);
  });

  test('native restore refuses a response after session retirement', () async {
    await db.into(db.patientProfiles).insert(PatientProfilesCompanion.insert(
      userId: const drift.Value(42), updatedAt: DateTime.utc(2026, 8, 20),
    ));
    await insert(a);
    final raw = await LocalBackup.exportVaultJson(db);
    final target = AppDatabase.testPatientVault(
      NativeDatabase.memory(), PatientVaultScope.nativeDjango(42),
    );
    addTearDown(target.close);
    await expectLater(LocalBackup.restoreVaultJson(target, raw,
      lookupUndoStatus: (patient, ids) async {
        active = false;
        return receipt(patient, ids, []);
      },
      isSessionActive: () => active,
    ), throwsStateError);
    expect(await target.countLogs(), 0);
  });

  test('native sync checks all rows before upload and never sends tombstones', () async {
    await insert(a);
    await insert(b);
    await insert(c, status: 'synced');
    final api = MockApiClient();
    when(() => api.canSyncClinicalData).thenReturn(true);
    when(() => api.batchSyncLogs(any())).thenAnswer((_) async => [b]);
    final sender = SyncService(db, api,
      documentUndoLookup: (patient, ids) async {
        expect(ids, [a,b,c]);
        return receipt(patient, ids, [a,c]);
      },
    );
    addTearDown(sender.dispose);
    await sender.syncPendingLogs();
    final payload = verify(() => api.batchSyncLogs(captureAny())).captured.single
        as List<Map<String,dynamic>>;
    expect(payload.map((r) => r['client_uuid']), [b]);
    expect(payload.single['logged_at'], '2026-08-20T00:00:00.000Z');
    expect((await db.getPendingLogs()), isEmpty);
    expect((await db.getDocumentUndoConflicts()).map((r) => r.clientUuid).toSet(), {a,c});
    expect(sender.state.value, SyncUiState.error);
  });

  test('native sync serializes persisted explicit measurement instant as UTC', () async {
    final id = await insert(b);
    final instant = DateTime.utc(2026, 8, 20, 8, 15);
    await db.updateLog(id, LogEntriesCompanion(loggedAt: drift.Value(instant.toLocal())));
    final api = MockApiClient();
    when(() => api.canSyncClinicalData).thenReturn(true);
    when(() => api.batchSyncLogs(any())).thenAnswer((_) async => [b]);
    final sender = SyncService(db, api,
      documentUndoLookup: (patient, ids) async => receipt(patient, ids, []),
    );
    addTearDown(sender.dispose);
    await sender.syncPendingLogs();
    final payload = verify(() => api.batchSyncLogs(captureAny())).captured.single
        as List<Map<String,dynamic>>;
    expect(payload.single['logged_at'], '2026-08-20T08:15:00.000Z');
    expect((await db.getLogById(id))!.syncStatus, 'synced');
  });

  test('native sync refuses upload when verification is unavailable', () async {
    final id = await insert(a);
    final api = MockApiClient();
    when(() => api.canSyncClinicalData).thenReturn(true);
    final sender = SyncService(db, api,
      failureLogger: (_, _, _) {},
      documentUndoLookup: (_, _) async => throw StateError('synthetic outage'),
    );
    addTearDown(sender.dispose);
    await sender.syncPendingLogs();
    verifyNever(() => api.batchSyncLogs(any()));
    expect((await db.getLogById(id))!.syncAttempts, 0);
    expect(sender.state.value, SyncUiState.error);
  });

}
