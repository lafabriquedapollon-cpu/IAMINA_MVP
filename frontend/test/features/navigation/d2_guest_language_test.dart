import 'package:amina/features/navigation/d2_guest_entry.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  for (final size in [const Size(390, 844), const Size(768, 1024), const Size(1280, 900)]) {
    for (final initial in ['fr', 'ar']) {
      testWidgets('Guest chooses language without identity: $initial $size', (tester) async {
        tester.view.devicePixelRatio = 1;
        tester.view.physicalSize = size;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        var identityCalls = 0;
        await tester.pumpWidget(MaterialApp(
          locale: Locale(initial),
          supportedLocales: AppLocalizations.supportedLocales,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          home: D2GuestEntry(authenticate: (_, __, ___) async {
            identityCalls++;
            return false;
          }),
        ));
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const ValueKey('d2-guest-nav-3')));
        await tester.pumpAndSettle();
        for (final option in ['ar', 'en', 'fr']) {
          final chip = find.byKey(ValueKey('d2-guest-language:$option'));
          expect(chip, findsOneWidget);
          await tester.tap(chip);
          await tester.pumpAndSettle();
          final section = find.byKey(const Key('d2-guest-section'));
          expect(Localizations.localeOf(tester.element(section)).languageCode, option);
          expect(Directionality.of(tester.element(section)), option == 'ar' ? TextDirection.rtl : TextDirection.ltr);
          expect(tester.widget<Text>(section).data, {'ar': 'الملف الشخصي', 'en': 'Profile', 'fr': 'Profil'}[option]);
          expect(tester.widget<ChoiceChip>(chip).selected, isTrue);
          expect(identityCalls, 0);
          expect(find.byKey(const Key('d2-submit')), findsNothing);
          expect(tester.takeException(), isNull);
        }
        await tester.tap(find.byKey(const ValueKey('d2-guest-nav-0')));
        await tester.pumpAndSettle();
        expect(tester.widget<Text>(find.byKey(const Key('d2-guest-section'))).data, 'Accueil');
        expect(identityCalls, 0);
      });
    }
  }
}
