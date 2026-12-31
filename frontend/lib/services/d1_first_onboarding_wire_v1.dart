import '../features/profile/medical_treatment_declaration_v1.dart';
import 'd1_first_onboarding_profile_contract.dart';

/// Local same-lease wire only. The typed form shape does not prove identity,
/// consent or a genuinely absent profile. That is checked by the private
/// transaction. No owner, key, prior-profile state or authority is encoded.
final class D1FirstOnboardingWireV1 {
  const D1FirstOnboardingWireV1._();
  static const _maxSafe = 9007199254740991;
  static final _operationUuid = RegExp(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
  );

  static void _checkOperationId(String value) {
    if (value.length != 36 || !_operationUuid.hasMatch(value)) {
      throw const FormatException('Invalid profile operation ID');
    }
  }

  static Map<String, Object?> encodeCreate(
    D1FirstOnboardingInput input, {
    required String operationId,
    required DateTime submittedAt,
  }) {
    _checkOperationId(operationId);
    final micros = submittedAt.microsecondsSinceEpoch;
    if (micros < -_maxSafe || micros > _maxSafe) {
      throw const FormatException('Unsafe profile timestamp');
    }
    final declaration = input.touchedTreatmentDeclaration;
    return {
      'kind': 'createFirstUseProfile',
      'id': operationId,
      'record': {
        'state': 'present',
        'version': 1,
        'profile': {
          'preferredLanguage': input.language,
          'updatedAt': {
            'epochMicros': micros.toString(),
            'isUtc': submittedAt.isUtc,
          },
          'diabetesType': input.diabetesType,
          'legacyTreatment': input.legacyTreatment,
          'unitPreference': input.displayUnit.ucumCode,
        },
        'experience': {
          'countryCode': input.countryCode,
          'tone': 'neutral',
        },
        'treatmentDeclaration': declaration == null
            ? null
            : {
                'version': 1,
                'state': d7StateCode(declaration.state),
                'codes': List<String>.unmodifiable(declaration.codes),
              },
      },
    };
  }

  /// The minimal acknowledgement must match exactly this operation.
  /// It never establishes consent, identity or permission.
  static String decodeCommit(Object? value, String expectedOperationId) {
    _checkOperationId(expectedOperationId);
    if (value is! Map<String, Object?> ||
        value.length != 2 ||
        !value.containsKey('operationId') ||
        !value.containsKey('status') ||
        value['operationId'] != expectedOperationId ||
        value['status'] != 'created') {
      throw const FormatException('Unconfirmed profile write');
    }
    return expectedOperationId;
  }
}
