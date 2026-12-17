import 'dart:convert';

import 'package:drift/drift.dart';

import 'database.dart';
import 'document_undo_reconciler.dart' show DocumentUndoLookup;
import '../../services/sync_api_contract.dart';
import 'patient_treatment_declaration_store.dart';

/// Versioned local-first backup/restore for IAMINA's Drift-owned pilot data.
///
/// The payload contains only rows already present in the local database. It does
/// not upload, transmit, encrypt, or otherwise move data by itself.
final class LocalBackup {
  static const int formatVersion = 1;
  static const int scopedFormatVersion = 2;

  // Version 1 applies only to the historical unscoped "amina" database.
  // It cannot be imported into an authenticated patient vault without review.
  static Future<String> exportJson(AppDatabase db) async {
    if (db.patientVaultScope != null) {
      throw StateError('Use the patient-vault backup protocol.');
    }
    return _exportRows(db);
  }

  static Future<String> exportVaultJson(AppDatabase db) async {
    final scope = db.patientVaultScope;
    if (scope == null) {
      throw StateError('Cannot claim legacy mixed data as a patient vault.');
    }
    await _assertExportOwnerScope(db);
    final envelope = _asMap(jsonDecode(await _exportRows(db)), 'backup');
    envelope['formatVersion'] = scopedFormatVersion;
    envelope['vaultName'] = scope.databaseName;
    final declaredRows = await db.customSelect(
      '''SELECT user_id, declaration_state, codes_json, declaration_version,
         provenance, updated_at_utc, sync_status,
         base_server_updated_at, local_generation
         FROM patient_treatment_declarations_v1''',
    ).get();
    envelope['treatmentDeclarations'] = [
      for (final row in declaredRows) Map<String, dynamic>.from(row.data),
    ];
    return jsonEncode(envelope);
  }

  static Future<String> _exportRows(AppDatabase db) async {
    final logs = await db.select(db.logEntries).get();
    final profiles = await db.select(db.patientProfiles).get();
    if (db.patientVaultScope == null && profiles.length > 1) {
      throw StateError('Ambiguous legacy backup: multiple patient profiles.');
    }
    final chats = await db.select(db.chatMessages).get();
    final medications = await db.select(db.medicationEvents).get();
    final reminders = await db.select(db.reminders).get();

    return jsonEncode(<String, dynamic>{
      'formatVersion': formatVersion,
      'schemaVersion': db.schemaVersion,
      'createdAtUtc': DateTime.now().toUtc().toIso8601String(),
      'logEntries': logs.map((row) => row.toJson()).toList(),
      'patientProfiles': profiles.map((row) => row.toJson()).toList(),
      'chatMessages': chats.map((row) => row.toJson()).toList(),
      'medicationEvents': medications.map((row) => row.toJson()).toList(),
      'reminders': reminders.map((row) => row.toJson()).toList(),
    });
  }

  static Future<void> restoreJson(AppDatabase db, String rawBackup) async {
    if (db.patientVaultScope != null) {
      throw StateError('Legacy restore cannot overwrite a patient vault.');
    }
    final root = _asMap(jsonDecode(rawBackup), 'backup root');
    if (root['vaultName'] != null) {
      throw const FormatException('Scoped data cannot be imported as legacy data');
    }
    final existingDeclarations = await db.customSelect(
      'SELECT user_id FROM patient_treatment_declarations_v1 LIMIT 1',
    ).get();
    if (existingDeclarations.isNotEmpty) {
      throw StateError('Legacy format cannot overwrite D7 declarations.');
    }
    return _restoreRows(db, root);
  }

