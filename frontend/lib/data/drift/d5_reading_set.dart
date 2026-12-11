import 'dart:typed_data';
import '../../core/domain/glucose_quantity_evidence.dart';
import '../../services/synthetic_report_formatter.dart';
import 'database.dart';
import 'd5_dev_capture.dart';

/// One validated read snapshot for DEV consumers. Legacy-only paths preserve
/// the historical presentation exactly; no source unit is inferred.
final class D5ReadingSet {
  D5ReadingSet._(this.logs,this._evidence);
  final List<LogEntryData> logs;
  final Map<int,GlucoseQuantityEvidence> _evidence;
  static const unavailable = '—';
  bool get hasVersioned => _evidence.isNotEmpty;
  bool get allVersioned => logs.isNotEmpty && _evidence.length == logs.length;

  static Future<D5ReadingSet> load(AppDatabase db,List<LogEntryData> rows) async {
    final versioned = rows.where((r) => r.syncStatus == 'd5_candidate_local').toList();
    if (versioned.isEmpty) return D5ReadingSet._(List.unmodifiable(rows),const {});
    final port = await D5DevCapture.open(db);
    return db.transaction(() async {
      final evidence = <int,GlucoseQuantityEvidence>{};
      for (final row in versioned) {
        evidence[row.id] = await port.read(db,row);
      }
      return D5ReadingSet._(List.unmodifiable(rows),Map.unmodifiable(evidence));
    });
  }

  String display(LogEntryData row,String unit) {
    final evidence = _evidence[row.id];
    if (evidence == null) {
      if (row.syncStatus == 'd5_candidate_local') throw StateError('Missing evidence');
      return legacyDisplay(row.bloodSugar,unit);
    }
    return D5DevCapture.display(evidence,unit) ?? unavailable;
  }

  static String legacyDisplay(double mg,String unit) =>
      unit == 'mmol/L' ? (mg / 18.0).toStringAsFixed(1) : mg.toStringAsFixed(0);

  String averageDisplay(String unit) {
    if (logs.isEmpty) return unavailable;
    if (!hasVersioned) return legacyDisplay(
      logs.fold<double>(0,(sum,row)=>sum+row.bloodSugar)/logs.length,unit);
    // Never reinterpret unknown historical provenance as exact v1 evidence.
    if (!allVersioned) return unavailable;
    final ten = BigInt.from(10);
    BigInt sum = BigInt.zero;
    var scale = 0;
    for (final e in _evidence.values) {
      final text = D5DevCapture.boundary(e).canonicalMgDl;
      final parts = text.split('.');
      final decimals = parts.length == 1 ? 0 : parts.last.length;
      final numerator = BigInt.parse(parts.join());
      if (decimals > scale) {
        sum *= ten.pow(decimals-scale);
        scale=decimals;
      }
      sum += numerator * ten.pow(scale-decimals);
    }
    var denominator = ten.pow(scale)*BigInt.from(logs.length);
    var decimals = 0;
    if (unit == 'mmol/L') {
      // Derive exact rational divisor from the approved conversion constant.
      final factor = GlucoseConversionContract.mgDlPerMmolL.toString().split('.');
      sum *= ten.pow(factor.last.length);
      denominator *= BigInt.parse(factor.join());
      decimals=1;
    } else if (unit != 'mg/dL') {
      return unavailable;
    }
    sum *= ten.pow(decimals);
    final rounded = sum ~/ denominator +
        ((sum % denominator)*BigInt.two >= denominator ? BigInt.one : BigInt.zero);
    final digits=rounded.toString().padLeft(decimals+1,'0');
    return decimals==0 ? digits : digits.substring(0,digits.length-1)+'.'+digits.substring(digits.length-1);
  }

  /// Exact canonical inputs for descriptive plotting. No cached double,
  /// inferred legacy source, rounding, or clinical classification.
  String canonicalPlotValue(int id) {
    if (!allVersioned || !_evidence.containsKey(id)) {
      throw StateError('Versioned synthetic reading required');
    }
    return D5DevCapture.boundary(_evidence[id]!).canonicalMgDl;
  }

  Map<int, String> canonicalPlotValues() {
    if (!allVersioned) throw StateError('Versioned synthetic readings required');
    return Map.unmodifiable({
      for (final row in logs)
        row.id: canonicalPlotValue(row.id),
    });
  }

  /// Exact observed extrema and median for one nonempty group of readings.
  /// The caller must group by the existing civil-day/time axis. Conversion
  /// to pixel coordinates belongs to the renderer, not this contract.
  ({String min, String median, String max}) plotSummary(Iterable<int> ids) {
    final values = canonicalPlotValues();
    final selected = ids.toList(growable: false);
    if (selected.isEmpty || selected.toSet().length != selected.length ||
        selected.any((id) => !values.containsKey(id))) {
      throw StateError('Invalid plot group');
    }
    final parts = selected.map((id) => values[id]!.split('.')).toList();
    final ten = BigInt.from(10);
    int decimals(List<String> p) => p.length == 2 ? p.last.length : 0;
    final scale = parts.fold<int>(0, (s, p) => decimals(p) > s ? decimals(p) : s);
    final numerators = parts.map((p) =>
        BigInt.parse(p.join()) * ten.pow(scale - decimals(p))).toList()..sort();
    String canonical(BigInt n, int s) {
      while (s > 0 && n % ten == BigInt.zero) {
        n ~/= ten;
        s--;
      }
      final digits = n.toString().padLeft(s + 1, '0');
      return s == 0 ? digits :
          '${digits.substring(0, digits.length - s)}.${digits.substring(digits.length - s)}';
    }
    final mid = numerators.length ~/ 2;
    final median = numerators.length.isOdd
        ? canonical(numerators[mid], scale)
        : canonical((numerators[mid - 1] + numerators[mid]) * BigInt.from(5), scale + 1);
    return (min: canonical(numerators.first, scale), median: median,
        max: canonical(numerators.last, scale));
  }

  /// Only explicit debug synthetic data is exportable here. Reuse the
  /// established safe CSV/JSON formatter; no export action or patient sharing.
  Uint8List exportSynthetic(SyntheticReportFormat format,DateTime at) {
    if (!allVersioned) throw StateError('Versioned synthetic readings required');
    return SyntheticReportFormatter.build(format:format,generatedAtUtc:at,
      title:'SYNTHETIC ONLY - NOT A PATIENT REPORT',
      lines:[
        for (final row in logs) ...[
          SyntheticReportLine(label:'canonical_mg_dl',value:D5DevCapture.boundary(_evidence[row.id]!).canonicalMgDl,
              unit:'mg/dL',source:'synthetic_manual_v1'),
          SyntheticReportLine(label:'original_value',value:_evidence[row.id]!.originalRawValue.toString(),
              unit:_evidence[row.id]!.originalUnit!.ucumCode,source:'synthetic_manual_v1'),
        ],
      ]);
  }
}
