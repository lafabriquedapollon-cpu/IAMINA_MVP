import '../core/domain/glucose_quantity_evidence.dart';
import 'country_choices.dart';

/// Minimal local routing state, not an admission or clinical profile.
sealed class D1FirstUseRoutingProfileState {
  const D1FirstUseRoutingProfileState();
}

final class D1FirstUseRoutingUnavailable extends D1FirstUseRoutingProfileState {
  const D1FirstUseRoutingUnavailable._();
}

final class D1FirstUseRoutingAbsent extends D1FirstUseRoutingProfileState {
  const D1FirstUseRoutingAbsent._();
}

final class D1FirstUseRoutingPresent extends D1FirstUseRoutingProfileState {
  const D1FirstUseRoutingPresent._({
    required this.preferredLanguage,
    required this.countryCode,
    required this.displayUnit,
  });

  final String preferredLanguage;
  final String countryCode;
  // Display preference only, never evidence for a source measurement unit.
  final GlucoseSourceUnit displayUnit;
}

/// State of a local observation only. No value is an AI processing grant.
enum D1FirstUseNoticeState {
  unavailable, unobserved, absent, withdrawalPending, observed,
}

final class D1FirstUseRoutingObservation {
  const D1FirstUseRoutingObservation._(this.profile, this.noticeState);

  final D1FirstUseRoutingProfileState profile;
  final D1FirstUseNoticeState noticeState;

  /// Validate a local same-lease result. Shape validation cannot establish
  /// identity, profile absence, consent or a durable commit. Failed reads
  /// must refuse/retire and must never be converted to an absent profile.
  static D1FirstUseRoutingObservation decode(Object? value) {
    if (value is! Map<String, Object?> ||
        value.length != 2 ||
        !value.containsKey('profile') ||
        !value.containsKey('noticeState')) {
      throw const FormatException('Invalid first-use routing observation');
    }
    final p = value['profile'];
    final notice = switch (value['noticeState']) {
      'unavailable' => D1FirstUseNoticeState.unavailable,
      'unobserved' => D1FirstUseNoticeState.unobserved,
      'absent' => D1FirstUseNoticeState.absent,
      'withdrawalPending' => D1FirstUseNoticeState.withdrawalPending,
      'observed' => D1FirstUseNoticeState.observed,
      _ => throw const FormatException('Invalid local notice state'),
    };
    if (p is! Map<String, Object?> || !p.containsKey('state')) {
      throw const FormatException('Invalid first-use profile state');
    }
    if (p.length == 1 && p['state'] == 'unavailable' &&
        notice == D1FirstUseNoticeState.unavailable) {
      return D1FirstUseRoutingObservation._(
        const D1FirstUseRoutingUnavailable._(), notice,
      );
    }
    if (notice == D1FirstUseNoticeState.unavailable) {
      throw const FormatException('Unavailable routing observation');
    }
    if (p.length == 1 && p['state'] == 'absent') {
      return D1FirstUseRoutingObservation._(
        const D1FirstUseRoutingAbsent._(), notice,
      );
    }
    final language = p['preferredLanguage'];
    final country = p['countryCode'];
    final unit = p['recordedDisplayUnit'];
    final displayUnit = unit is String
        ? GlucoseSourceUnit.fromExplicitUcumCode(unit)
        : null;
    const languages = {'fr', 'en', 'ar'};
    if (p.length != 4 || p['state'] != 'present' ||
        language is! String || !languages.contains(language) ||
        country is! String || countryByCode(country)?.code != country ||
        displayUnit == null) {
      throw const FormatException('Invalid first-use routing profile');
    }
    return D1FirstUseRoutingObservation._(
      D1FirstUseRoutingPresent._(
        preferredLanguage: language,
        countryCode: country,
        displayUnit: displayUnit,
      ),
      notice,
    );
  }
}

/// Optional capability only on the already-admitted product lease.
abstract interface class D1FirstUseRoutingDurableLease {
  Future<D1FirstUseRoutingObservation> readFirstUseRoutingObservation();
}

/// Current-session read, no owner argument or route authority.
abstract interface class D1FirstUseRoutingReadPort {
  bool get isActive;
  Future<void> get locallyRetired;
  Future<D1FirstUseRoutingObservation> readFirstUseRoutingObservation();
}
