import '../../services/d1_journal_runtime_contract.dart';

/// Presentation metadata only; no data access or admission capability.
enum D1JournalRangeV1 {
  last7Days(7),
  last30Days(30),
  allHistory(0);

  const D1JournalRangeV1(this.days);
  final int days;
}

/// Unavailable is never interchangeable with an empty successful collection.
sealed class D1JournalCollectionV1 {
  const D1JournalCollectionV1();

  /// Projects already-supplied typed rows; does not fetch or attest them.
  static D1JournalCollectionV1 fromRows(
    List<D1JournalReadResult> rows,
  ) {
    final accepted = <D1JournalReadResult>[];
    final seen = <String>{};
    for (final row in rows) {
      if (row is D1JournalMissing ||
          row.clientUuid.isEmpty ||
          !seen.add(row.clientUuid)) {
        return const D1JournalCollectionUnavailableV1();
      }
      accepted.add(row);
    }
    return D1JournalCollectionAvailableV1._(
      List<D1JournalReadResult>.unmodifiable(accepted),
    );
  }
}

final class D1JournalCollectionUnavailableV1
    extends D1JournalCollectionV1 {
  const D1JournalCollectionUnavailableV1();
}

final class D1JournalCollectionAvailableV1 extends D1JournalCollectionV1 {
  const D1JournalCollectionAvailableV1._(this.rows);
  final List<D1JournalReadResult> rows;
}

/// Date is obtained only from the existing row metadata.
/// A partial row retains its own recordedAt and is never promoted to complete.
DateTime? journalCollectionDateV1(D1JournalReadResult row) => switch (row) {
  D1JournalFull(:final entry) =>
    entry.metadata.loggedAt ?? entry.metadata.createdAt,
  D1JournalPartial(:final reading) => reading.recordedAt,
  D1JournalMissing() => null,
};

/// Inclusive finite ranges mirror JournalQueries; all history is unbounded.
/// Tie order is deterministic by opaque UUID, without modifying identifiers.
/// No unit conversion, clinical inference, persistence or authorization.
D1JournalCollectionV1 selectJournalRangeV1(
  D1JournalCollectionV1 collection, {
  required D1JournalRangeV1 range,
  required DateTime now,
}) {
  if (collection is! D1JournalCollectionAvailableV1) return collection;
  final lower = now.subtract(Duration(days: range.days));
  final rows = collection.rows.where((row) {
    if (range == D1JournalRangeV1.allHistory) return true;
    final at = journalCollectionDateV1(row)!;
    return !at.isBefore(lower) && !at.isAfter(now);
  }).toList();
  rows.sort((left, right) {
    final timeOrder = journalCollectionDateV1(right)!
        .compareTo(journalCollectionDateV1(left)!);
    return timeOrder != 0
        ? timeOrder
        : left.clientUuid.compareTo(right.clientUuid);
  });
  return D1JournalCollectionV1.fromRows(rows);
}
