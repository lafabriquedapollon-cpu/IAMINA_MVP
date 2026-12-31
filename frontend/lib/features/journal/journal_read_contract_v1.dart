import '../../core/domain/glucose_quantity_evidence.dart';

/// DATA preparation only. Neither a persistence format nor a mounted repository.
final class D1ReadingOnlyV1 {
  const D1ReadingOnlyV1({
    required this.uuid,
    required this.evidence,
    required this.recordedAt,
  });

  static const schemaVersion = 1;
  final String uuid; // Opaque D1 reading identifier; not a Drift row id.
  final GlucoseQuantityEvidence evidence;
  final DateTime recordedAt;
}

/// Proposed complete product read contract. All context fields are supplied
/// explicitly; nullable fields retain their existing meaning, not "not loaded".
final class JournalClinicalContextV1 {
  const JournalClinicalContextV1({
    required this.insulinUnits,
    required this.glycemicContext,
    required this.mealType,
    required this.mealDescription,
    required this.mealItemsJson,
    required this.mealPortionsJson,
    required this.fatigueLevel,
    required this.isSick,
    required this.isStressed,
    required this.isTired,
    required this.isActive,
    required this.ramadanMode,
    required this.sleepQuality,
  });
  final double? insulinUnits;
  final String? glycemicContext;
  final String? mealType;
  final String? mealDescription;
  final String? mealItemsJson;
  final String? mealPortionsJson;
  final int? fatigueLevel;
  final bool isSick;
  final bool isStressed;
  final bool isTired;
  final bool isActive;
  final bool ramadanMode;
  final String? sleepQuality;
}

/// Presentation metadata from the existing product, not access permissions.
final class JournalReadMetadataV1 {
  const JournalReadMetadataV1({
    required this.clientUuid,
    required this.createdAt,
    required this.loggedAt,
    required this.source,
    required this.syncStatus,
  });
  final String clientUuid; // Existing product identifier, no int/UUID mapping.
  final DateTime createdAt;
  final DateTime? loggedAt;
  final String source;
  final String syncStatus;
}

/// No conversion from D1ReadingOnlyV1 to this type is defined.
final class JournalCompleteReadV1 {
  const JournalCompleteReadV1({
    required this.metadata,
    required this.evidence,
    required this.context,
  });
  static const schemaVersion = 1;
  final JournalReadMetadataV1 metadata;
  final GlucoseQuantityEvidence evidence;
  final JournalClinicalContextV1 context;
}
