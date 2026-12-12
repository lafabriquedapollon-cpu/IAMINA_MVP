// Synthetic QA only. Never import from lib/ or use real patient data.
// D8-B: no clinical threshold, forecast, recommendation or persistence.

enum WeightChangeStatus { available, insufficient, invalid, conflict, scopeMismatch }

enum WeightSource { syntheticFixture }

final class WeightObservation {
  const WeightObservation({
    required this.owner,
    required this.id,
    required this.date,
    required this.grams,
    required this.source,
  });
  final String owner;
  final String id;
  final String date; // Exact Gregorian YYYY-MM-DD; measurement date, not entry date.
  final int grams; // Exact kg value scaled by 1000; never inferred or rounded.
  final WeightSource source;
}

final class WeightChange {
  const WeightChange._(this.status, {this.first, this.last, this.count = 0});

  final WeightChangeStatus status;
  final WeightObservation? first;
  final WeightObservation? last;
  final int count;
  int? get deltaGrams =>
      status == WeightChangeStatus.available ? last!.grams - first!.grams : null;
}

bool _canonicalDate(String value) {
  if (value.length != 10 ||
      !RegExp(r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$').hasMatch(value)) {
    return false;
  }
  final year = int.parse(value.substring(0, 4));
  final month = int.parse(value.substring(5, 7));
  final day = int.parse(value.substring(8, 10));
  if (year == 0 || month < 1 || month > 12 || day < 1 || day > 31) {
    return false;
  }
  final parsed = DateTime.utc(year, month, day);
  return parsed.year == year && parsed.month == month && parsed.day == day;
}

bool _token(String value) => value.isNotEmpty && value.trim() == value;

bool _same(WeightObservation a, WeightObservation b) =>
    a.owner == b.owner &&
    a.id == b.id &&
    a.date == b.date &&
    a.grams == b.grams &&
    a.source == b.source;

/// Compare the earliest and latest distinct measurement dates, not a clinical trend.
/// All invalid/conflicting inputs fail closed. No partial data is returned on refusal.
/// Only synthetic owner identifiers and fixtures may be supplied by the QA harness.
WeightChange describeWeightChange({
  required String expectedOwner,
  required String asOfDate,
  required Iterable<WeightObservation> observations,
}) {
  const invalid = WeightChange._(WeightChangeStatus.invalid);
  const conflict = WeightChange._(WeightChangeStatus.conflict);
  if (!_token(expectedOwner) || !_canonicalDate(asOfDate)) return invalid;
  final rows = List<WeightObservation>.of(observations);
  if (rows.any((row) => row.owner != expectedOwner)) {
    return const WeightChange._(WeightChangeStatus.scopeMismatch);
  }
  final byId = <String, WeightObservation>{};
  final byDate = <String, WeightObservation>{};
  for (final row in rows) {
    // 2^53-1 is the exact integer representation limit for JS, not a clinical limit.
    if (!_token(row.id) ||
        !_canonicalDate(row.date) ||
        row.date.compareTo(asOfDate) > 0 ||
        row.grams <= 0 ||
        row.grams > 9007199254740991 ||
        row.source != WeightSource.syntheticFixture) {
      return invalid;
    }
  }
  for (final row in rows) {
    final prior = byId[row.id];
    if (prior != null) {
      if (!_same(prior, row)) return conflict;
      continue; // Exact replay, not a new observation.
    }
    if (byDate.containsKey(row.date)) return conflict; // Ambiguous same-day order.
    byId[row.id] = row;
    byDate[row.date] = row;
  }
  if (byDate.length < 2) {
    return const WeightChange._(WeightChangeStatus.insufficient);
  }
  final ordered = byDate.values.toList()
    ..sort((a, b) => a.date.compareTo(b.date));
  return WeightChange._(
    WeightChangeStatus.available,
    first: ordered.first,
    last: ordered.last,
    count: ordered.length,
  );
}
