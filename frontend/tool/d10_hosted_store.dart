import 'dart:convert';

import 'package:drift/drift.dart';
import 'package:crypto/crypto.dart';
import 'package:uuid/uuid.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:drift/wasm.dart';
import 'package:sqlite3/wasm.dart';
import 'package:amina/services/d1_cutover_policy.dart';

import 'd10_hosted_capture.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';

/// Candidate ONLY: synthetic fixture, never constructed by app/runtime.
/// Hosted tool only; product AppDatabase remains v12. No actual patient grant.
final class D10SyntheticV13 extends AppDatabase {
  D10SyntheticV13._(QueryExecutor e)
      : super.testPatientVault(e, PatientVaultScope.nativeDjango(900001));

  // Hosted tool only. Never construct a persistent database or accept a
  // caller's executor/identity. The product candidate stays debug-only.
  static Future<D10SyntheticV13> openHostedMemory() async {
    const origin = String.fromEnvironment('IAMINA_HOSTED_REVIEW_ORIGIN');
    const enabled = bool.fromEnvironment('IAMINA_HOSTED_REVIEW_CANDIDATE');
    if (!kIsWeb || !enabled || !kD1CutoverCandidate ||
        kD1SyntheticEntryCandidate || Uri.base.scheme != 'https' ||
        Uri.base.origin != origin || Uri.base.path != '/' ||
        Uri.base.queryParametersAll['recette']?.length != 1 ||
        Uri.base.queryParameters['recette'] != 'synthetic') {
      throw StateError('Isolated hosted fixture required');
    }
    final sqlite = await WasmSqlite3.loadFromUrl(Uri.base.resolve('sqlite3.wasm'));
    sqlite.registerVirtualFileSystem(InMemoryFileSystem(), makeDefault: true);
    return D10SyntheticV13._(WasmDatabase(
      sqlite3: sqlite, path: '/d10-hosted-memory.sqlite'));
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
    await customStatement('''
      CREATE TABLE d10_consent_fixture_v1 (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        owner INTEGER NOT NULL CHECK (owner IN (900001,900002)),
        purpose TEXT NOT NULL,
        version TEXT NOT NULL,
        notice_hash TEXT NOT NULL,
        locale TEXT NOT NULL,
        generation INTEGER NOT NULL CHECK (generation >= 0),
        receipt_id TEXT NOT NULL UNIQUE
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
  }) => _save(operation: operation, id: id, expected: expected,
      measuredAt: measuredAt, glucose: glucose, captures: captures);

  /// Explicit re-attestation of a previously captured synthetic row.
  /// No adoption of legacy rows; no inferred carry-forward of anchors.
  Future<void> correctFixture({
    required String operation, required String id, required int expected,
    required int expectedRowRevision, required DateTime measuredAt,
    required double glucose, required List<D10CaptureCandidate> captures,
  }) {
    if (expectedRowRevision < 1) throw StateError('Invalid row revision');
    return _save(operation: operation, id: id, expected: expected,
        expectedRowRevision: expectedRowRevision, measuredAt: measuredAt,
        glucose: glucose, captures: captures);
  }

  Future<void> _save({
    required String operation, required String id, required int expected,
    int? expectedRowRevision, required DateTime measuredAt,
    required double glucose, required List<D10CaptureCandidate> captures,
  }) => db.transaction(() async {
    final state = await _state();
    final targetRevision = (expectedRowRevision ?? 0) + 1;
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
          prior.read<int>('retired') != 0 ||
          prior.read<int>('revision') != targetRevision ||
          op.read<int>('revision') != targetRevision || log == null ||
          log.bloodSugar != glucose || log.loggedAt?.toUtc() != measuredAt ||
          log.sleepQuality != sleep || log.source != 'manual' ||
          jsonEncode(await anchors(id)) != jsonEncode(values)) {
        throw StateError('Conflicting replay');
      }
      return;
    }
    if (state.read<int>('revision') != expected) throw StateError('Stale source revision');
    if (expectedRowRevision == null) {
      if (prior != null || log != null) throw StateError('Existing identity');
      await db.into(db.logEntries).insert(LogEntriesCompanion.insert(
        clientUuid: id, createdAt: measuredAt, loggedAt: Value(measuredAt),
        bloodSugar: glucose, source: const Value('manual'),
        syncStatus: const Value('d10_candidate_local'),
        sleepQuality: Value(sleep),
      ));
      await db.customStatement('INSERT INTO d10_capture_rows_v1 VALUES (?,1,0)', [id]);
    } else {
      if (prior == null || prior.read<int>('retired') != 0 ||
          prior.read<int>('revision') != expectedRowRevision ||
          log == null || log.syncStatus != 'd10_candidate_local' || log.source != 'manual') {
        throw StateError('Stale or unclassified capture');
      }
      // Existing trigger invalidates anchors and increments both revisions.
      final changed = await (db.update(db.logEntries)
        ..where((r) => r.clientUuid.equals(id))).write(LogEntriesCompanion(
          loggedAt: Value(measuredAt), bloodSugar: Value(glucose),
          sleepQuality: Value(sleep),
        ));
      if (changed != 1 || (await _row(id))?.read<int>('revision') != targetRevision) {
        throw StateError('Correction revision mismatch');
      }
    }
    for (final v in values) {
      await db.customStatement('INSERT INTO d10_capture_anchors_v1 VALUES (?,?,?,?,?,?)',
        [id, v['kind'], v['event_id'], v['civil_stamp'], v['instant_utc'], v['sleep_quality']]);
    }
    await db.customStatement('INSERT INTO d10_capture_operations_v1 VALUES (?,?,?)',
      [operation,id,targetRevision]);
    if (expectedRowRevision == null) {
      await db.customStatement('UPDATE d10_capture_state_v1 SET revision=revision+1');
    }
    if (await revision() != expected + 1 ||
        jsonEncode(await anchors(id)) != jsonEncode(values)) {
      throw StateError('Capture readback mismatch');
    }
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
    await db.customStatement('DELETE FROM d10_consent_fixture_v1');
    await db.customStatement('UPDATE d10_capture_state_v1 SET generation=generation+1');
  });
}

/// In-memory ticket. A durable receipt is evidence, never permission after
/// reload. Synthetic fixture ONLY; no reviewed notice or patient admission.
final class D10ConsentTicket {
  const D10ConsentTicket._(this._session, this._receipt, this.generation, this.revision);
  final D10ConsentFixtureSession _session;
  final String _receipt;
  final int generation, revision;
}

final class D10ConsentFixtureSession {
  D10ConsentFixtureSession(this._store);
  final D10CaptureStore _store;
  String? _receipt;
  int? _generation, _pendingWithdrawal;
  bool _busy = false;

  bool get activeInMemory => _receipt != null && !_busy;
  bool get withdrawalUnconfirmed => _pendingWithdrawal != null;

  static String? noticeHash(String locale) {
    final copy = D10HabitsNoticeCandidate.textFor(locale);
    return copy == null ? null : sha256.convert(utf8.encode(copy)).toString();
  }

  Future<void> activateFixture({
    required String purpose, required String version, required String locale,
    required String hash, required bool explicitGesture, required int expectedGeneration,
  }) async {
    if (_busy || _pendingWithdrawal != null || _receipt != null ||
        !explicitGesture || purpose != D10HabitsNoticeCandidate.purpose ||
        version != D10HabitsNoticeCandidate.version || noticeHash(locale) != hash) {
      throw StateError('Consent fixture refused');
    }
    _busy = true;
    try {
      final id = const Uuid().v4();
      await _store.db.transaction(() async {
        if (await _store.generation() != expectedGeneration) throw StateError('Stale consent generation');
        await _store.db.customStatement('DELETE FROM d10_consent_fixture_v1');
        await _store.db.customStatement(
          'INSERT INTO d10_consent_fixture_v1 VALUES (1,?,?,?,?,?,?,?)',
          [_store.db.owner,purpose,version,hash,locale,expectedGeneration,id]);
        final row = await _store.db.customSelect('SELECT * FROM d10_consent_fixture_v1').getSingle();
        if (row.read<String>('receipt_id') != id ||
            row.read<int>('owner') != _store.db.owner ||
            row.read<int>('generation') != expectedGeneration ||
            row.read<String>('purpose') != purpose ||
            row.read<String>('version') != version ||
            row.read<String>('notice_hash') != hash ||
            row.read<String>('locale') != locale) {
          throw StateError('Consent receipt readback mismatch');
        }
      });
      _receipt = id;
      _generation = expectedGeneration;
    } finally { _busy = false; }
  }

  Future<bool> _current() async {
    final id = _receipt;
    final gen = _generation;
    if (!activeInMemory || id == null || gen == null || await _store.generation() != gen) return false;
    final row = await _store.db.customSelect('SELECT * FROM d10_consent_fixture_v1').getSingleOrNull();
    return row != null && row.read<int>('owner') == _store.db.owner &&
      row.read<String>('receipt_id') == id && row.read<int>('generation') == gen &&
      row.read<String>('purpose') == D10HabitsNoticeCandidate.purpose &&
      row.read<String>('version') == D10HabitsNoticeCandidate.version &&
      row.read<String>('notice_hash') == noticeHash(row.read<String>('locale')) &&
      !_busy && _receipt == id;
  }

  Future<D10ConsentTicket?> ticketFixture() => _store.db.transaction(() async {
    if (!await _current()) return null;
    final revision = await _store.revision();
    if (!await _current()) return null;
    return D10ConsentTicket._(this,_receipt!,_generation!,revision);
  });

  // Check only: never a UI publication or a runtime admission decision.
  Future<bool> validateFixture(D10ConsentTicket ticket) => _store.db.transaction(() async {
    if (!identical(ticket._session,this) || ticket._receipt != _receipt ||
        ticket.generation != _generation || !await _current()) return false;
    if (await _store.revision() != ticket.revision) return false;
    return await _current();
  });

  Future<void> withdrawFixture() async {
    if (_busy) throw StateError('Consent operation already running');
    final expected = _pendingWithdrawal ?? _generation;
    // Synchronous local hide before storage. Pending failure is memory-only.
    _receipt = null;
    _generation = null;
    if (expected == null) throw StateError('No fixture consent to withdraw');
    _pendingWithdrawal = expected;
    _busy = true;
    try {
      await _store.withdrawFixture(expected);
      _pendingWithdrawal = null;
    } finally { _busy = false; }
  }
}