  static Future<void> restoreVaultJson(
    AppDatabase db,
    String rawBackup, {
    DocumentUndoLookup? lookupUndoStatus,
    bool Function()? isSessionActive,
  }) async {
    final scope = db.patientVaultScope;
    if (scope == null) {
      throw StateError('A scoped backup requires a scoped destination.');
    }
    final root = _asMap(jsonDecode(rawBackup), 'backup root');
    if (root['formatVersion'] != scopedFormatVersion ||
        root['vaultName'] != scope.databaseName) {
      throw const FormatException('Backup vault identity mismatch');
    }
    // Check owner before touching even a single destination row. Restoring
    // old unscoped backup requires an explicit, separate recovery flow.
    final owner = db.activeProfileRowId;
    final profiles = _rows(root, 'patientProfiles');
    if (profiles.length > 1 ||
        profiles.any((row) => row['userId'] != owner) ||
        (profiles.isEmpty && _hasUnownedClinicalRows(root))) {
      throw const FormatException('Backup does not match its patient vault owner');
    }
    final legacyV10 = root['schemaVersion'] == 10 &&
        db.schemaVersion == 11 && root['treatmentDeclarations'] == null;
    // V11 scoped exports contain the patient's statements but no CAS receipt.
    // Import them into v12 as PENDING: never invent server confirmation.
    final olderV11 = root['schemaVersion'] == 11 &&
        db.schemaVersion == 12;
    if (!legacyV10 && root['schemaVersion'] == 11 &&
        root['treatmentDeclarations'] == null) {
      throw const FormatException('D7 declarations missing from patient backup');
    }
    if (legacyV10 || olderV11) {
      final existingDeclarations = await db.customSelect(
        'SELECT user_id FROM patient_treatment_declarations_v1 LIMIT 1',
      ).get();
      if (existingDeclarations.isNotEmpty) {
        throw StateError('Old backup cannot overwrite newer D7 declarations.');
      }
    }
    final declarations = legacyV10
        ? <Map<String, dynamic>>[]
        : [
            for (final row in _rows(root, 'treatmentDeclarations'))
              if (olderV11)
                {
                  ...row,
                  'sync_status': 'pending',
                  'base_server_updated_at': null,
                  'local_generation': 1,
                }
              else
                row,
          ];
    for (final row in declarations) {
      if (row['user_id'] != owner || profiles.isEmpty) {
        throw const FormatException('Foreign patient treatment declaration');
      }
      _validatedTreatmentDeclarationRow(row);
    }
    root['formatVersion'] = formatVersion;
    return _restoreRows(db, root, declarations: declarations,
      lookupUndoStatus: lookupUndoStatus, isSessionActive: isSessionActive);
  }

