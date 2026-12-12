import 'package:amina/features/journal/widgets/post_save_receipt.dart';
import 'package:amina/features/navigation/main_shell.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/api_client.dart';
import 'package:amina/services/modules_provider.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() async {
    // Use the actual vendored UI fonts instead of Ahem for overflow tests.
    for (final family in ['Inter', 'NotoSansArabic']) {
      final loader = FontLoader(family)
        ..addFont(rootBundle.load('assets/fonts/$family.ttf'));
      await loader.load();
    }
  });
  for (final width in <double>[320, 390]) {
    for (final locale in const [Locale('en'), Locale('fr'), Locale('ar')]) {
      testWidgets('D10 ${locale.languageCode} navigation fits $width and opens journal',
        (tester) async {
      tester.view.physicalSize = Size(width, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final semantics = tester.ensureSemantics();
      try {
        final modules = ModulesProvider(ApiClient(baseUrl: 'http://127.0.0.1:1'));
        addTearDown(modules.dispose);
        final router = GoRouter(
          initialLocation: '/dashboard',
          routes: [
            ShellRoute(
              builder: (_, __, child) => MainShell(child: child),
              routes: [
                for (final path in ['/dashboard', '/journal', '/summary', '/settings'])
                  GoRoute(
                    path: path,
                    builder: (_, __) => Scaffold(body: Text('route:$path')),
                  ),
              ],
            ),
            GoRoute(path: '/ajouter', builder: (_, __) => const SizedBox()),
          ],
        );
        addTearDown(router.dispose);
        await tester.pumpWidget(
          ChangeNotifierProvider<ModulesProvider>.value(
            value: modules,
            child: MaterialApp.router(
              routerConfig: router,
              locale: locale,
              localizationsDelegates: AppLocalizations.localizationsDelegates,
              supportedLocales: AppLocalizations.supportedLocales,
            ),
          ),
        );
        await tester.pumpAndSettle();
        final target = find.byKey(const ValueKey('mobile-nav-/journal'));
        final visibleJournalLabel = switch (locale.languageCode) {
          'fr' => 'Mesures',
          'ar' => 'القياسات',
          _ => 'Readings',
        };
        final label = find.descendant(
          of: target, matching: find.text(visibleJournalLabel),
        );
        expect(label, findsOneWidget);
        expect(tester.renderObject<RenderParagraph>(label).didExceedMaxLines, isFalse);
        final accessibleJournalLabel = locale.languageCode == 'en'
            ? 'Readings, Measurements' : visibleJournalLabel;
        expect(find.bySemanticsLabel(RegExp(accessibleJournalLabel)), findsWidgets);
        expect(Directionality.of(tester.element(target)),
            locale.languageCode == 'ar' ? TextDirection.rtl : TextDirection.ltr);
        for (final route in ['/dashboard', '/journal', '/summary', '/settings']) {
          final destination = find.byKey(ValueKey('mobile-nav-$route'));
          final text = find.descendant(of: destination, matching: find.byType(Text));
          expect(text, findsOneWidget);
          final paragraph = tester.renderObject<RenderParagraph>(text);
          expect(paragraph.didExceedMaxLines, isFalse, reason: route);
          expect(paragraph.text.style?.fontSize, width < 360 ? 10.5 : 11.0);
          expect(tester.getSize(destination).width, greaterThanOrEqualTo(48));
          expect(tester.getSize(destination).height, greaterThanOrEqualTo(48));
        }
        expect(tester.getSize(target).width, greaterThanOrEqualTo(48));
        expect(tester.getSize(target).height, greaterThanOrEqualTo(48));
        await tester.tap(target);
        await tester.pumpAndSettle();
        expect(router.routeInformationProvider.value.uri.path, '/journal');
        expect(tester.takeException(), isNull);
      } finally {
        semantics.dispose();
      }
      });
    }
  }

  for (final locale in const [Locale('fr'), Locale('en'), Locale('ar')]) {
    testWidgets('D10 short receipt centered with fixed actions ${locale.languageCode}',
        (tester) async {
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      var done = 0;
      await tester.pumpWidget(MaterialApp(
        locale: locale,
        theme: ThemeData(fontFamily: 'Inter'),
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        home: Scaffold(body: PostSaveReceipt(
          data: const PostSaveReceiptData(
            glucose: 112, unit: 'mg/dL', timeLabel: '10:30',
          ),
          onViewJournal: () {},
          onAddAnother: () {},
          onDone: () => done++,
        )),
      ));
      await tester.pumpAndSettle();
      final scroll = find.byType(SingleChildScrollView);
      final facts = find.text('112 mg/dL');
      final firstAction = find.byKey(const Key('post-save-view-journal'));
      final lastAction = find.byKey(const Key('post-save-done'));
      expect(scroll, findsOneWidget);
      expect(facts, findsOneWidget);
      final viewport = tester.getRect(scroll);
      final factRect = tester.getRect(facts);
      expect(factRect.top, greaterThan(viewport.top + 100));
      expect(factRect.bottom, lessThan(viewport.bottom));
      expect(tester.getRect(firstAction).top, greaterThanOrEqualTo(viewport.bottom));
      expect(tester.getRect(lastAction).bottom, lessThanOrEqualTo(844));
      expect(tester.takeException(), isNull);
      await tester.tap(lastAction);
      await tester.pumpAndSettle();
      expect(done, 1);
    });
  }

  testWidgets('D10 long receipt remains scrollable on a short viewport',
      (tester) async {
    tester.view.physicalSize = const Size(390, 560);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(MaterialApp(
      locale: const Locale('en'),
      theme: ThemeData(fontFamily: 'Inter'),
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(textScaler: const TextScaler.linear(1.5)),
        child: child!,
      ),
      home: Scaffold(body: PostSaveReceipt(
        data: const PostSaveReceiptData(
          glucose: 112, unit: 'mg/dL', timeLabel: '10:30',
          measurementContextLabel: 'Before meal', mealTypeLabel: 'Lunch',
          insulinUnits: 4, additionalContextLabels: ['Stressed', 'Walking'],
        ),
        onViewJournal: () {},
        onAddAnother: () {},
        onDone: () {},
      )),
    ));
    await tester.pumpAndSettle();
    final info = find.byKey(const Key('d17-receipt-info'));
    await tester.ensureVisible(info);
    await tester.tap(info);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('d17-receipt-help')), findsOneWidget);
    final fact = find.text('Walking');
    await tester.ensureVisible(fact);
    await tester.pumpAndSettle();
    expect(fact.hitTestable(), findsOneWidget);
    expect(find.byKey(const Key('post-save-done')).hitTestable(), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
