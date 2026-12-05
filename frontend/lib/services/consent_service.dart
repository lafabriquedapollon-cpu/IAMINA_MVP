// ConsentService — local UI gate for externally processed AI features.
// A Drift timestamp alone is never sufficient: it must be paired with current,
// verified notice evidence held in secure storage. Server egress remains the
// authoritative fail-closed boundary.
import 'dart:async';
import 'package:flutter/foundation.dart';
import '../data/drift/database.dart';

class ConsentService extends ChangeNotifier {
  bool? _hasConsent;
  bool _hasVerifiedEvidence;
  bool _profileHasTimestamp = false;
  bool _hasCompletedOnboarding = false;
  bool _withdrawalPending = false;
  bool _disposed = false;
  int _consentRevision = 0;

  /// Monotone within this vault's service, independent of widget rebuilds.
  int get consentRevision => _consentRevision;
  StreamSubscription<PatientProfileData?>? _sub;

  ConsentService({bool hasVerifiedEvidence = false})
    : _hasVerifiedEvidence = hasVerifiedEvidence;

  /// True once the first profile stream event has been processed or seeded.
  bool get isInitialized => _hasConsent != null;

  /// Safe default is false. Both local timestamp and verified evidence required.
  bool get hasConsent =>
      !_disposed && !_withdrawalPending && (_hasConsent ?? false);
  bool get hasWithdrawalPending => _withdrawalPending;

  /// First-use preferences are persisted, not a claim of medical completeness.
  bool get hasCompletedOnboarding => _hasCompletedOnboarding;

  bool _profileCompletesOnboarding(PatientProfileData? profile) {
    // D7: diagnosis and treatment are optional patient declarations. The
    // clinical engine must independently fail closed when they are missing.
    return profile != null;
  }

  void _applyProfile(PatientProfileData? profile) {
    final nextCompletedOnboarding = _profileCompletesOnboarding(profile);
    final onboardingChanged =
        nextCompletedOnboarding != _hasCompletedOnboarding;
    _hasCompletedOnboarding = nextCompletedOnboarding;

    _profileHasTimestamp = profile?.aiConsentGivenAt != null;
    final nextConsent = _profileHasTimestamp && _hasVerifiedEvidence;
    final consentChanged = nextConsent != _hasConsent;
    _hasConsent = nextConsent;
    if (consentChanged) _consentRevision++;

    if (onboardingChanged || consentChanged) {
      notifyListeners();
    }
  }

  /// Attach to local profile changes. Legacy timestamps without secure evidence
  /// remain denied after upgrade.
  void attachStream(Stream<PatientProfileData?> profileStream) {
    _sub?.cancel();
    _sub = profileStream.listen(_applyProfile);
  }

  /// Seed synchronously to avoid a redirect flicker on app start.
  void seedInitialProfile(PatientProfileData? profile) {
    _hasCompletedOnboarding = _profileCompletesOnboarding(profile);
    _profileHasTimestamp = profile?.aiConsentGivenAt != null;
    final nextConsent = _profileHasTimestamp && _hasVerifiedEvidence;
    if (_hasConsent != nextConsent) _consentRevision++;
    _hasConsent = nextConsent;
  }

  /// Called only after server acceptance, exact response verification, secure
  /// evidence persistence and local timestamp persistence all succeeded.
  void markVerifiedConsent() {
    _consentRevision++;
    _hasVerifiedEvidence = true;
    _profileHasTimestamp = true;
    _hasConsent = true;
    _hasDeclinedLocally = false;
    _withdrawalPending = false;
    notifyListeners();
  }

  /// Clear the local gate immediately after withdrawal or evidence invalidation.
  void clearVerifiedConsent() {
    _consentRevision++;
    _hasVerifiedEvidence = false;
    _profileHasTimestamp = false;
    _hasConsent = false;
    notifyListeners();
  }

  /// Immediate session egress stop; persisted owner marker is handled by the
  /// evidence store. This state also makes the retry CTA visible in Profile.
  void markWithdrawalPending() {
    _consentRevision++;
    _withdrawalPending = true;
    _hasVerifiedEvidence = false;
    _hasConsent = false;
    _hasDeclinedLocally = true;
    notifyListeners();
  }

  void markWithdrawalConfirmed() {
    _withdrawalPending = false;
    clearVerifiedConsent();
    _hasDeclinedLocally = true;
    notifyListeners();
  }

  // ── Decline (session-only) ────────────────────────────────────────────────
  bool _hasDeclinedLocally = false;

  bool get hasDeclinedLocally => _hasDeclinedLocally;

  void declineLocally() {
    _hasDeclinedLocally = true;
    notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _consentRevision++;
    _sub?.cancel();
    super.dispose();
  }
}
