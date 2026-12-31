import '../core/domain/glucose_quantity_evidence.dart';
import 'consent_notice_contract.dart';

/// Product presentation metadata only. No authority, storage, identity or
/// session acquisition. Real producers must distinguish a successful absence
/// from unavailability and use the same already-admitted owner and store.
sealed class D1ProductProfileReadResult {
  const D1ProductProfileReadResult();
}

final class D1ProductProfileUnavailable extends D1ProductProfileReadResult {
  const D1ProductProfileUnavailable();
}

final class D1ProductProfileAbsent extends D1ProductProfileReadResult {
  const D1ProductProfileAbsent();
}

/// Only the stored display preference, plus the recorded consent timestamp
/// used by the existing consent service. This is not a clinical profile.
final class D1ProductProfilePresent extends D1ProductProfileReadResult {
  const D1ProductProfilePresent({
    required this.recordedDisplayUnit,
    required this.recordedAiConsentAt,
  });

  final String recordedDisplayUnit;
  final DateTime? recordedAiConsentAt;

  /// Display only: never evidence for the source unit of a reading.
  GlucoseSourceUnit? get explicitDisplayPreference =>
      GlucoseSourceUnit.fromExplicitUcumCode(recordedDisplayUnit);
}

sealed class D1ProductConsentNoticeReadResult {
  const D1ProductConsentNoticeReadResult();
}

final class D1ProductConsentNoticeUnavailable
    extends D1ProductConsentNoticeReadResult {
  const D1ProductConsentNoticeUnavailable();
}

final class D1ProductConsentNoticeAbsent
    extends D1ProductConsentNoticeReadResult {
  const D1ProductConsentNoticeAbsent();
}

final class D1ProductConsentWithdrawalPending
    extends D1ProductConsentNoticeReadResult {
  const D1ProductConsentWithdrawalPending();
}

/// An observed claim, not proof of consent. Authentic current evidence,
/// timestamp, withdrawal state and server egress remain existing gates.
final class D1ProductConsentNoticeObserved
    extends D1ProductConsentNoticeReadResult {
  const D1ProductConsentNoticeObserved(this.recordedClaim);

  final ConsentNoticeClaim recordedClaim;
}

/// Both observations must come from the same admitted owner. Their presence
/// does not authorize AI processing, clinical inference or onboarding.
final class D1ProductProfileObservation {
  const D1ProductProfileObservation({
    required this.profile,
    required this.notice,
  });

  final D1ProductProfileReadResult profile;
  final D1ProductConsentNoticeReadResult notice;
}

/// Unimplemented product boundary. No owner argument permits scope change.
/// A producer must use the existing admitted session, never a separate DB,
/// and verify active/retired lifecycle before and after a read. Local
/// retirement is a UI invalidation signal, not proof of durable retirement.
abstract interface class D1ProductProfileReadPort {
  bool get isActive;
  Future<void> get locallyRetired;
  Future<D1ProductProfileObservation> readForCurrentSession();
}
