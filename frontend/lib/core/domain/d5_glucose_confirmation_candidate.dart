import 'glucose_boundary_candidate.dart';
import 'glucose_quantity_evidence.dart';
import 'glucose_quantity_storage_envelope.dart';

/// Pure D5 candidate; not a UI, admission, persistence or clinical authority.
/// No implicit unit, no inferred value from chat, no network or vault access.
final class D5GlucoseConfirmationCandidate {
  const D5GlucoseConfirmationCandidate._(this._evidence, this.originalValue,
      this.originalUnit, this.canonicalMgDl);

  final GlucoseQuantityEvidence _evidence;
  final String originalValue;
  final String originalUnit;
  final String canonicalMgDl;

  static final _uuidV4 = RegExp(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
  );

  /// Reuses the donor's exact capture check, without its obsolete vault port.
  /// Normalizes decimal comma, but rejects a numeric precision collapse.
  static D5GlucoseConfirmationCandidate? prepare(String input, String? unit) {
    final raw = input.trim().replaceAll(',', '.');
    final declared = GlucoseSourceUnit.fromExplicitUcumCode(unit);
    if (declared == null || unit == null) return null;
    final exact = GlucoseBoundaryCandidate.fromToken(raw, unit);
    final number = double.tryParse(raw);
    if (exact == null || number == null) return null;
    try {
      final evidence = GlucoseQuantityEvidence.userEntry(
        originalValue: number, declaredUnit: declared,
      );
      final token = GlucoseQuantityStorageEnvelope.encode(
        clientUuid: 'fixture', evidence: evidence,
      )['original_value'] as String;
      final roundtrip = GlucoseBoundaryCandidate.fromToken(token, unit);
      if (roundtrip?.canonicalMgDl != exact.canonicalMgDl) return null;
      return D5GlucoseConfirmationCandidate._(
        evidence, token, unit, exact.canonicalMgDl,
      );
    } on ArgumentError {
      return null;
    }
  }

  /// Produces an envelope only for the explicitly confirmed current draft.
  /// This is a testable data contract, NOT proof of user consent or admission.
  /// The caller must separately verify the actual admitted session and action.
  Map<String, Object>? confirmedEnvelope({
    required String clientUuid,
    required bool confirmed,
    required String currentInput,
    required String? currentUnit,
  }) {
    if (!confirmed || clientUuid.length != 36 ||
        !_uuidV4.hasMatch(clientUuid)) return null;
    final current = prepare(currentInput, currentUnit);
    if (current == null || current.originalValue != originalValue ||
        current.originalUnit != originalUnit ||
        current.canonicalMgDl != canonicalMgDl) return null;
    return GlucoseQuantityStorageEnvelope.encode(
      clientUuid: clientUuid, evidence: _evidence,
    );
  }
}
