import '../core/domain/glucose_quantity_evidence.dart';
import '../features/journal/journal_read_contract_v1.dart';

/// Business-only extension for a lease already admitted by the coordinator.
/// A concrete implementation is required from the product durable backend.
/// This interface cannot acquire, identify, unlock or rebind a lease.
abstract interface class D1CompleteJournalLease {
  /// Lookup by the stable product UUID within this already bound lease.
  /// A valid absence is distinct from an unavailable/failed read.
  Future<D1JournalReadResult> readJournalEntry(String clientUuid);

  /// Ordinary creation only, of a complete validated entry for this same lease.
  /// Implementations MUST check existing durable authorization inside the
  /// actual storage transaction, enforce uniqueness and acknowledge creation
  /// only after durable commit. No owner/role/key accepted from caller.
  Future<D1JournalCreateReceipt> createJournalEntry(JournalCompleteReadV1 entry, {required String operationId});
}

/// Presentation-only approved measure projection, not a complete journal row.
enum D1JournalMeasureFormatV1 { partialSource, completeSource }

final class D1JournalMeasureV1 {
  const D1JournalMeasureV1({
    required this.clientUuid,
    required this.effectiveAt,
    required this.evidence,
    required this.format,
  });
  final String clientUuid;
  final DateTime effectiveAt;
  final GlucoseQuantityEvidence evidence;
  final D1JournalMeasureFormatV1 format;
}

/// Optional read only on the already-admitted journal. No owner parameter.
/// Successful empty list is valid; refusal/unavailability must throw.
abstract interface class D1JournalMeasureLease {
  Future<List<D1JournalMeasureV1>> readJournalMeasures({
    required int days, required DateTime now,
  });
}

sealed class D1JournalReadResult {
  const D1JournalReadResult();
  String get clientUuid;
}

final class D1JournalMissing extends D1JournalReadResult {
  const D1JournalMissing(this.clientUuid);
  @override
  final String clientUuid;
}

final class D1JournalPartial extends D1JournalReadResult {
  const D1JournalPartial(this.reading);
  final D1ReadingOnlyV1 reading;
  @override
  String get clientUuid => reading.uuid;
}

final class D1JournalFull extends D1JournalReadResult {
  const D1JournalFull(this.entry);
  final JournalCompleteReadV1 entry;
  @override
  String get clientUuid => entry.metadata.clientUuid;
}

enum D1JournalCreateStatus { created, duplicateEquivalent, duplicateConflict }

/// Neither duplicate status is confirmation of creation. After an interrupted operation,
/// callers may use normal read on the same admitted UUID to inspect outcome.
/// No retry, overwrite, or success inferred from a duplicate.
final class D1JournalCreateReceipt {
  const D1JournalCreateReceipt({
    required this.clientUuid,
    required this.status,
  });
  final String clientUuid;
  final D1JournalCreateStatus status;
}

/// Storage outcome or durable retirement could not be confirmed. No retry or access inferred.
final class D1JournalRetirementUnconfirmed implements Exception {
  const D1JournalRetirementUnconfirmed();
}
