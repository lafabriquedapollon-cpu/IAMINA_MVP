import 'package:amina/features/navigation/d2_guest_shell.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

Future<void> tapVisible(WidgetTester tester, Finder target) async {
  expect(target, findsOneWidget);
  await Scrollable.ensureVisible(tester.element(target), alignment: 0.5);
  await tester.pumpAndSettle();
  expect(target.hitTestable(), findsOneWidget);
  await tester.tap(target.hitTestable());
  await tester.pumpAndSettle();
}

void main() {
  for (final locale in ['fr', 'ar', 'en']) {
    for (final size in [const Size(390, 844), const Size(768, 1024), const Size(1280, 900)]) {
      testWidgets('Guest guide: $locale $size', (tester) async {
        tester.view.devicePixelRatio = 1;
        tester.view.physicalSize = size;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final intents = <String>[];
        await tester.pumpWidget(MaterialApp(
          locale: Locale(locale),
          supportedLocales: AppLocalizations.supportedLocales,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          home: D2GuestShell(onRequireIdentity: intents.add, onLocaleChanged: (_) {}),
        ));
        await tester.pumpAndSettle();
        final guide = find.byKey(const Key('d2-guest-guide'));
        final limits = find.byKey(const Key('d2-guest-guide-limits'));
        expect(guide, findsOneWidget);
        expect(limits, findsNothing);
        for (final entry in [
          (D2GuestSection.measurements, '/cgm'),
          (D2GuestSection.reports, '/summary'),
          (D2GuestSection.profile, '/profile'),
        ]) {
          if (limits.evaluate().isEmpty) {
            await tapVisible(tester, guide);
          }
          expect(limits, findsOneWidget);
          final copy = tester.widget<Text>(limits).data!;
          expect(copy, contains({'fr':'ne remplace pas un médecin', 'ar':'لا يحل محل الطبيب', 'en':'does not replace a doctor'}[locale]!));
          expect(Directionality.of(tester.element(limits)), locale == 'ar' ? TextDirection.rtl : TextDirection.ltr);
          final link = find.byKey(ValueKey('d2-guest-guide:${entry.$1.name}'));
          await tapVisible(tester, link);
          expect(find.byKey(ValueKey('d2-guest-action:${entry.$2}')), findsOneWidget);
          expect(guide, findsNothing);
          expect(intents, isEmpty);
          expect(tester.takeException(), isNull);
          await tester.tap(find.byKey(const ValueKey('d2-guest-nav-0')));
          await tester.pumpAndSettle();
          expect(guide, findsOneWidget);
        }
        if (limits.evaluate().isEmpty) {
          await tapVisible(tester, guide);
        }
        await tapVisible(tester, guide);
        expect(limits, findsNothing);
        expect(intents, isEmpty);
        expect(tester.takeException(), isNull);
      });
    }
  }
}
