import 'package:amina/features/navigation/d2_guest_shell.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  for (final lang in ['fr', 'ar']) {
    for (final width in [390.0, 768.0, 1280.0]) {
      testWidgets('Guest visual contract $lang $width', (tester) async {
        tester.view.devicePixelRatio = 1;
        tester.view.physicalSize = Size(width, 844);
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final intents = <String>[];
        await tester.pumpWidget(MaterialApp(
          locale: Locale(lang),
          supportedLocales: AppLocalizations.supportedLocales,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          home: D2GuestShell(onRequireIdentity: intents.add),
        ));
        await tester.pumpAndSettle();
        final brand = tester.widget<Image>(find.byKey(const Key('d2-guest-brand')));
        expect((brand.image as AssetImage).assetName,
            'assets/images/iamina_logo_horizontal.png');
        expect(find.byKey(const Key('d2-guest-hero')), findsOneWidget);
        expect(find.text(lang == 'fr' ? 'Aucune donnée personnelle affichée.'
            : 'لا تُعرض أي بيانات شخصية.'), findsOneWidget);
        final add = find.byKey(const ValueKey('d2-guest-action:/ajouter'));
        expect(tester.getSize(add).height, greaterThanOrEqualTo(48));
        expect(find.byKey(const ValueKey('d2-guest-action:/companion')), findsOneWidget);
        expect(intents, isEmpty);
        await tester.tap(add);
        expect(intents, ['/ajouter']);
        expect(tester.takeException(), isNull);
      });
    }
  }
}
