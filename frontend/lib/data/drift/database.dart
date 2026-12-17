import 'dart:math' as math;
import 'package:drift/drift.dart';
import 'package:drift_flutter/drift_flutter.dart';
import 'package:uuid/uuid.dart';

import '../../services/d1_cutover_policy.dart';
import 'patient_vault_scope.dart';

part 'database.g.dart';

/// Server-confirmed undo with local values retained for explicit conflict review.
const documentUndoConflictStatus = 'document_undo_conflict';

// ============================================================================
// Database Tables
// ============================================================================

@DataClassName('LogEntryData')
class LogEntries extends Table {
  IntColumn get id => integer().autoIncrement()();
  DateTimeColumn get createdAt => dateTime()();
  RealColumn get bloodSugar => real()();
  RealColumn get insulinUnits => real().nullable()();
  TextColumn get glycemicContext => text().nullable()();
  TextColumn get mealType => text().nullable()();
  TextColumn get mealDescription => text().nullable()();
  TextColumn get mealItemsJson => text().nullable()();
  TextColumn get mealPortionsJson => text().nullable()();
  TextColumn get source => text().withDefault(const Constant('manual'))();
  TextColumn get syncStatus => text().withDefault(const Constant('pending'))();
  TextColumn get clientUuid => text().unique()();
  DateTimeColumn get loggedAt => dateTime().nullable()();
  IntColumn get fatigueLevel => integer().nullable()();
  BoolColumn get isSick => boolean().withDefault(const Constant(false))();
  BoolColumn get isStressed => boolean().withDefault(const Constant(false))();
  BoolColumn get isTired => boolean().withDefault(const Constant(false))();
  BoolColumn get isActive => boolean().withDefault(const Constant(false))();
  BoolColumn get ramadanMode => boolean().withDefault(const Constant(false))();
  TextColumn get sleepQuality => text().nullable()();
  IntColumn get syncAttempts => integer().withDefault(const Constant(0))();
  BoolColumn get errorSync => boolean().withDefault(const Constant(false))();
}

@DataClassName('MedicationEventData')
class MedicationEvents extends Table {
  IntColumn get id => integer().autoIncrement()();
  TextColumn get label => text()();
  RealColumn get dose => real().nullable()();
  TextColumn get unit => text().nullable()();
  DateTimeColumn get takenAt => dateTime()();
  DateTimeColumn get createdAt => dateTime()();
}

@DataClassName('ReminderData')
class Reminders extends Table {
  IntColumn get id => integer().autoIncrement()();
  TextColumn get title => text()();
  DateTimeColumn get dueAt => dateTime()();
  BoolColumn get enabled => boolean().withDefault(const Constant(true))();
  DateTimeColumn get createdAt => dateTime()();
}

@DataClassName('PatientProfileData')
class PatientProfiles extends Table {
  IntColumn get userId => integer()();
  @override
  Set<Column> get primaryKey => {userId};
  TextColumn get preferredLanguage =>
      text().withDefault(const Constant('fr'))();
  DateTimeColumn get updatedAt => dateTime()();
  TextColumn get diabetesType => text().nullable()();
  RealColumn get targetRangeLow => real().withDefault(const Constant(70.0))();
  RealColumn get targetRangeHigh => real().withDefault(const Constant(180.0))();
  TextColumn get unitPreference =>
      text().withDefault(const Constant('mg/dL'))();

  /// Treatment modality: 'insulin' | 'tablets' | 'lifestyle'
  TextColumn get treatment => text().nullable()();

  DateTimeColumn get ramadanStartDate => dateTime().nullable()();
  DateTimeColumn get ramadanEndDate => dateTime().nullable()();

  /// RGPD Art. 7 — explicit AI processing consent timestamp.
  /// null = no consent given or withdrawn.
  DateTimeColumn get aiConsentGivenAt => dateTime().nullable()();
}

@DataClassName('ChatMessageData')
class ChatMessages extends Table {
  IntColumn get id => integer().autoIncrement()();
  TextColumn get conversationId => text()();
  TextColumn get role => text()();
  TextColumn get message => text()();
  DateTimeColumn get createdAt => dateTime()();
}

// ============================================================================
// Database
// ============================================================================

