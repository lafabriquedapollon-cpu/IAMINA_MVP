import '../../core/domain/glucose_display_projection.dart';
import '../../core/domain/glucose_quantity_evidence.dart';
import '../../core/domain/glucose_quantity_storage_envelope.dart';
import '../../services/d1_journal_runtime_contract.dart';
import '../journal/d1_journal_collection_v1.dart';
import '../journal/d1_journal_measure_read_port.dart';

enum D1DashboardRangeV1 {
  last24Hours(Duration(hours: 24)),
  last7Days(Duration(days: 7)),
  last14Days(Duration(days: 14)),
  last30Days(Duration(days: 30));

  const D1DashboardRangeV1(this.duration);
  final Duration duration;
}

/// Only descriptive measure evidence. Context and medicines are not in
/// this projection; unavailable is not a claim that none exist.
enum D1DashboardDetailAvailability { unavailable }

final class D1DashboardPointV1 {
  const D1DashboardPointV1._(this.row, this.display, this.canonicalMgDl);

  final D1JournalMeasureV1 row;
  final GlucoseDisplayProjection? display;
  final String? canonicalMgDl;
}

typedef D1DashboardSummaryV1 = ({
  String averageDisplay,
  String minMgDl,
  String medianMgDl,
  String maxMgDl,
});

final class D1DashboardSelectionV1 {
  const D1DashboardSelectionV1._(this.points, this.summary);

  final List<D1DashboardPointV1> points;
  // Null for an empty group, unknown display unit, or ANY unsupported value.
  // Consumers must not plot a subset when the whole group is unsupported.
  final D1DashboardSummaryV1? summary;
}

/// One bounded, ephemeral, already-admitted measure snapshot. The host
/// remains responsible for discarding it on local retirement, changing
/// session or disposal. No acquisition, persistence or owner lookup.
final class D1DashboardMeasureSnapshotV1 {
  const D1DashboardMeasureSnapshotV1._(
    this.asOf,
    this.displayUnit,
    this.points,
    this.futureCount,
  );

  final DateTime asOf;
  final GlucoseSourceUnit? displayUnit;
  final List<D1DashboardPointV1> points;
  final int futureCount;
  D1DashboardDetailAvailability get context =>
      D1DashboardDetailAvailability.unavailable;
  D1DashboardDetailAvailability get medicines =>
      D1DashboardDetailAvailability.unavailable;

  // The latest at or before asOf, across the entire admitted history.
  // Future rows are never shown as the latest observed reading.
  D1DashboardPointV1? get latest => points.isEmpty ? null : points.first;

  /// No exceptions are converted to an empty collection. Preserve genuine
  /// lease failures for the existing host retirement path.
  static Future<D1DashboardMeasureSnapshotV1> read(
    D1JournalMeasureReadPort port, {
    required DateTime now,
    required GlucoseSourceUnit? displayUnit,
  }) async {
    if (!port.isActive) {
      throw StateError('Dashboard session unavailable');
    }
    final rows = await port.readMeasures(
      range: D1JournalRangeV1.allHistory,
      now: now,
    );
    if (!port.isActive) {
      throw StateError('Dashboard session unavailable');
    }
    return fromRows(rows, now: now, displayUnit: displayUnit);
  }

  static D1DashboardMeasureSnapshotV1 fromRows(
    List<D1JournalMeasureV1> rows, {
    required DateTime now,
    required GlucoseSourceUnit? displayUnit,
  }) {
    if (rows.length > 2048) {
      throw const FormatException('Dashboard snapshot unavailable');
    }
    final seen = <String>{};
    final points = <D1DashboardPointV1>[];
    var futureCount = 0;
    for (final row in rows) {
      if (!seen.add(row.clientUuid) || !row.evidence.hasExplicitSourceUnit) {
        throw const FormatException('Dashboard snapshot unavailable');
      }
      final envelope = GlucoseQuantityStorageEnvelope.encode(
        clientUuid: row.clientUuid,
        evidence: row.evidence,
      );
      if (row.effectiveAt.isAfter(now)) {
        futureCount++;
        continue;
      }
      final canonical = _canonicalMgDlForSummary(
        envelope['original_value'] as String,
        envelope['original_unit'] as String,
      );
      points.add(D1DashboardPointV1._(
        row,
        displayUnit == null
            ? null
            : GlucoseDisplayProjection.fromEvidence(row.evidence, displayUnit),
        canonical,
      ));
    }
    points.sort((left, right) {
      final time = right.row.effectiveAt.compareTo(left.row.effectiveAt);
      return time != 0
          ? time
          : left.row.clientUuid.compareTo(right.row.clientUuid);
    });
    return D1DashboardMeasureSnapshotV1._(
      now,
      displayUnit,
      List.unmodifiable(points),
      futureCount,
    );
  }

