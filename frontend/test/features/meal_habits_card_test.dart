import 'dart:convert';

import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/features/journal/widgets/meal_capture_panel.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/local_meal_personalization_store.dart';
import 'package:amina/services/patient_meal_session.dart';
import 'package:drift/drift.dart' show Value;
import 'package:drift/native.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

class _Storage implements LocalMealPreferenceStorage {
  final values = <String, String>{};
  @override
  Future<String?> read(String key) async => values[key];
  @override
  Future<void> write(String key, String value) async { values[key] = value; }
}

double _contrast(Color a, Color b) {
  final x = a.computeLuminance();
  final y = b.computeLuminance();
  return x > y ? (x + .05) / (y + .05) : (y + .05) / (x + .05);
}

void main() {
  for (final lang in ['fr', 'en', 'ar']) {
    for (final dark in [false, true]) {
      testWidgets('large text manual controls and contrast: $lang dark=$dark',
          (tester) async {
        tester.view.physicalSize = const Size(390, 844);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        await tester.pumpWidget(MaterialApp(
          locale: Locale(lang),
          theme: AminaTheme.light,
          darkTheme: AminaTheme.dark,
          themeMode: dark ? ThemeMode.dark : ThemeMode.light,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(context).copyWith(textScaler: const TextScaler.linear(2)),
            child: child!,
          ),
          home: Scaffold(body: SingleChildScrollView(
            padding: const EdgeInsets.all(36),
            child: MealCapturePanel(
              selectedIds: const [], onChanged: (_) {},
              canUsePhotoRecognition: false,
            ),
          )),
        ));
        await tester.pumpAndSettle();
        Finder key(String value) => find.byKey(Key(value));
        void touch(String value) {
          final size = tester.getSize(key(value));
          expect(size.width, greaterThanOrEqualTo(48), reason: value);
          expect(size.height, greaterThanOrEqualTo(48), reason: value);
        }
        final search = key('meal-food-search-label');
        final text = tester.widget<Text>(search);
        expect(text.data, {'fr':'Rechercher','en':'Search','ar':'بحث'}[lang]);
        expect(text.semanticsLabel, isNotEmpty);
        final paragraph = find.descendant(of: search, matching: find.byType(RichText));
        expect(tester.renderObject<RenderParagraph>(paragraph.first).didExceedMaxLines, isFalse);
        touch('meal-food-search');
        touch('meal-category-all');
        touch('meal-photo-button');
        final railText = tester.widget<Text>(key('meal-category-label-all'));
        final railMaterial = tester.widget<Material>(
          find.ancestor(
            of: key('meal-category-all'),
            matching: find.byWidgetPredicate((w) => w is Material && w.shape is StadiumBorder),
          ).first,
        );
        expect(_contrast(railText.style!.color!, railMaterial.color!), greaterThanOrEqualTo(4.5));
        final photo = tester.widget<OutlinedButton>(key('meal-photo-button'));
        expect(_contrast(photo.style!.foregroundColor!.resolve({})!,
          dark ? AminaTheme.darkCard : AminaTheme.cardBg), greaterThanOrEqualTo(4.5));
        await tester.ensureVisible(key('meal-food-search'));
        await tester.enterText(key('meal-food-search'), {'fr':'oeuf','en':'egg','ar':'بيض'}[lang]!);
        await tester.pumpAndSettle();
        expect(key('meal-search-egg'), findsOneWidget);
        expect(tester.renderObject<RenderParagraph>(
          find.descendant(of: search, matching: find.byType(RichText)).first,
        ).didExceedMaxLines, isFalse);
        expect(tester.widget<TextField>(key('meal-food-search')).decoration!.label, isNull);
        expect(find.ancestor(
          of: key('meal-food-search'),
          matching: find.byWidgetPredicate((w) =>
              w is Semantics && w.properties.label == text.semanticsLabel),
        ), findsWidgets);
        touch('meal-favorite-egg');
        touch('meal-food-search-clear');
        expect(tester.widget<IconButton>(key('meal-favorite-egg')).onPressed, isNull);
        await tester.ensureVisible(key('meal-food-search-clear'));
        await tester.tap(key('meal-food-search-clear'));
        await tester.pumpAndSettle();
        expect(tester.widget<TextField>(key('meal-food-search')).controller!.text, isEmpty);
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox.shrink());
      });
    }
    testWidgets('real scoped panel explicit opt-in and lock: $lang', (tester) async {
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final scope = PatientVaultScope.nativeDjango(734);
      final db = AppDatabase.testPatientVault(NativeDatabase.memory(), scope);
      final allowed = ValueNotifier(true);
      final storage = _Storage();
      final session = PatientMealSession(
        scope: scope, admissionChanges: allowed,
        canUseVault: () => allowed.value, storage: storage,
      );
      addTearDown(() async {
        session.dispose();
        allowed.dispose();
        await db.close();
      });
      const foods = ['rice','rice','baghrir','msemen','egg',
        'whole_grain_bread','moroccan_bread','rfissa','harees'];
      for (var i = 0; i < foods.length; i++) {
        final t = DateTime.utc(2026, 11, 15, 8+i);
        await db.into(db.logEntries).insert(LogEntriesCompanion.insert(
          createdAt: t, bloodSugar: 120, clientUuid: 'test-$i',
          loggedAt: Value(t), mealItemsJson: Value(jsonEncode([foods[i]])),
        ));
      }
      var selected = <String>[];
      await tester.pumpWidget(MultiProvider(
        providers: [
          Provider<AppDatabase>.value(value: db),
          ChangeNotifierProvider<PatientMealSession>.value(value: session),
        ],
        child: MaterialApp(
          locale: Locale(lang),
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          home: Scaffold(body: SingleChildScrollView(child: StatefulBuilder(
            builder: (context, setState) => MealCapturePanel(
              selectedIds: selected,
              onChanged: (ids) => setState(() => selected = ids),
              canUsePhotoRecognition: false,
            ),
          ))),
        ),
      ));
      await tester.pumpAndSettle();
      final card = find.byKey(const Key('meal-habits-card'));
      final action = find.byKey(const Key('meal-habits-action'));
      final row = find.byKey(const Key('meal-habitual-rice'));
      expect(card, findsOneWidget);
      expect(row, findsNothing);
      expect(session.current!.hasLocalOptIn, isFalse);
      expect(tester.widget<OutlinedButton>(action).onPressed, isNotNull);
      expect(tester.getSize(action).height, greaterThanOrEqualTo(48));
      await tester.ensureVisible(action);
      await tester.tap(action);
      await tester.pumpAndSettle();
      expect(row, findsOneWidget);
      expect(selected, isEmpty);
      expect(tester.getSize(find.byKey(const Key('meal-habitual-add-rice'))).height,
          greaterThanOrEqualTo(48));
      await tester.ensureVisible(action);
      await tester.tap(action);
      await tester.pumpAndSettle();
      expect(row, findsNothing);
      expect(session.current!.hasLocalOptIn, isFalse);
      await tester.ensureVisible(action);
      await tester.tap(action);
      await tester.pumpAndSettle();
      expect(row, findsOneWidget);
      allowed.value = false;
      await tester.pumpAndSettle();
      expect(card, findsNothing);
      expect(row, findsNothing);
      allowed.value = true;
      await tester.pumpAndSettle();
      expect(card, findsOneWidget);
      expect(row, findsNothing);
      expect(session.current!.hasLocalOptIn, isFalse);
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpAndSettle();
    });
  }
}