@DriftDatabase(
  tables: [
    LogEntries,
    PatientProfiles,
    ChatMessages,
    MedicationEvents,
    Reminders,
  ],
)
class AppDatabase extends _$AppDatabase {
  // Every table in a vault lives in one isolated physical SQLite/IndexedDB
  // database. A legacy database cannot claim this identity post-hoc.
  final PatientVaultScope? patientVaultScope;
  final bool isSyntheticTestVault;

  // Legacy/testing path: never considered to be patient-isolated.
  AppDatabase(super.e) : patientVaultScope = null, isSyntheticTestVault = false;

  // Synthetic tests can verify the vault boundaries without writing to disk.
  AppDatabase.testPatientVault(super.e, this.patientVaultScope)
      : isSyntheticTestVault = true;

  // Default constructor using drift_flutter's recommended setup
  // LEGACY vault for existing pre-D7 data. Never interpret this historical
  // unscoped storage as belonging to the next authenticated account.
  AppDatabase.defaults()
    : patientVaultScope = null, isSyntheticTestVault = false,
      super(
        driftDatabase(
          name: requireD1LegacyDatabaseAllowed('amina'),
          web: DriftWebOptions(
            sqlite3Wasm: Uri.parse('sqlite3.wasm'),
            driftWorker: Uri.parse('drift_worker.js'),
          ),
        ),
      );

  // Isolated physical SQLite/IndexedDB vault for a verified principal.
  // This constructor intentionally does NOT migrate or read the legacy DB.
  // Integrating the runtime vault switch requires an independent full-flow
  // A→logout→B certification before any real patient use.
  AppDatabase.forPatientVault(PatientVaultScope scope)
    : patientVaultScope = scope, isSyntheticTestVault = false,
      super(
        driftDatabase(
          name: requireD1LegacyDatabaseAllowed(scope.databaseName),
          web: DriftWebOptions(
            sqlite3Wasm: Uri.parse('sqlite3.wasm'),
            driftWorker: Uri.parse('drift_worker.js'),
          ),
        ),
      );

  /// Local row key resolved only within the already-selected physical vault.
  /// Device-only sessions use row 1 inside their own UUID vault; native Django
  /// accounts must use the authenticated server ID, never a Firebase hash.
  int get activeProfileRowId => patientVaultScope?.nativeDjangoUserId ?? 1;

  @override
  int get schemaVersion => 12;

  @override
  MigrationStrategy get migration => MigrationStrategy(
    onCreate: (Migrator m) async {
      await m.createAll();
      await _createPatientTreatmentDeclarationTable();
    },
    onUpgrade: (Migrator m, int from, int to) async {
      if (from < 2) {
        await m.addColumn(logEntries, logEntries.loggedAt);
        await m.addColumn(logEntries, logEntries.fatigueLevel);
        await m.addColumn(logEntries, logEntries.isSick);
        await m.addColumn(logEntries, logEntries.isStressed);
        await m.addColumn(logEntries, logEntries.isTired);
        await m.addColumn(logEntries, logEntries.isActive);
        await m.addColumn(logEntries, logEntries.sleepQuality);
        await m.addColumn(logEntries, logEntries.syncAttempts);
        await m.addColumn(logEntries, logEntries.errorSync);
      }
      if (from < 3) {
        await m.addColumn(logEntries, logEntries.ramadanMode);
      }
      if (from < 4) {
        await m.addColumn(patientProfiles, patientProfiles.treatment);
      }
      if (from < 5) {
        await m.addColumn(patientProfiles, patientProfiles.aiConsentGivenAt);
      }
      if (from < 6) {
        await m.addColumn(logEntries, logEntries.glycemicContext);
      }
      if (from < 7) {
        await m.addColumn(logEntries, logEntries.mealItemsJson);
      }
      if (from < 8) {
        await m.addColumn(logEntries, logEntries.mealPortionsJson);
      }
      if (from < 9) {
        await m.addColumn(patientProfiles, patientProfiles.ramadanStartDate);
        await m.addColumn(patientProfiles, patientProfiles.ramadanEndDate);
      }
      if (from < 10) {
        await m.createTable(medicationEvents);
        await m.createTable(reminders);
      }
      // D7 additive data only. Retain PatientProfiles.treatment verbatim;
      // no legacy medication inference or cross-account adoption.
      if (from < 11) {
        await _createPatientTreatmentDeclarationTable();
      } else if (from < 12) {
        // Existing v11 rows are unacknowledged; never silently promote them
        // to synced after a schema upgrade.
        await customStatement("""
          ALTER TABLE patient_treatment_declarations_v1
          ADD COLUMN sync_status TEXT NOT NULL DEFAULT 'pending'
            CHECK (sync_status IN ('pending', 'confirmed', 'conflict'))
        """);
        await customStatement("""
          ALTER TABLE patient_treatment_declarations_v1
          ADD COLUMN base_server_updated_at TEXT
        """);
        await customStatement("""
          ALTER TABLE patient_treatment_declarations_v1
          ADD COLUMN local_generation INTEGER NOT NULL DEFAULT 1
            CHECK (local_generation >= 1)
        """);
      }
    },
  );

