import 'dart:convert';

import 'package:drift/drift.dart';
import 'package:flutter/foundation.dart' show kDebugMode;

import '../../core/domain/d10_capture_candidate.dart';
import 'database.dart';
import 'patient_vault_scope.dart';

/// Candidate ONLY: synthetic fixture, never constructed by app/runtime.
/// Keep AppDatabase at v12 until D1/D3, migration and privacy review.
final class D10SyntheticV13 extends AppDatabase {
  D10SyntheticV13(QueryExecutor e, PatientVaultScope scope)
      : super.testPatientVault(e, scope) {
    if (!kDebugMode || !{900001, 900002}.contains(scope.nativeDjangoUserId)) {
      throw StateError('Synthetic D10 owner required');
    }
  }

  int get owner => patientVaultScope!.nativeDjangoUserId!;

  @override
  int get schemaVersion => 13;

  Future<void> _install() async {
    // A migration is explicit, not a repair of a partially installed schema.
    await customStatement('''
      CREATE TABLE d10_capture_state_v1 (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        owner INTEGER NOT NULL CHECK (owner IN (900001,900002)),
        revision INTEGER NOT NULL CHECK (revision >= 0),
        generation INTEGER NOT NULL CHECK (generation >= 0)
      )
    ''');
    await customStatement('INSERT INTO d10_capture_state_v1 VALUES (1, ?, 0, 0)', [owner]);
    await customStatement('''
      CREATE TABLE d10_capture_rows_v1 (
        record_id TEXT PRIMARY KEY NOT NULL,
        revision INTEGER NOT NULL CHECK (revision >= 1),
        retired INTEGER NOT NULL CHECK (retired IN (0,1))
      )
    ''');
    await customStatement('''
      CREATE TABLE d10_capture_anchors_v1 (
        record_id TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('measurement','meal','sleepDeclaration')),
        event_id TEXT NOT NULL,
        civil_stamp TEXT NOT NULL,
        instant_utc TEXT NOT NULL,
        sleep_quality TEXT CHECK (sleep_quality IN ('good','bad')),
        CHECK ((kind = 'sleepDeclaration') = (sleep_quality IS NOT NULL)),
        PRIMARY KEY (record_id,kind),
        UNIQUE (kind,event_id)
      )
    ''');
    await customStatement('''
      CREATE TABLE d10_capture_operations_v1 (
        operation_id TEXT PRIMARY KEY NOT NULL,
        record_id TEXT NOT NULL,
        revision INTEGER NOT NULL
      )
    ''');
    await customStatement('''
      CREATE TABLE d10_suppression_v1 (
        motif TEXT PRIMARY KEY NOT NULL,
        generation INTEGER NOT NULL
      )
    ''');
    // Legacy edit invalidates all attestations; delete retires identity.
    // SQL triggers participate in the same transaction as the primary write.
    await customStatement('''
      CREATE TRIGGER d10_capture_edit_v1 AFTER UPDATE ON log_entries
      WHEN EXISTS (SELECT 1 FROM d10_capture_rows_v1 WHERE record_id = OLD.client_uuid)
      BEGIN
        DELETE FROM d10_capture_anchors_v1 WHERE record_id = OLD.client_uuid;
        UPDATE d10_capture_rows_v1 SET revision = revision + 1
          WHERE record_id = OLD.client_uuid;
        UPDATE d10_capture_state_v1 SET revision = revision + 1;
      END
    ''');
    await customStatement('''
      CREATE TRIGGER d10_capture_delete_v1 AFTER DELETE ON log_entries
      WHEN EXISTS (SELECT 1 FROM d10_capture_rows_v1 WHERE record_id = OLD.client_uuid)
      BEGIN
        DELETE FROM d10_capture_anchors_v1 WHERE record_id = OLD.client_uuid;
        UPDATE d10_capture_rows_v1 SET revision = revision + 1, retired = 1
          WHERE record_id = OLD.client_uuid;
        UPDATE d10_capture_state_v1 SET revision = revision + 1;
      END
    ''');
    await customStatement('''
      CREATE TRIGGER d10_capture_no_reuse_v1 BEFORE INSERT ON log_entries
      WHEN EXISTS (SELECT 1 FROM d10_capture_rows_v1
        WHERE record_id = NEW.client_uuid AND retired = 1)
      BEGIN SELECT RAISE(ABORT, 'retired capture identity'); END
    ''');
    await customStatement('''
      CREATE TRIGGER d10_capture_no_rekey_v1 BEFORE UPDATE OF client_uuid ON log_entries
      WHEN NEW.client_uuid != OLD.client_uuid AND EXISTS
        (SELECT 1 FROM d10_capture_rows_v1 WHERE record_id = OLD.client_uuid)
      BEGIN SELECT RAISE(ABORT, 'captured identity immutable'); END
    ''');
  }

