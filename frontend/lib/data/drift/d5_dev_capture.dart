import 'dart:convert';
import 'package:drift/drift.dart' show Value;
import 'package:uuid/uuid.dart';
import 'package:flutter/foundation.dart' show kDebugMode;
import '../../core/domain/glucose_boundary_candidate.dart';
import '../../core/domain/glucose_quantity_evidence.dart';
import '../../core/domain/glucose_quantity_storage_envelope.dart';
import '../../core/domain/glucose_display_projection.dart';
import '../../services/sync_service.dart' show journalContextFieldsForSync;
import 'database.dart';
import 'glucose_quantity_candidate_store.dart';

/// Explicit injected DEV port, never installed by a product route/provider.
/// Reserved IDs alone are not an authorization decision. A debug synthetic
/// test-vault constructor is also required; no product vault can open it.
final class D5DevCapture {
  D5DevCapture._(this._db, this._store);
  final AppDatabase _db;
  final GlucoseQuantityCandidateStore _store;

  static Future<D5DevCapture> open(AppDatabase db, {bool initialize = false}) async {
    if (!kDebugMode || !db.isSyntheticTestVault) {
      throw StateError('Explicit debug test vault required');
    }
    return D5DevCapture._(db, await GlucoseQuantityCandidateStore.openSynthetic(
      db, initialize: initialize));
  }

  bool matches(AppDatabase db) => identical(_db, db) && kDebugMode && db.isSyntheticTestVault;

  static GlucoseQuantityEvidence? capture(String input, String unit) {
    final raw = input.trim().replaceAll(',', '.');
    final declared = GlucoseSourceUnit.fromExplicitUcumCode(unit);
    final exact = GlucoseBoundaryCandidate.fromToken(raw, unit);
    final number = double.tryParse(raw);
    if (declared == null || exact == null || number == null) return null;
    try {
      final evidence = GlucoseQuantityEvidence.userEntry(originalValue: number, declaredUnit: declared);
      final token = GlucoseQuantityStorageEnvelope.encode(
        clientUuid: 'fixture', evidence: evidence)['original_value'] as String;
      final roundtrip = GlucoseBoundaryCandidate.fromToken(token, unit);
      // No invented source precision: reject rather than silently collapse a
      // lexical number that cannot be represented by the existing v1 codec.
      return roundtrip?.canonicalMgDl == exact.canonicalMgDl ? evidence : null;
    } on ArgumentError {
      return null;
    }
  }

  static GlucoseBoundaryCandidate boundary(GlucoseQuantityEvidence evidence) {
    final encoded = GlucoseQuantityStorageEnvelope.encode(clientUuid: 'fixture', evidence: evidence);
    return GlucoseBoundaryCandidate.fromToken(
      encoded['original_value'] as String, encoded['original_unit'] as String)!;
  }

  static String? display(GlucoseQuantityEvidence evidence, String unit) {
    final target = GlucoseSourceUnit.fromExplicitUcumCode(unit);
    return target == null ? null : GlucoseDisplayProjection.fromEvidence(evidence, target)?.numericText;
  }

  Future<void> save(AppDatabase db, LogEntriesCompanion snapshot,
      GlucoseQuantityEvidence evidence) async {
    if (!matches(db)) throw StateError('Synthetic session mismatch');
    boundary(evidence); // exact storage bound; legacy D4 permits wider input
    await _store.saveManualOnceSynthetic(snapshot, evidence);
  }

  Future<GlucoseQuantityEvidence> read(AppDatabase db, LogEntryData expected) async {
    if (!matches(db)) throw StateError('Synthetic session mismatch');
    return db.transaction(() async {
      if (expected.syncStatus != 'd5_candidate_local' ||
          await db.getLogById(expected.id) != expected) {
        throw StateError('Stale or unversioned measurement');
      }
      final evidence = await _store.read(expected.clientUuid);
      if (evidence == null || !evidence.hasExplicitSourceUnit) {
        throw StateError('Missing versioned evidence');
      }
      boundary(evidence);
      return evidence;
    });
  }

  /// Explicit correction of a local-only immutable measurement. A new UUID
  /// and the old tombstone commit atomically; the old UUID never resurrects.
  Future<String> replace(AppDatabase db, LogEntryData expected,
      GlucoseQuantityEvidence evidence) async {
    if (!matches(db)) throw StateError('Synthetic session mismatch');
    return db.transaction(() async {
      final previous = await read(db, expected);
      if (previous.originalUnit == evidence.originalUnit &&
          previous.originalRawValue == evidence.originalRawValue) {
        return expected.clientUuid;
      }
      if (expected.insulinUnits != null || expected.loggedAt == null ||
          expected.ramadanMode || expected.isTired) {
        throw StateError('Unsupported context for correction');
      }
      final uuid = const Uuid().v4();
      await save(db, LogEntriesCompanion.insert(
        clientUuid: uuid, createdAt: expected.createdAt,
        loggedAt: Value(expected.loggedAt),
        bloodSugar: evidence.canonicalMgDl!,
        glycemicContext: Value(expected.glycemicContext),
        mealType: Value(expected.mealType),
        mealDescription: Value(expected.mealDescription),
        mealItemsJson: Value(expected.mealItemsJson),
        mealPortionsJson: Value(expected.mealPortionsJson),
        fatigueLevel: Value(expected.fatigueLevel),
        isSick: Value(expected.isSick), isStressed: Value(expected.isStressed),
        isActive: Value(expected.isActive), sleepQuality: Value(expected.sleepQuality),
      ), evidence);
      await _store.delete(expected.clientUuid);
      return uuid;
    });
  }

  Future<void> erase(AppDatabase db, LogEntryData expected) async {
    if (!matches(db)) throw StateError('Synthetic session mismatch');
    await db.transaction(() async {
      await read(db, expected);
      await _store.delete(expected.clientUuid);
    });
  }

  /// Serialize a validated readback, not a pending legacy float row.
  /// No network, sync-state mutation or acknowledgement is performed here.
  Future<Map<String, Object?>> payload(AppDatabase db, String uuid) async {
    if (!matches(db)) throw StateError('Synthetic session mismatch');
    return db.transaction(() async {
      final evidence = await _store.read(uuid);
      if (evidence == null || !evidence.hasExplicitSourceUnit) {
        throw StateError('Versioned measurement required');
      }
      final row = await (db.select(db.logEntries)
        ..where((r) => r.clientUuid.equals(uuid))).getSingle();
      if (row.insulinUnits != null || row.ramadanMode || row.isTired ||
          row.loggedAt == null || row.source != 'manual') {
        throw StateError('Unsupported versioned snapshot');
      }
      Object decodeList(String? raw) {
        if (raw == null) return <Object>[];
        final decoded = jsonDecode(raw);
        if (decoded is! List) throw const FormatException('Invalid context snapshot');
        return decoded;
      }
      return <String, Object?>{
        'envelope': GlucoseQuantityStorageEnvelope.encode(clientUuid: uuid, evidence: evidence),
        'context': <String, Object?>{
          'logged_at': row.loggedAt!.toUtc().toIso8601String(),
          'glycemic_context': row.glycemicContext ?? '',
          'meal_type': row.mealType ?? '',
          'meal_description': row.mealDescription ?? '',
          'meal_items': decodeList(row.mealItemsJson),
          'meal_portions': decodeList(row.mealPortionsJson),
          ...journalContextFieldsForSync(isSick: row.isSick, isStressed: row.isStressed,
            isActive: row.isActive, sleepQuality: row.sleepQuality, fatigueLevel: row.fatigueLevel),
        },
      };
    });
  }
}
