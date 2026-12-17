import 'glucose_quantity_evidence.dart';

/// D5-11 isolated numeric candidate; never used by patient runtime.
/// Lexical acceptance here is NOT v1 envelope canonical-token validation.
final class GlucoseBoundaryCandidate {
  const GlucoseBoundaryCandidate._(this.canonicalMgDl, this.band);
  final String canonicalMgDl;
  final String band;
  static final _token = RegExp(r'^([0-9]+)(?:\.([0-9]+))?(?:[eE]([+-]?[0-9]+))?$');

  static (BigInt, int)? _parse(String token) {
    if (token.isEmpty || token.length > 32) return null;
    final m = _token.firstMatch(token);
    if (m == null || m.end != token.length) return null;
    final exp = int.tryParse(m[3] ?? '0');
    final binary = double.tryParse(token);
    if (exp == null || exp.abs() > 400 || binary == null ||
        !binary.isFinite || binary <= 0) return null;
    final fraction = m[2] ?? '';
    return (BigInt.parse(m[1]! + fraction), exp - fraction.length);
  }

  static GlucoseBoundaryCandidate? fromToken(String token, String unit) {
    final raw = _parse(token);
    final source = GlucoseSourceUnit.fromExplicitUcumCode(unit);
    if (raw == null || source == null) return null;
    var (n, e) = raw;
    final ten = BigInt.from(10);
    if (source == GlucoseSourceUnit.mmolL) {
      final (factor, scale) = _parse(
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
    final band = compare(54) < 0 ? 'L2'
        : compare(70) < 0 ? 'L1'
        : compare(180) <= 0 ? 'IN'
        : compare(250) <= 0 ? 'H1' : 'H2';
    while (e < 0 && n % ten == BigInt.zero) {
      n ~/= ten;
      e++;
    }
    final digits = n.toString().padLeft(1-e, '0');
    final split = digits.length + e;
    final canonical = e == 0 ? digits
        : digits.substring(0, split) + '.' + digits.substring(split);
    return GlucoseBoundaryCandidate._(canonical, band);
  }
}