  static Future<void> _restoreRows(
    AppDatabase db,
    Map<String, dynamic> root, {
    List<Map<String, dynamic>> declarations = const [],
    DocumentUndoLookup? lookupUndoStatus,
    bool Function()? isSessionActive,
  }) async {

    if (root['formatVersion'] != formatVersion) {
      throw FormatException(
        'Unsupported backup formatVersion: ${root['formatVersion']}',
      );
    }
    final legacyV10 = db.patientVaultScope == null &&
        root['schemaVersion'] == 10 && db.schemaVersion == 11;
    final scopedV10 = db.patientVaultScope != null &&
        root['schemaVersion'] == 10 && db.schemaVersion == 11 &&
        declarations.isEmpty;
    final scopedV11 = db.patientVaultScope != null &&
        root['schemaVersion'] == 11 && db.schemaVersion == 12;
    if (root['schemaVersion'] != db.schemaVersion &&
        !legacyV10 && !scopedV10 && !scopedV11) {
      throw FormatException(
        'Backup schemaVersion ${root['schemaVersion']} does not match '
        'database schemaVersion ${db.schemaVersion}',
      );
    }

    // Decode every row before opening the destructive transaction. A malformed
    // payload therefore cannot clear a healthy local database.
    var logs = _rows(root, 'logEntries')
        .map(LogEntryData.fromJson)
        .toList(growable: false);
    final profiles = _rows(root, 'patientProfiles')
        .map(PatientProfileData.fromJson)
        .toList(growable: false);
    final chats = _rows(root, 'chatMessages')
        .map(ChatMessageData.fromJson)
        .toList(growable: false);
    final medications = _rows(root, 'medicationEvents')
        .map(MedicationEventData.fromJson)
        .toList(growable: false);
    final reminders = _rows(root, 'reminders')
        .map(ReminderData.fromJson)
        .toList(growable: false);

    if (profiles.length > 1) {
      throw StateError('Backup contains ambiguous multiple patient profiles.');
    }
    // Old restore must not erase data belonging to another recorded owner.
    final existing = await db.select(db.patientProfiles).get();
    if (existing.length > 1 ||
        (existing.isNotEmpty &&
            (profiles.isEmpty ||
                existing.single.userId != profiles.single.userId))) {
      throw StateError('Restore owner mismatch; original data preserved.');
    }

    // A native restore is a new source of potentially stale rows, even when
    // the destination has never observed the server tombstones. Do not admit
    // unverified readings offline or interpret a missing receipt as clean.
    final patientId = db.patientVaultScope?.nativeDjangoUserId;
    final candidates = logs.where((row) =>
        row.syncStatus != documentUndoConflictStatus).toList();
    final requiresProbe = patientId != null && candidates.isNotEmpty;
    void requireRestoreSession() {
      if (requiresProbe && (isSessionActive?.call() != true ||
          db.patientVaultScope?.nativeDjangoUserId != patientId)) {
        throw StateError('Native backup verification unavailable.');
      }
    }
    if (patientId != null && candidates.isNotEmpty) {
      requireRestoreSession();
      if (lookupUndoStatus == null) {
        throw StateError('Native backup requires fresh undo verification.');
      }
      final ids = candidates.map((row) => row.clientUuid).toList();
      if (ids.toSet().length != ids.length) {
        throw const FormatException('Duplicate backup UUID.');
      }
      final undone = <String>{};
      for (var offset = 0; offset < ids.length; offset += 200) {
        requireRestoreSession();
        final page = documentUndoRequestIds(ids.skip(offset).take(200));
        final receipt = await lookupUndoStatus(patientId, page);
        requireRestoreSession();
        if (receipt.patientId != patientId ||
            receipt.checkedIds.length != page.length ||
            !receipt.checkedIds.containsAll(page) ||
            !receipt.checkedIds.containsAll(receipt.undoneIds)) {
          throw StateError('Invalid backup undo verification.');
        }
        undone.addAll(receipt.undoneIds);
      }
      logs = [for (final row in logs)
        if (undone.contains(row.clientUuid))
          if (row.syncStatus == 'd5_candidate_local')
            throw StateError('Versioned reading conflicts with document undo.')
          else
            row.copyWith(syncStatus: documentUndoConflictStatus, errorSync: true)
        else row];
    }

    await db.transaction(() async {
      requireRestoreSession();
      // Never let an older backup erase a known server-confirmed undo or a
      // locally retained independent edit. Refuse before any destructive write.
      // This is a same-vault guard, not freshness proof for a new device.
      final conflicts = await db.getDocumentUndoConflicts();
      final incomingByUuid = {for (final row in logs) row.clientUuid: row};
      if (conflicts.any((row) => incomingByUuid[row.clientUuid] != row)) {
        throw StateError('Backup would overwrite a document undo conflict.');
      }
      requireRestoreSession();
      await db.customStatement('DELETE FROM patient_treatment_declarations_v1');
      await db.delete(db.logEntries).go();
      await db.delete(db.patientProfiles).go();
      await db.delete(db.chatMessages).go();
      await db.delete(db.medicationEvents).go();
      await db.delete(db.reminders).go();

      for (final row in logs) {
        await db.into(db.logEntries).insert(row);
      }
      for (final row in profiles) {
        await db.into(db.patientProfiles).insert(row);
      }
      for (final row in chats) {
        await db.into(db.chatMessages).insert(row);
      }
      for (final row in medications) {
        await db.into(db.medicationEvents).insert(row);
      }
      for (final row in reminders) {
        await db.into(db.reminders).insert(row);
      }
      for (final row in declarations) {
        await db.customStatement('''
          INSERT INTO patient_treatment_declarations_v1
            (user_id, declaration_state, codes_json,
             declaration_version, provenance, updated_at_utc,
             sync_status, base_server_updated_at, local_generation)
          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', [
          row['user_id'], row['declaration_state'], row['codes_json'],
          row['declaration_version'], row['provenance'], row['updated_at_utc'],
          row['sync_status'], row['base_server_updated_at'],
          row['local_generation'],
        ]);
      }
      final newDeclarations = await db.customSelect(
        'SELECT user_id FROM patient_treatment_declarations_v1',
      ).get();
      if (newDeclarations.length != declarations.length) {
        throw StateError('D7 backup declaration row count mismatch');
      }

      await _requireCount(
        'logEntries',
        logs.length,
        db.logEntries.count().getSingle(),
      );
      await _requireCount(
        'patientProfiles',
        profiles.length,
        db.patientProfiles.count().getSingle(),
      );
      await _requireCount(
        'chatMessages',
        chats.length,
        db.chatMessages.count().getSingle(),
      );
      await _requireCount(
        'medicationEvents',
        medications.length,
        db.medicationEvents.count().getSingle(),
      );
      await _requireCount(
        'reminders',
        reminders.length,
        db.reminders.count().getSingle(),
      );
      requireRestoreSession();
    });
  }

  static void _validatedTreatmentDeclarationRow(Map<String, dynamic> row) {
    try {
      if (row['user_id'] is! int || (row['user_id'] as int) <= 0 ||
          row['declaration_version'] != 1 ||
          row['provenance'] != 'patient_declared' ||
          row['updated_at_utc'] is! String ||
          !const {'pending', 'confirmed', 'conflict'}
              .contains(row['sync_status']) ||
          row['local_generation'] is! int ||
          (row['local_generation'] as int) < 1) {
        throw const FormatException('Invalid D7 declaration metadata');
      }
      DateTime.parse(row['updated_at_utc'] as String);
      final serverRevision = row['base_server_updated_at'];
      if (serverRevision != null) {
        if (serverRevision is! String ||
            !RegExp(r'(Z|[+-][0-9]{2}:[0-9]{2})$')
                .hasMatch(serverRevision)) {
          throw const FormatException('Invalid D7 CAS revision');
        }
        DateTime.parse(serverRevision);
      }
      if (row['sync_status'] == 'confirmed' && serverRevision == null) {
        throw const FormatException('Confirmed D7 declaration lacks receipt');
      }
      final codes = jsonDecode(row['codes_json'] as String);
      if (codes is! List || codes.any((code) => code is! String)) {
        throw const FormatException('Invalid D7 codes array');
      }
      validatePatientTreatmentDeclarationV1(
        state: row['declaration_state'] as String,
        codes: codes.cast<String>().toList(growable: false),
      );
    } catch (_) {
      throw const FormatException('Invalid D7 declaration record');
    }
  }

  static bool _hasUnownedClinicalRows(Map<String, dynamic> root) =>
      ['logEntries', 'chatMessages', 'medicationEvents', 'reminders']
          .any((table) => _rows(root, table).isNotEmpty);

  static Future<void> _assertExportOwnerScope(AppDatabase db) async {
    if (db.patientVaultScope == null) return;
    final expected = db.activeProfileRowId;
    final profiles = await db.select(db.patientProfiles).get();
    if (profiles.length > 1 ||
        profiles.any((p) => p.userId != expected)) {
      throw StateError('Native vault contains a foreign patient profile');
    }
    if (profiles.isEmpty) {
      final counts = await Future.wait([
        db.select(db.logEntries).get(),
        db.select(db.chatMessages).get(),
        db.select(db.medicationEvents).get(),
        db.select(db.reminders).get(),
      ]);
      if (counts.any((rows) => rows.isNotEmpty)) {
        throw StateError('Unattributed clinical rows cannot be exported');
      }
    }
  }

  static Map<String, dynamic> _asMap(dynamic value, String label) {
    if (value is! Map) {
      throw FormatException('$label must be a JSON object');
    }
    return Map<String, dynamic>.from(value);
  }

  static List<Map<String, dynamic>> _rows(
    Map<String, dynamic> root,
    String key,
  ) {
    final value = root[key];
    if (value is! List) {
      throw FormatException('$key must be a JSON array');
    }
    return value
        .map((row) => _asMap(row, '$key row'))
        .toList(growable: false);
  }

  static Future<void> _requireCount(
    String table,
    int expected,
    Future<int> actualFuture,
  ) async {
    final actual = await actualFuture;
    if (actual != expected) {
      throw StateError(
        'Backup restore count mismatch for $table: expected $expected, got $actual',
      );
    }
  }
}