  Future<void> _createPatientTreatmentDeclarationTable() => customStatement('''
    CREATE TABLE IF NOT EXISTS patient_treatment_declarations_v1 (
      user_id INTEGER NOT NULL PRIMARY KEY,
      declaration_state TEXT NOT NULL
        CHECK (declaration_state IN
          ('not_answered', 'unsure', 'declared', 'none_declared')),
      codes_json TEXT NOT NULL,
      declaration_version INTEGER NOT NULL DEFAULT 1
        CHECK (declaration_version = 1),
      provenance TEXT NOT NULL CHECK (provenance = 'patient_declared'),
      updated_at_utc TEXT NOT NULL,
      sync_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (sync_status IN ('pending', 'confirmed', 'conflict')),
      base_server_updated_at TEXT,
      local_generation INTEGER NOT NULL DEFAULT 1
        CHECK (local_generation >= 1),
      FOREIGN KEY (user_id) REFERENCES patient_profiles(user_id)
        ON DELETE CASCADE
    )
  ''');

  Future<bool> setRamadanPeriod({DateTime? start, DateTime? end}) async {
    if ((start == null) != (end == null)) {
      throw ArgumentError('Ramadan period requires both dates or neither');
    }
    if (start != null && end != null && start.isAfter(end)) {
      throw ArgumentError('Ramadan period start must not be after end');
    }
    // Pre-D7 legacy fixtures retain their historical behavior. Patient vaults
    // never select or mutate an arbitrary first profile.
    final existing = patientVaultScope == null
        ? await (select(patientProfiles)..limit(1)).getSingleOrNull()
        : await getProfileForLocalUserId(activeProfileRowId);
    if (existing == null) return false;

    final updated =
        await (update(
          patientProfiles,
        )..where((row) => row.userId.equals(existing.userId))).write(
          PatientProfilesCompanion(
            updatedAt: Value(DateTime.now()),
            ramadanStartDate: Value(start),
            ramadanEndDate: Value(end),
          ),
        );
    return updated == 1;
  }

  // Watchers
  Stream<List<LogEntryData>> watchRecentLogs({int limit = 20}) {
    return (select(logEntries)
          ..where((t) => t.syncStatus.equals(documentUndoConflictStatus).not())
          ..orderBy([
            (t) =>
                OrderingTerm(expression: t.loggedAt, mode: OrderingMode.desc),
          ])
          ..limit(limit))
        .watch();
  }

  Future<List<LogEntryData>> getRecentLogs({int limit = 100}) {
    return (select(logEntries)
          ..where((t) => t.syncStatus.equals(documentUndoConflictStatus).not())
          ..orderBy([
            (t) =>
                OrderingTerm(expression: t.loggedAt, mode: OrderingMode.desc),
          ])
          ..limit(limit))
        .get();
  }

  Stream<List<LogEntryData>> watchLogsInRange(DateTime start, DateTime end) {
    return (select(logEntries)
          ..where((t) => t.loggedAt.isBetweenValues(start, end) &
              t.syncStatus.equals(documentUndoConflictStatus).not())
          ..orderBy([
            (t) =>
                OrderingTerm(expression: t.loggedAt, mode: OrderingMode.desc),
          ]))
        .watch();
  }

  // D7 migration primitive: a *local* ID must be resolved to a verified
  // account owner before it is passed here. Filtering alone does not provide
  // authentication or native/Firebase identity binding.
  Stream<PatientProfileData?> watchProfileForLocalUserId(int userId) {
    if (userId <= 0) {
      throw ArgumentError.value(userId, 'userId', 'Invalid local patient ID');
    }
    return (select(patientProfiles)
          ..where((row) => row.userId.equals(userId)))
        .watchSingleOrNull();
  }