  D1DashboardSelectionV1 select(D1DashboardRangeV1 range) {
    final lower = asOf.subtract(range.duration);
    final selected = List<D1DashboardPointV1>.unmodifiable(
      points.where((point) => !point.row.effectiveAt.isBefore(lower)),
    );
    final unit = displayUnit;
    if (unit == null || selected.isEmpty ||
        selected.any((point) => point.canonicalMgDl == null)) {
      return D1DashboardSelectionV1._(selected, null);
    }
    return D1DashboardSelectionV1._(
      selected,
      _summary(selected.map((point) => point.canonicalMgDl!), unit),
    );
  }
}

/// Same exact decimal arithmetic as D5ReadingSet.averageDisplay and
/// plotSummary, but with neutral typed inputs, never legacy Drift IDs.
D1DashboardSummaryV1 _summary(
  Iterable<String> canonicalValues,
  GlucoseSourceUnit unit,
) {
  final parts = canonicalValues.map((value) => value.split('.')).toList();
  final ten = BigInt.from(10);
  int decimals(List<String> p) => p.length == 2 ? p.last.length : 0;
  final scale = parts.fold<int>(
    0,
    (s, p) => decimals(p) > s ? decimals(p) : s,
  );
  final nums = parts.map((p) =>
      BigInt.parse(p.join()) * ten.pow(scale - decimals(p))).toList()..sort();
  var sum = nums.fold<BigInt>(BigInt.zero, (a, b) => a + b);
  var denominator = ten.pow(scale) * BigInt.from(nums.length);
  final displayDecimals = unit == GlucoseSourceUnit.mmolL ? 1 : 0;
  if (unit == GlucoseSourceUnit.mmolL) {
    final factor =
        GlucoseConversionContract.mgDlPerMmolL.toString().split('.');
    sum *= ten.pow(factor.last.length);
    denominator *= BigInt.parse(factor.join());
  }
  sum *= ten.pow(displayDecimals);
  final rounded = sum ~/ denominator +
      ((sum % denominator) * BigInt.two >= denominator
          ? BigInt.one
          : BigInt.zero);
  final digits = rounded.toString().padLeft(displayDecimals + 1, '0');
  final average = displayDecimals == 0
      ? digits
      : '${digits.substring(0, digits.length - 1)}.${digits.substring(digits.length - 1)}';
  String canonical(BigInt n, int s) {
    while (s > 0 && n % ten == BigInt.zero) {
      n ~/= ten;
      s--;
    }
    final text = n.toString().padLeft(s + 1, '0');
    return s == 0
        ? text
        : '${text.substring(0, text.length - s)}.${text.substring(text.length - s)}';
  }
  final mid = nums.length ~/ 2;
  final median = nums.length.isOdd
      ? canonical(nums[mid], scale)
      : canonical((nums[mid - 1] + nums[mid]) * BigInt.from(5), scale + 1);
  return (
    averageDisplay: average,
    minMgDl: canonical(nums.first, scale),
    medianMgDl: median,
    maxMgDl: canonical(nums.last, scale),
  );
}

// Exact historical R6 decimal summary support; no band/target/advice.
// The existing 30–600 representability restriction is retained solely for
// compatibility of the descriptive plot, not as a clinical threshold.
final _d1SummaryToken = RegExp(r'^([0-9]+)(?:\.([0-9]+))?(?:[eE]([+-]?[0-9]+))?$');

(BigInt, int)? _parseD1SummaryToken(String token) {
    if (token.isEmpty || token.length > 32) return null;
    final m = _d1SummaryToken.firstMatch(token);
    if (m == null || m.end != token.length) return null;
    final exp = int.tryParse(m[3] ?? '0');
    final binary = double.tryParse(token);
    if (exp == null || exp.abs() > 400 || binary == null ||
        !binary.isFinite || binary <= 0) return null;
    final fraction = m[2] ?? '';
    return (BigInt.parse(m[1]! + fraction), exp - fraction.length);
  }

String? _canonicalMgDlForSummary(String token, String unit) {
    final raw = _parseD1SummaryToken(token);
    final source = GlucoseSourceUnit.fromExplicitUcumCode(unit);
    if (raw == null || source == null) return null;
    var (n, e) = raw;
    final ten = BigInt.from(10);
    if (source == GlucoseSourceUnit.mmolL) {
      final (factor, scale) = _parseD1SummaryToken(
        GlucoseConversionContract.mgDlPerMmolL.toString())!;
      n *= factor;
      e += scale;
    }
    if (e > 0) {
      n *= ten.pow(e);
      e = 0;
    }
    final d = ten.pow(-e);
    int compare(int bound) => n.compareTo(BigInt.from(bound) * d);
    if (compare(30) < 0 || compare(600) > 0) return null;
    while (e < 0 && n % ten == BigInt.zero) {
      n ~/= ten;
      e++;
    }
    final digits = n.toString().padLeft(1-e, '0');
    final split = digits.length + e;
    final canonical = e == 0 ? digits
        : digits.substring(0, split) + '.' + digits.substring(split);
    return canonical;
  }
