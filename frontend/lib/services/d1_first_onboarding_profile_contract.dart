import '../core/domain/glucose_quantity_evidence.dart';
import '../features/profile/medical_treatment_declaration_v1.dart';
import 'country_choices.dart';
import 'd1_product_profile_observation.dart';

/// Shape validation of the existing first-use UI input, not proof that the
/// caller completed onboarding or was admitted to a patient vault.
final class D1FirstOnboardingInput {
  D1FirstOnboardingInput._({
    required this.language,
    required this.countryCode,
    required this.diabetesType,
    required this.legacyTreatment,
    required this.displayUnit,
    required this.touchedTreatmentDeclaration,
  });

  factory D1FirstOnboardingInput.fromForm({
    required bool preferencesOnly,
    required String? language,
    required String? countryCode,
    required bool countryStillSuggestedByIp,
    required String? diabetesType,
    required String? legacyTreatment,
    required String? unit,
    required D7TreatmentDeclaration? touchedTreatmentDeclaration,
  }) {
    // Exact first-use choices: never complete from UI defaults, IP or a
    // previous account. The country confirmation is UX state, not authority.
    const languages = {'fr', 'en', 'ar'};
    const diabetesChoices = {'type1', 'type2', 'gestational', 'pre', 'other', 'unknown'};
    final displayUnit = GlucoseSourceUnit.fromExplicitUcumCode(unit);
    if (preferencesOnly ||
        language == null ||
        !languages.contains(language) ||
        countryCode == null ||
        countryByCode(countryCode)?.code != countryCode ||
        countryStillSuggestedByIp ||
        displayUnit == null) {
      throw const FormatException('Incomplete first-use profile input');
    }
    // Full onboarding can explicitly leave diagnosis unanswered; 'unknown'
    // remains a distinct self-reported choice, never inferred as a diagnosis.
    if (diabetesType != null && !diabetesChoices.contains(diabetesType)) {
      throw const FormatException('Unsupported first-use diabetes choice');
    }
    // _treatment is an optional legacy scalar; the full first-use screen
    // never sets it from D7 multiselect. A legacy/profile-only value is not
    // admissible as new first-use input.
    if (legacyTreatment != null) {
      throw const FormatException('Legacy treatment is not first-use input');
    }
    return D1FirstOnboardingInput._(
      language: language,
      countryCode: countryCode,
      diabetesType: diabetesType,
      legacyTreatment: legacyTreatment,
      displayUnit: displayUnit,
      touchedTreatmentDeclaration: touchedTreatmentDeclaration,
    );
  }

  final String language;
  final String countryCode;
  final String? diabetesType;
  final String? legacyTreatment;
  final GlucoseSourceUnit displayUnit;
  // Null means untouched, not an explicit 'none' or 'not answered'.
  final D7TreatmentDeclaration? touchedTreatmentDeclaration;
}

/// Fields explicitly written by Onboarding._finish, not a complete clinical
/// profile. No target defaults, consent timestamp, user ID or inferred data.
final class D1FirstOnboardingProfileRecord {
  const D1FirstOnboardingProfileRecord._({
    required this.preferredLanguage,
    required this.updatedAt,
    required this.diabetesType,
    required this.legacyTreatment,
    required this.unitPreference,
  });

  final String preferredLanguage;
  final DateTime updatedAt;
  final String? diabetesType;
  final String? legacyTreatment;
  final String unitPreference;
}

/// Proposed write data. Country/tone are the existing experience preference,
/// and D7 declaration is the existing distinct patient declaration. The plan
/// does not read, replace, create or authorize consent evidence.
final class D1FirstOnboardingWritePlan {
  const D1FirstOnboardingWritePlan._({
    required this.profile,
    required this.countryCode,
    required this.treatmentDeclaration,
  });

  final D1FirstOnboardingProfileRecord profile;
  final String countryCode;
  String get experienceTone => 'neutral';
  final D7TreatmentDeclaration? treatmentDeclaration;
}

/// Pure creation-only reducer. A validated shape is not authority: the
/// real producer must establish same-owner absence within its transaction.
/// V1/V2 profile observation 'unavailable' is NOT evidence of absence.
D1FirstOnboardingWritePlan prepareD1FirstOnboardingWrite({
  required D1ProductProfileReadResult priorProfile,
  required D1FirstOnboardingInput input,
  required DateTime submittedAt,
}) {
  if (priorProfile is! D1ProductProfileAbsent) {
    throw StateError('First-use profile absence not established');
  }
  return D1FirstOnboardingWritePlan._(
    profile: D1FirstOnboardingProfileRecord._(
      preferredLanguage: input.language,
      updatedAt: submittedAt,
      diabetesType: input.diabetesType,
      legacyTreatment: input.legacyTreatment,
      unitPreference: input.displayUnit.ucumCode,
    ),
    countryCode: input.countryCode,
    treatmentDeclaration: input.touchedTreatmentDeclaration,
  );
}

/// Optional product adapter on this already-admitted durable lease only.
/// Its returned operation ID acknowledges the committed profile write,
/// not consent, identity, or permission. The same lease must verify real
/// current/absence inside the transaction and refuse uncertain outcomes.
abstract interface class D1FirstOnboardingDurableLease {
  Future<String> createFirstUseProfile(
    D1FirstOnboardingInput input, {
    required String operationId,
  });
}

/// Owner-scoped product boundary; onboarding host is not connected here.
/// No owner, key, role,
/// receipt, consent, or authority argument. Only the real _finish producer
/// may submit the genuine confirmed input under its existing admitted lease.
/// The actual product producer must check authentic provenance and lifecycle,
/// re-establish absence and commit atomically under the durable fence/CAS.
/// No auto-migration or overwrite. Completion means durable committed
/// profile write only; uncertain commit/retirement must refuse and not retry.
/// Consent remains the original separate verified producer and egress guard.
abstract interface class D1FirstOnboardingWritePort {
  bool get isActive;
  Future<void> get locallyRetired;
  Future<void> createProfileFromOnboarding(
    D1FirstOnboardingInput input, {
    required String operationId,
  });
}