  Future<PatientProfileData?> getProfileForLocalUserId(int userId) {
    if (userId <= 0) {
      throw ArgumentError.value(userId, 'userId', 'Invalid local patient ID');
    }
    return (select(patientProfiles)
          ..where((row) => row.userId.equals(userId)))
        .getSingleOrNull();
  }

  // LEGACY UNSCOPED: not safe for multi-account clinical sessions.
  // Keep until every caller is converted under a verified identity contract;
  // deleting/replacing without consumer migration could break enrollment.
  Stream<PatientProfileData?> watchProfile() {
    return (select(patientProfiles)..limit(1)).watchSingleOrNull();
  }

  // Queries
  Future<List<LogEntryData>> getPendingLogs() {
    return (select(logEntries)
          ..where((t) => t.syncStatus.equals('pending'))
          ..where((t) => t.errorSync.equals(false))
          ..where((t) => t.syncAttempts.isSmallerThanValue(3)))
        .get();
  }

  Future<List<LogEntryData>> getDocumentUndoConflicts() =>
      (select(logEntries)..where((t) =>
          t.syncStatus.equals(documentUndoConflictStatus))).get();

  Future<void> markLogAsSynced(int id) {
    return (update(logEntries)..where((t) => t.id.equals(id) &
        t.syncStatus.equals(documentUndoConflictStatus).not())).write(
      const LogEntriesCompanion(
        syncStatus: Value('synced'),
        errorSync: Value(false),
      ),
    );
  }

  Future<void> reportSyncFailure(int id, int currentAttempts) {
    return (update(logEntries)..where((t) => t.id.equals(id) &
        t.syncStatus.equals(documentUndoConflictStatus).not())).write(
      LogEntriesCompanion(
        syncAttempts: Value(currentAttempts + 1),
        errorSync: Value(currentAttempts + 1 >= 3),
      ),
    );
  }

  /// D4-A: reconcile an exact in-memory manual save attempt against its UUID.
  /// No upsert, no mutation of an existing row, no durable draft storage.
  Future<void> saveManualLogOnce(LogEntriesCompanion draft) async {
    if (!draft.clientUuid.present ||
        !draft.createdAt.present ||
        !draft.bloodSugar.present ||
        !draft.bloodSugar.value.isFinite ||
        draft.bloodSugar.value <= 0 ||
        !RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$')
            .hasMatch(draft.clientUuid.value) ||
        draft.id.present ||
        draft.source.present ||
        draft.syncStatus.present ||
        draft.syncAttempts.present ||
        draft.errorSync.present ||
        (draft.insulinUnits.present && draft.insulinUnits.value != null)) {
      throw StateError('D4 manual save refused');
    }
    T valueOr<T>(Value<T> value, T fallback) =>
        value.present ? value.value : fallback;
    // Drift's existing SQLite schema stores timestamps at second precision.
    int? seconds(DateTime? date) =>
        date == null ? null : date.millisecondsSinceEpoch ~/ 1000;
    bool matches(LogEntryData row) =>
        row.clientUuid == draft.clientUuid.value &&
        seconds(row.createdAt) == seconds(draft.createdAt.value) &&
        row.bloodSugar == draft.bloodSugar.value &&
        row.insulinUnits == null &&
        row.source == 'manual' &&
        row.glycemicContext == valueOr(draft.glycemicContext, null) &&
        row.mealType == valueOr(draft.mealType, null) &&
        row.mealDescription == valueOr(draft.mealDescription, null) &&
        row.mealItemsJson == valueOr(draft.mealItemsJson, null) &&
        row.mealPortionsJson == valueOr(draft.mealPortionsJson, null) &&
        seconds(row.loggedAt) == seconds(valueOr(draft.loggedAt, null)) &&
        row.fatigueLevel == valueOr(draft.fatigueLevel, null) &&
        row.isSick == valueOr(draft.isSick, false) &&
        row.isStressed == valueOr(draft.isStressed, false) &&
        row.isTired == valueOr(draft.isTired, false) &&
        row.isActive == valueOr(draft.isActive, false) &&
        row.ramadanMode == valueOr(draft.ramadanMode, false) &&
        row.sleepQuality == valueOr(draft.sleepQuality, null);
    await transaction(() async {
      Future<LogEntryData?> existing() =>
          (select(logEntries)
                ..where((row) => row.clientUuid.equals(draft.clientUuid.value)))
              .getSingleOrNull();
      var row = await existing();
      if (row == null) {
        // UNIQUE is the final authority. If another writer wins, reconcile;
        // any ignored non-UUID failure still fails the exact read-back below.
        await into(logEntries).insert(draft, mode: InsertMode.insertOrIgnore);
        row = await existing();
      }
      if (row == null || !matches(row)) {
        throw StateError('D4 manual save refused');
      }
    });
  }

