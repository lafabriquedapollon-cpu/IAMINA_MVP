import 'dart:async';
import 'package:amina/features/profile/d3_profile_preferences_tile.dart';
import 'package:amina/services/d3_preferences_access.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

Map<String, dynamic> envelope(String locale) => {
  'global_receipt_id': 7,
  'features': [
    for (final f in ['photo', 'companion', 'habits'])
      {'feature': f, 'intent_enabled': false, 'revision': 0,
       'activation_available': false, 'external_ai_authorized': false},
  ],
  'notices': {
    for (final f in ['photo', 'companion', 'habits'])
      f: {'locale': locale, 'version': 'd3-candidate-1',
        'hash': List.filled(64, 'a').join(), 'text': 'Notice $f'},
  },
};

void main() {
  testWidgets('profile route is disabled outside admission and opens three preferences when admitted', (tester) async {
    final admitted = ValueNotifier(false);
    var reads = 0;
    final access = D3PreferencesAccess(
      admissionChanges: admitted, canUse: () => admitted.value,
      read: (locale) async { reads++; return envelope(locale); },
      write: (_, __) async { fail('no write requested'); },
    );
    await tester.pumpWidget(MaterialApp(
      locale: const Locale('fr'), supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      home: Scaffold(body: D3ProfilePreferencesTile(access: access)),
    ));
    final tile = find.byKey(const Key('d3-profile-preferences'));
    expect(tester.widget<ListTile>(tile).enabled, false);
    await tester.tap(tile);
    await tester.pumpAndSettle();
    expect(reads, 0);
    admitted.value = true;
    await tester.pumpAndSettle();
    await tester.tap(tile);
    await tester.pumpAndSettle();
    expect(reads, 1);
    expect(find.byType(SwitchListTile), findsNWidgets(3));
    admitted.value = false;
    await tester.pumpAndSettle();
    expect(find.byType(SwitchListTile), findsNothing);
    expect(find.byKey(const Key('d3-unknown')), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    access.dispose();
    admitted.dispose();
  });

  test('late response cannot cross a lock/unlock transition; retired access cannot dispatch', () async {
    final admitted = ValueNotifier(true);
    final pending = Completer<Map<String, dynamic>>();
    var writes = 0;
    final access = D3PreferencesAccess(
      admissionChanges: admitted, canUse: () => admitted.value,
      read: (_) => pending.future,
      write: (_, __) async { writes++; },
    );
    final read = access.read('fr');
    final rejected = expectLater(read, throwsStateError);
    admitted.value = false;
    admitted.value = true;
    pending.complete(envelope('fr'));
    await rejected;
    access.retire();
    await expectLater(access.write('photo', {}), throwsStateError);
    expect(writes, 0);
    access.dispose();
    admitted.dispose();
  });
}
