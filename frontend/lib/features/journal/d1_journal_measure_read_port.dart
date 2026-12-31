import '../../services/d1_journal_runtime_contract.dart';
import '../../services/d1_runtime_admission.dart';
import 'd1_journal_collection_v1.dart';

/// Read-only presentation port. Never adapts measures to legacy clinical rows.
abstract interface class D1JournalMeasureReadPort {
  bool get isActive;
  Future<void> get locallyRetired;
  Future<List<D1JournalMeasureV1>> readMeasures({
    required D1JournalRangeV1 range,
    required DateTime now,
  });
}

/// Uses the existing admitted session; it cannot acquire another session.
final class D1SessionJournalMeasureReadPort
    implements D1JournalMeasureReadPort {
  const D1SessionJournalMeasureReadPort(this._session);
  final D1RuntimeSession _session;

  @override
  bool get isActive => _session.isActive;

  @override
  Future<void> get locallyRetired => _session.locallyRetired;

  @override
  Future<List<D1JournalMeasureV1>> readMeasures({
    required D1JournalRangeV1 range,
    required DateTime now,
  }) => _session.readJournalMeasures(range: range, now: now);
}