  Future<int> countClinicalLogs() async {
    final count = logEntries.id.count();
    final query = selectOnly(logEntries)..addColumns([count]);
    query.where(logEntries.syncStatus.equals(documentUndoConflictStatus).not());
    return (await query.getSingle()).read(count) ?? 0;
  }

  Future<LogEntryData?> getClinicalLogById(int id) =>
      (select(logEntries)..where((row) => row.id.equals(id) &
          row.syncStatus.equals(documentUndoConflictStatus).not())).getSingleOrNull();

  Future<int> countLogs() {
    return logEntries.count().getSingle();
  }

  Future<LogEntryData?> getLogById(int id) {
    return (select(
      logEntries,
    )..where((t) => t.id.equals(id))).getSingleOrNull();
  }

  // Candidate rows cannot be changed into legacy pending writes or deleted
  // via the legacy editor. Only the candidate's own tombstone port can erase.
  Future<void> updateLog(int id, LogEntriesCompanion data) => transaction(() async {
    final row = await getLogById(id);
    if (row?.syncStatus == documentUndoConflictStatus) {
      throw StateError('Document undo conflict requires explicit resolution');
    }
    if (row?.syncStatus == 'd5_candidate_local') {
      throw StateError('Versioned measurement cannot use legacy edit');
    }
    await (update(logEntries)..where((t) => t.id.equals(id))).write(data);
  });

  Future<void> deleteLog(int id) => transaction(() async {
    final row = await getLogById(id);
    if (row?.syncStatus == documentUndoConflictStatus) {
      throw StateError('Document undo conflict requires explicit resolution');
    }
    if (row?.syncStatus == 'd5_candidate_local') {
      throw StateError('Versioned measurement cannot use legacy delete');
    }
    await (delete(logEntries)..where((t) => t.id.equals(id))).go();
  });

  /// RGPD Art. 7 — record explicit AI consent in the local DB.
  /// [granted] true = consent given, false = consent withdrawn.
  Future<void> setAiConsent({required bool granted}) async {
    final ts = granted ? DateTime.now() : null;
    // Pre-D7 legacy fixtures retain their historical behavior. Patient vaults
    // never select or mutate an arbitrary first profile.
    final existing = patientVaultScope == null
        ? await (select(patientProfiles)..limit(1)).getSingleOrNull()
        : await getProfileForLocalUserId(activeProfileRowId);
    if (existing != null) {
      await (update(patientProfiles)
            ..where((t) => t.userId.equals(existing.userId)))
          .write(PatientProfilesCompanion(aiConsentGivenAt: Value(ts)));
    }
  }

  Stream<List<MedicationEventData>> watchMedicationEvents({int limit = 50}) {
    return (select(medicationEvents)
          ..orderBy([
            (t) => OrderingTerm(expression: t.takenAt, mode: OrderingMode.desc),
          ])
          ..limit(limit))
        .watch();
  }

  Future<int> addMedicationEvent({
    required String label,
    double? dose,
    String? unit,
    required DateTime takenAt,
  }) {
    final cleanedUnit = unit?.trim();
    return into(medicationEvents).insert(
      MedicationEventsCompanion.insert(
        label: label.trim(),
        dose: Value(dose),
        unit: Value(
          cleanedUnit == null || cleanedUnit.isEmpty ? null : cleanedUnit,
        ),
        takenAt: takenAt,
        createdAt: DateTime.now(),
      ),
    );
  }

  Future<void> deleteMedicationEvent(int id) {
    return (delete(medicationEvents)..where((t) => t.id.equals(id))).go();
  }

  Stream<List<ReminderData>> watchReminders() {
    return (select(reminders)..orderBy([
          (t) => OrderingTerm(expression: t.dueAt, mode: OrderingMode.asc),
        ]))
        .watch();
  }

  Future<int> addReminder({required String title, required DateTime dueAt}) {
    return into(reminders).insert(
      RemindersCompanion.insert(
        title: title.trim(),
        dueAt: dueAt,
        createdAt: DateTime.now(),
      ),
    );
  }

  Future<void> setReminderEnabled(int id, bool enabled) {
    return (update(reminders)..where((t) => t.id.equals(id))).write(
      RemindersCompanion(enabled: Value(enabled)),
    );
  }