  @override
  MigrationStrategy get migration => MigrationStrategy(
    onCreate: (m) async {
      await transaction(() async {
        await super.migration.onCreate(m);
        await _install();
      });
    },
    onUpgrade: (m, from, to) async {
      if (from != 12 || to != 13) throw StateError('Only synthetic v12 to v13');
      await transaction(() async {
        // Existing rows stay unclassified; no backfill or adoption.
        await _install();
      });
    },
    beforeOpen: (_) async {
      final identity = await customSelect(
        'SELECT owner FROM d10_capture_state_v1 WHERE singleton=1',
      ).getSingle();
      if (identity.read<int>('owner') != owner) {
        throw StateError('Synthetic capture owner mismatch');
      }
    },
  );
}

/// Synthetic transactional rehearsal, not an admission or consent API.
final class D10CaptureStore {
  D10CaptureStore(this.db);
  final D10SyntheticV13 db;

  Future<QueryRow> _state() async {
    final row = await db.customSelect('SELECT * FROM d10_capture_state_v1').getSingle();
    if (row.read<int>('owner') != db.owner) throw StateError('Owner mismatch');
    return row;
  }
  Future<int> revision() async => (await _state()).read<int>('revision');
  Future<int> generation() async => (await _state()).read<int>('generation');
  Future<QueryRow?> _row(String id) => db.customSelect(
    'SELECT * FROM d10_capture_rows_v1 WHERE record_id=?',
    variables: [Variable<String>(id)],
  ).getSingleOrNull();
  Future<LogEntryData?> _log(String id) => (db.select(db.logEntries)
    ..where((r) => r.clientUuid.equals(id))).getSingleOrNull();

  Future<List<Map<String, Object?>>> anchors(String id) => db.transaction(() async {
    await _state();
    final row = await _row(id);
    final log = await _log(id);
    final rows = await db.customSelect(
      'SELECT kind,event_id,civil_stamp,instant_utc,sleep_quality '
      'FROM d10_capture_anchors_v1 WHERE record_id=? ORDER BY kind',
      variables: [Variable<String>(id)],
    ).get();
    if (rows.isNotEmpty && (row == null || row.read<int>('retired') != 0 ||
        log == null || log.syncStatus != 'd10_candidate_local' || log.source != 'manual')) {
      throw StateError('Orphan capture');
    }
    for (final anchor in rows) {
      final kind = anchor.read<String>('kind');
      if (kind == 'measurement' &&
          (anchor.read<String>('event_id') != id ||
           DateTime.tryParse(anchor.read<String>('instant_utc')) != log!.loggedAt?.toUtc())) {
        throw StateError('Measurement binding mismatch');
      }
      if (kind == 'sleepDeclaration' &&
          anchor.read<String>('sleep_quality') != log!.sleepQuality) {
        throw StateError('Sleep binding mismatch');
      }
    }
    return rows.map((r) => r.data).toList(growable: false);
  });

