import 'dart:convert';

import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/features/journal/widgets/meal_capture_panel.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/local_meal_personalization_store.dart';
import 'package:amina/services/patient_meal_session.dart';
import 'package:drift/drift.dart' show Value;
import 'package:drift/native.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

class _Storage implements LocalMealPreferenceStorage {
  final values = <String, String>{};
  @override
  Future<String?> read(String key) async => values[key];
  @override
  Future<void> write(String key, String value) async { values[key] = value; }
}

void main() {
  for (final lang in ['fr', 'en', 'ar']) {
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