  Future<void> deleteReminder(int id) {
    return (delete(reminders)..where((t) => t.id.equals(id))).go();
  }

  // Generates 21 days of realistic Type-2 diabetic patient demo data.
  // Always clears existing entries first so data never goes stale (MISTAKES #22).
  Future<void> seedDemoData() async {
    // D11 defense in depth: even a direct method call cannot overwrite a
    // native or device-only patient vault with synthetic health measurements.
    // Unscoped legacy databases are retained for historical test fixtures and
    // never exposed through the patient runtime.
    if (patientVaultScope != null &&
        patientVaultScope!.databaseName !=
            PatientVaultScope.auditOnly().databaseName) {
      throw StateError('Demo seeding forbidden inside a patient vault');
    }
    return transaction(() async {
      // Delete all existing log entries — demo data must be fresh (relative to now).
      await delete(logEntries).go();

      final rng = math.Random(42);
      const uuid = Uuid();
      final now = DateTime.now();

      final mealSlots = [
        // (hour, minute, glycemicContext, mealType, baseGlucose, insulinBase)
        (7, 15, 'fasting', null, 95.0, 0.0),
        (8, 30, 'pre_meal', 'breakfast', 100.0, 0.0),
        (9, 45, 'post_meal', 'breakfast', 145.0, 0.0),
        (13, 0, 'pre_meal', 'lunch', 110.0, 4.0),
        (14, 30, 'post_meal', 'lunch', 170.0, 0.0),
        (19, 0, 'pre_meal', 'dinner', 105.0, 6.0),
        (20, 30, 'post_meal', 'dinner', 160.0, 0.0),
        (23, 0, 'other', null, 115.0, 0.0),
      ];

      for (int day = 20; day >= 0; day--) {
        final date = now.subtract(Duration(days: day));

        // Use 3-5 slots per day
        final slotCount = 3 + rng.nextInt(3);
        final slots = (mealSlots.toList()..shuffle(rng))
            .take(slotCount)
            .toList();

        for (final slot in slots) {
          final (hour, minute, glycemicContext, mealType, base, insulinBase) =
              slot;

          // Add realistic noise: ±25 mg/dL normal, occasional spikes
          double noise = (rng.nextDouble() - 0.5) * 50;
          // 10% chance of a notable event
          if (rng.nextDouble() < 0.10) noise += rng.nextBool() ? 60 : -40;

          final glucose = (base + noise).clamp(55.0, 300.0);
          final insulin = insulinBase > 0
              ? insulinBase + rng.nextInt(3).toDouble()
              : 0.0;

          final loggedAt = DateTime(
            date.year,
            date.month,
            date.day,
            hour,
            minute + rng.nextInt(15),
          );

          // Demo data must never fabricate readings in the future.
          if (loggedAt.isAfter(now)) continue;

          await into(logEntries).insert(
            LogEntriesCompanion.insert(
              createdAt: loggedAt,
              bloodSugar: glucose,
              insulinUnits: Value(insulin > 0 ? insulin : null),
              glycemicContext: Value(glycemicContext),
              mealType: Value(mealType),
              clientUuid: uuid.v4(),
              loggedAt: Value(loggedAt),
              syncStatus: const Value('synced'),
            ),
          );
        }
      }

      // Entrée "EN DIRECT" — il y a 2 min — active le Hero Live dans la démo
      final liveEntry = now.subtract(const Duration(minutes: 2));
      await into(logEntries).insert(
        LogEntriesCompanion.insert(
          createdAt: liveEntry,
          bloodSugar: 142.0,
          insulinUnits: const Value(null),
          glycemicContext: const Value('post_meal'),
          mealType: const Value('dinner'),
          clientUuid: uuid.v4(),
          loggedAt: Value(liveEntry),
          syncStatus: const Value('synced'),
        ),
      );

      // Ensure profile exists
      final existing = await (select(
        patientProfiles,
      )..limit(1)).getSingleOrNull();
      if (existing == null) {
        await into(patientProfiles).insert(
          PatientProfilesCompanion.insert(
            userId: const Value(1),
            updatedAt: now,
            diabetesType: const Value('type2'),
            targetRangeLow: const Value(70.0),
            targetRangeHigh: const Value(180.0),
            unitPreference: const Value('mg/dL'),
          ),
        );
      }
    });
  }
}
