// D5-08: fixture-only integration. No application entrypoint or transport.
import 'dart:convert';
import 'dart:io';

import 'package:amina/core/domain/glucose_display_projection.dart';
import 'package:amina/core/domain/glucose_quantity_evidence.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/glucose_quantity_candidate_store.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/features/dashboard/widgets/add_log_sheet.dart'
    show classifyGlucoseEntrySafety;
import 'package:drift/drift.dart' show Value, Variable;
import 'package:drift/native.dart';
import 'package:flutter_test/flutter_test.dart';

const id = '12345678-1234-4234-9234-123456789abc';
const legacyId = '12345678-1234-4234-9234-123456789abd';
final at = DateTime.utc(2026, 11, 26, 12);
GlucoseQuantityEvidence quantity(double raw, [GlucoseSourceUnit unit = GlucoseSourceUnit.mmolL]) =>
    GlucoseQuantityEvidence.userEntry(originalValue: raw, declaredUnit: unit);
LogEntriesCompanion draft(GlucoseQuantityEvidence q,
    {String uuid = id, String note = 'synthetic'}) =>
    LogEntriesCompanion.insert(
      clientUuid: uuid, createdAt: at, loggedAt: Value(at),
      bloodSugar: q.canonicalMgDl!, mealDescription: Value(note),
    );

void main() {
  late AppDatabase db;
  late GlucoseQuantityCandidateStore store;
  setUp(() async {
    db = AppDatabase.testPatientVault(
      NativeDatabase.memory(), PatientVaultScope.nativeDjango(900001));
    store = await GlucoseQuantityCandidateStore.openSynthetic(db, initialize: true);
  });
  tearDown(() async => db.close());

  test('concurrent D4 replay binds one immutable quantity and stays out of sync', () async {
    final q = quantity(7.83);
    final d = draft(q);
    await Future.wait([
      store.saveManualOnceSynthetic(d, q),
      store.saveManualOnceSynthetic(d, q),
    ]);
    await store.saveManualOnceSynthetic(d, q); // lost acknowledgement replay
    final rows = await db.select(db.logEntries).get();
    expect(rows, hasLength(1));
    expect(rows.single.syncStatus, 'd5_candidate_local');
    expect(rows.single.bloodSugar, q.canonicalMgDl);
    expect(await db.getPendingLogs(), isEmpty);
    final other = quantity(q.canonicalMgDl!, GlucoseSourceUnit.mgDl);
    await expectLater(store.saveManualOnceSynthetic(draft(other), other), throwsStateError);
    await expectLater(store.saveManualOnceSynthetic(draft(q, note: 'changed'), q), throwsStateError);
    expect(await db.select(db.logEntries).get(), rows);
  });

  test('legacy UUID is never adopted, rewritten or deleted by candidate replay', () async {
    final q = quantity(103.25, GlucoseSourceUnit.mgDl);
    final d = draft(q, uuid: legacyId);
    await db.saveManualLogOnce(d);
    final before = (await db.select(db.logEntries).get()).single;
    await expectLater(store.saveManualOnceSynthetic(d, q), throwsStateError);
    expect((await store.read(legacyId))!.hasExplicitSourceUnit, isFalse);
    expect((await db.select(db.logEntries).get()).single, before);
    expect((await db.getPendingLogs()).single.clientUuid, legacyId);
  });

  test('metadata failure rolls back D4 row and quarantine update', () async {
    await db.customStatement("""
      CREATE TRIGGER d5_fail_metadata BEFORE INSERT ON d5_glucose_evidence_candidate_v1
      BEGIN SELECT RAISE(ABORT, 'fixture rollback'); END
    """);
    final q = quantity(7.83);
    await expectLater(store.saveManualOnceSynthetic(draft(q), q), throwsA(isA<Exception>()));
    expect(await db.countLogs(), 0);
    expect(await store.read(id), isNull);
    expect(await db.getPendingLogs(), isEmpty);
  });

  test('deleted identity cannot be replayed; missing evidence is not repaired', () async {
    final q = quantity(7.83);
    await store.saveManualOnceSynthetic(draft(q), q);
    await store.delete(id);
    await expectLater(store.saveManualOnceSynthetic(draft(q), q), throwsStateError);
    final d = draft(q, uuid: legacyId);
    await store.saveManualOnceSynthetic(d, q);
    await db.customStatement('DELETE FROM d5_glucose_evidence_candidate_v1 WHERE client_uuid = ?', [legacyId]);
    await expectLater(store.saveManualOnceSynthetic(d, q), throwsStateError);
    expect(await db.countLogs(), 1);
    expect(await db.getPendingLogs(), isEmpty);
  });

  test('emit actual Drift readback envelopes for independent backend consumer', () async {
    final cases = [
      quantity(7.83),
      quantity(90.98, GlucoseSourceUnit.mgDl),
      for (final raw in [29.99, 30.0, 53.99, 54.0, 69.99, 70.0, 600.0, 600.01])
        quantity(raw, GlucoseSourceUnit.mgDl),
      for (final raw in [2.997, 2.998, 3.885, 3.886]) quantity(raw),
    ];
    final output = <Map<String, Object?>>[];
    for (var i = 0; i < cases.length; i++) {
      final q = cases[i];
      final uuid = '12345678-1234-4234-9234-${(i+1).toString().padLeft(12, '0')}';
      await store.saveManualOnceSynthetic(draft(q, uuid: uuid), q);
      final restored = (await store.read(uuid))!;
      final row = (await (db.select(db.logEntries)..where((r) => r.clientUuid.equals(uuid))).get()).single;
      final metadata = await db.customSelect(
        'SELECT envelope_json FROM d5_glucose_evidence_candidate_v1 WHERE client_uuid = ?',
        variables: [Variable<String>(uuid)],
      ).getSingle();
      output.add({
        'uuid': uuid, 'envelope': jsonDecode(metadata.read<String>('envelope_json')),
        'canonical': row.bloodSugar, 'status': row.syncStatus,
        'mgDisplay': GlucoseDisplayProjection.fromEvidence(restored, GlucoseSourceUnit.mgDl)?.numericText,
        'mmolDisplay': GlucoseDisplayProjection.fromEvidence(restored, GlucoseSourceUnit.mmolL)?.numericText,
        'entrySafety': classifyGlucoseEntrySafety(row.bloodSugar).name,
      });
    }
    expect(await db.countLogs(), cases.length);
    expect(await db.getPendingLogs(), isEmpty);
    final target = Platform.environment['D5_08_WIRE_PATH'];
    if (target != null) File(target).writeAsStringSync(jsonEncode(output));
    print('D5_08_DRIFT_WIRE_CASES=${output.length}');
  });
}