  /// Only newly created synthetic rows. Exact latest retry is idempotent.
  /// Existing journal records are never silently adopted or overwritten.
  Future<void> insert({
    required String operation, required String id, required int expected,
    required DateTime measuredAt, required double glucose,
    required List<D10CaptureCandidate> captures,
  }) => db.transaction(() async {
    final state = await _state();
    if (operation.trim().isEmpty || id.trim().isEmpty ||
        !measuredAt.isUtc || !glucose.isFinite) throw StateError('Invalid input');
    final kinds = <D10CaptureKind>{};
    final values = <Map<String,Object?>>[];
    String? sleep;
    for (final c in captures) {
      if (c.recordId != id || c.source != D10CaptureSource.manual ||
          !kinds.add(c.kind) ||
          (c.kind == D10CaptureKind.measurement && c.instant != measuredAt)) {
        throw StateError('Capture binding mismatch');
      }
      if (c.kind == D10CaptureKind.sleepDeclaration) sleep = c.sleepQuality!.name;
      values.add({'kind': c.kind.name, 'event_id': c.eventId,
        'civil_stamp': c.civilStamp, 'instant_utc': c.instant.toIso8601String(),
        'sleep_quality': c.sleepQuality?.name});
    }
    values.sort((a,b) => (a['kind'] as String).compareTo(b['kind'] as String));
    final op = await db.customSelect(
      'SELECT * FROM d10_capture_operations_v1 WHERE operation_id=?',
      variables: [Variable<String>(operation)],
    ).getSingleOrNull();
    final prior = await _row(id);
    final log = await _log(id);
    if (op != null) {
      if (op.read<String>('record_id') != id || prior == null ||
          prior.read<int>('retired') != 0 || prior.read<int>('revision') != 1 ||
          op.read<int>('revision') != 1 || log == null ||
          log.bloodSugar != glucose || log.loggedAt?.toUtc() != measuredAt ||
          log.sleepQuality != sleep || log.source != 'manual' ||
          jsonEncode(await anchors(id)) != jsonEncode(values)) {
        throw StateError('Conflicting replay');
      }
      return;
    }
    if (state.read<int>('revision') != expected || prior != null || log != null) {
      throw StateError('Stale or existing identity');
    }
    await db.into(db.logEntries).insert(LogEntriesCompanion.insert(
      clientUuid: id, createdAt: measuredAt, loggedAt: Value(measuredAt),
      bloodSugar: glucose, source: const Value('manual'),
      syncStatus: const Value('d10_candidate_local'),
      sleepQuality: Value(sleep),
    ));
    await db.customStatement('INSERT INTO d10_capture_rows_v1 VALUES (?,1,0)', [id]);
    for (final v in values) {
      await db.customStatement('INSERT INTO d10_capture_anchors_v1 VALUES (?,?,?,?,?,?)',
        [id, v['kind'], v['event_id'], v['civil_stamp'], v['instant_utc'], v['sleep_quality']]);
    }
    await db.customStatement('INSERT INTO d10_capture_operations_v1 VALUES (?,?,1)', [operation,id]);
    await db.customStatement('UPDATE d10_capture_state_v1 SET revision=revision+1');
  });

  // No grant API: purpose-specific suppression is rehearsed synthetically only.
  Future<void> hideFixture(String motif, int expectedGeneration) => db.transaction(() async {
    final s = await _state();
    if (s.read<int>('generation') != expectedGeneration ||
        !RegExp(r'^(?:(?:measurement|meal):(?:[01][0-9]|2[0-3])|sleep:(?:good|bad))$').hasMatch(motif)) {
      throw StateError('Invalid fixture suppression');
    }
    await db.customStatement('INSERT INTO d10_suppression_v1 VALUES (?,?)', [motif,expectedGeneration]);
  });

  Future<void> withdrawFixture(int expectedGeneration) => db.transaction(() async {
    final s = await _state();
    if (s.read<int>('generation') != expectedGeneration) throw StateError('Stale generation');
    await db.customStatement('DELETE FROM d10_suppression_v1');
    await db.customStatement('UPDATE d10_capture_state_v1 SET generation=generation+1');
  });
}
