import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

String _read(String path) => File(path).readAsStringSync();

String _readProfileLibrary() => [
  _read('lib/features/profile/profile_screen.dart'),
  _read('lib/features/profile/profile_screen_presentation.dart'),
].join('\n');

void main() {
  test(
    'profile uses progressive thematic sections with truthful medical summary',
    () {
      final source = _readProfileLibrary();
      expect(source, contains("ValueKey('profile-medical-section')"));
      expect(source, contains("ValueKey('profile-iamina-section')"));
      expect(source, contains("ValueKey('profile-data-section')"));
      expect(source, contains("ValueKey('profile-account-section')"));
      expect(source, contains('ExpansionTile('));
      expect(source, contains('maintainState: true'));
      expect(source, contains('subtitle: _medicalSummary(l10n)'));
      expect(source, isNot(contains('_ProfileCompletionHeader')));
    },
  );

  test(
    'D7 app preferences are reachable and all six settings sections start collapsed',
    () {
      final source = _readProfileLibrary();
      final medical = source.indexOf('Widget _buildMedicalSection');
      final account = source.indexOf('Widget _buildAccountSection');
      final section = source.indexOf('Widget _buildProfileSection');
      expect(medical, greaterThan(0));
      expect(account, greaterThan(medical));
      expect(section, greaterThan(account));
      final medicalBlock = source.substring(medical, account);
      expect(medicalBlock, contains('initiallyExpanded: false'));
      expect(
        source,
        contains("key: const ValueKey('profile-iamina-section')"),
      );
      // D7 browser AFTER requires all six headers initially collapsed.
      for (final name in ['medical', 'iamina', 'data', 'privacy',
        'notifications', 'account']) {
        final start = source.indexOf("key: const ValueKey('profile-$name-section')");
        expect(start, greaterThanOrEqualTo(0), reason: name);
        final end = source.indexOf('children:', start);
        expect(end, greaterThan(start));
        expect(source.substring(start, end),
            contains('initiallyExpanded: false'), reason: name);
      }
      expect(source, contains("context.push('/preferences')"));
      expect(source, contains('_hasPersistedProfile'));
      expect(source, contains('profileMedicalSectionHint'));
      expect(source, contains('if (!_hasPersistedProfile)'));
      expect(medicalBlock, contains('saveProfile'));
    },
  );

  test('sensitive actions stay grouped in a distinct account section', () {
    final source = _readProfileLibrary();
    final account = source.indexOf('Widget _buildAccountSection');
    final generic = source.indexOf('Widget _buildProfileSection');
    final block = source.substring(account, generic);
    expect(block, contains('dangerZone'));
    expect(block, contains('_confirmSignOut'));
    expect(block, isNot(contains('_confirmWithdrawConsent')));
    final privacyStart = source.indexOf('Widget _buildPrivacySection');
    final privacyEnd = source.indexOf('Widget _buildNotificationsSection');
    expect(privacyStart, greaterThanOrEqualTo(0));
    expect(privacyEnd, greaterThan(privacyStart));
    final privacy = source.substring(privacyStart, privacyEnd);
    expect(privacy, contains("ValueKey('profile-privacy-section')"));
    expect(privacy, contains('_confirmWithdrawConsent(l10n)'));
    expect(privacy, contains('consent.hasWithdrawalPending'));
    expect(privacy, contains('Size.fromHeight(48)'));
    expect(block, contains('Size.fromHeight(48)'));
  });

  test('FR EN AR own all progressive-profile section labels', () {
    for (final locale in <String>['fr', 'en', 'ar']) {
      final arb = _read('lib/l10n/app_$locale.arb');
      for (final key in <String>[
        'profileMedicalSection',
        'profileMedicalSectionHint',
        'profileIaminaSection',
        'profileIaminaSectionHint',
        'profileAccountSection',
        'profileAccountSectionHint',
      ]) {
        expect(arb, contains('"$key"'));
      }
    }
  });
}
