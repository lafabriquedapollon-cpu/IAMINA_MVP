import 'dart:async';
import 'dart:convert';

import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/data/models/ai_models.dart';
import 'package:amina/features/dashboard/widgets/add_log_sheet.dart';
import 'package:amina/services/api_client.dart';
import 'package:amina/services/auth_service.dart';
import 'package:amina/services/consent_service.dart';
import 'package:amina/features/journal/widgets/meal_capture_panel.dart';
import 'package:amina/features/journal/widgets/meal_habits_card.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/local_meal_personalization_store.dart';
import 'package:amina/services/meal_habits_controller.dart';
import 'package:amina/services/patient_meal_session.dart';
import 'package:drift/drift.dart' show Value;
import 'package:drift/native.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';
import 'package:mocktail/mocktail.dart';

class _Auth extends Mock implements AuthService {}

class _Storage implements LocalMealPreferenceStorage {
  final values = <String, String>{};
  Completer<void>? readGate;
  int heldReads = 0;
  @override
  Future<String?> read(String key) async {
    final gate = readGate;
    if (key.startsWith('iamina.local_meal_habits.revocation.v1.') && gate != null) {
      heldReads++;
      await gate.future;
    }
    return values[key];
  }

  @override
  Future<void> write(String key, String value) async { values[key] = value; }
}

Finder key(String value) => find.byKey(Key(value));

String? focusedMealKey() {
  final context = FocusManager.instance.primaryFocus?.context;
  if (context == null) return null;
  String? result;
  bool inspect(Element e) {
    final k = e.widget.key;
    if (k is ValueKey<String> && k.value.startsWith('meal-')) {
      result = k.value;
      return false;
    }
    return true;
  }
  if (context is Element && !inspect(context)) return result;
  context.visitAncestorElements(inspect);
  return result;
}

void main() {
  late AppDatabase db;
  late PatientMealSession session;
  late ValueNotifier<bool> admitted;
  late ValueNotifier<bool> photoAllowed;
  late ConsentService photoConsent;
  late _Storage storage;
  late List<String> selected;
  late Completer<MealAnalysisResult?> response;
  late int photoCalls;
  late bool responseDelivered;
  final scope = PatientVaultScope.nativeDjango(734);
  const proposal = MealAnalysisResult(
    foods: <String>['pain complet', 'œuf'], confidence: 'high', fallback: false,
  );

  setUp(() async {
    db = AppDatabase.testPatientVault(NativeDatabase.memory(), scope);
    admitted = ValueNotifier(true);
    photoAllowed = ValueNotifier(true);
    photoConsent = ConsentService()..markVerifiedConsent();
    photoAllowed.addListener(() {
      if (photoAllowed.value) {
        photoConsent.markVerifiedConsent();
      } else {
        photoConsent.clearVerifiedConsent();
      }
    });
    storage = _Storage();
    session = PatientMealSession(
      scope: scope, admissionChanges: admitted,
      canUseVault: () => admitted.value, storage: storage,
    );
    selected = [];
    photoCalls = 0;
    const foods = ['rice','rice','baghrir','msemen','egg',
      'whole_grain_bread','moroccan_bread','rfissa','harees'];
    for (var i = 0; i < foods.length; i++) {
      final t = DateTime.utc(2026, 11, 15, 8+i);
      await db.into(db.logEntries).insert(LogEntriesCompanion.insert(
        createdAt: t, bloodSugar: 120, clientUuid: 'b2-risk-$i',
        loggedAt: Value(t), mealItemsJson: Value(jsonEncode([foods[i]])),
      ));
    }
  });

  tearDown(() async {
    session.dispose();
    admitted.dispose();
    photoAllowed.dispose();
    photoConsent.dispose();
    await db.close();
  });

  Future<void> mount(WidgetTester tester) async {
    // Bind the deferred response to the testWidgets FakeAsync zone, not setUp.
    response = Completer<MealAnalysisResult?>();
    responseDelivered = false;
    unawaited(response.future.then<void>((_) { responseDelivered = true; }));
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    tester.view.physicalSize = const Size(390,844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(MultiProvider(
      providers: [
        Provider<AppDatabase>.value(value: db),
        ChangeNotifierProvider<PatientMealSession>.value(value: session),
        ChangeNotifierProvider<ConsentService>.value(value: photoConsent),
      ],
      child: MaterialApp(
        locale: const Locale('fr'),
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        home: Scaffold(body: SingleChildScrollView(
          child: ValueListenableBuilder<bool>(
            valueListenable: photoAllowed,
            builder: (context, allowed, _) => StatefulBuilder(
              builder: (context, setState) => MealCapturePanel(
                selectedIds: selected,
                onChanged: (ids) => setState(() => selected = ids),
                canUsePhotoRecognition: allowed,
                photoRecognition: () { photoCalls++; return response.future; },
              ),
            ),
          ),
        )),
      ),
    ));
    await tester.pumpAndSettle();
  }

  Future<void> disposePanel(WidgetTester tester) async {
    if (storage.readGate case final gate?) {
      if (!gate.isCompleted) gate.complete();
      storage.readGate = null;
    }
    if (!response.isCompleted) response.complete(null);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpAndSettle();
  }

  // Wait for photo-specific completion, not global animation quiescence.
  Future<void> finishPhoto(WidgetTester tester) async {
    final button = key('meal-photo-button');
    final spinner = find.descendant(
      of: button, matching: find.byType(CircularProgressIndicator),
    );
    for (var frame = 0; frame < 40; frame++) {
      await tester.pump(const Duration(milliseconds: 25));
      if (responseDelivered && button.evaluate().length == 1 &&
          tester.widget<OutlinedButton>(button).onPressed != null &&
          spinner.evaluate().isEmpty) {
        await tester.pump(const Duration(milliseconds: 25));
        expect(responseDelivered, isTrue, reason: 'B2_PHOTO_DELIVERED');
        expect(spinner, findsNothing);
        expect(tester.widget<OutlinedButton>(button).onPressed, isNotNull);
        return;
      }
    }
    expect(responseDelivered, isTrue, reason: 'B2_PHOTO_FIXTURE_DELIVERY');
    fail('B2_PHOTO_COMPLETION: photo control remained busy or unavailable');
  }

  Future<void> startPhoto(WidgetTester tester) async {
    await tester.ensureVisible(key('meal-photo-button'));
    await tester.tap(key('meal-photo-button'));
    // Spinner is intentionally running; pumpAndSettle would be invalid.
    await tester.pump();
    expect(photoCalls, 1);
    expect(tester.widget<OutlinedButton>(key('meal-photo-button')).onPressed,
        isNull, reason: 'B2_PHOTO_STARTED');
    expect(response.isCompleted, isFalse);
    expect(responseDelivered, isFalse);
    expect(selected, isEmpty);
  }

  for (final mode in ['permission withdrawn','vault locked','lock then new admission']) {
    testWidgets('late photo result denied after $mode', (tester) async {
      await mount(tester);
      try {
        final before = session.current;
        expect(before, isNotNull);
        await startPhoto(tester);
        if (mode == 'permission withdrawn') {
          photoAllowed.value = false;
        } else {
          admitted.value = false;
        }
        await tester.pump();
        if (mode == 'lock then new admission') {
          admitted.value = true;
          await tester.pump();
          expect(session.current, isNotNull);
          expect(identical(session.current, before), isFalse);
        }
        response.complete(proposal);
        await finishPhoto(tester);
        // A late suggestion must not be exposed or selectable. Failure is a
        // real product-panel finding, not an expected-failure waiver.
        expect(selected, isEmpty);
        expect(key('meal-photo-proposal'), findsNothing,
            reason: 'B2_PHOTO_LATE_RESULT $mode');
        expect(key('meal-photo-confirm'), findsNothing);
      } finally {
        await disposePanel(tester);
      }
    });
  }

  testWidgets('late photo result denied after permission withdrawn and restored',
      (tester) async {
    await mount(tester);
    try {
      await startPhoto(tester);
      photoAllowed.value = false;
      await tester.pump();
      photoAllowed.value = true;
      await tester.pump();
      response.complete(proposal);
      await finishPhoto(tester);
      expect(selected, isEmpty);
      expect(key('meal-photo-proposal'), findsNothing,
          reason: 'B2_PHOTO_REGRANT_STALE');
      expect(key('meal-photo-confirm'), findsNothing);
    } finally {
      await disposePanel(tester);
    }
  });

  testWidgets('coalesced photo permission withdrawal and regrant discards old result',
      (tester) async {
    await mount(tester);
    try {
      await startPhoto(tester);
      photoAllowed.value = false;
      photoAllowed.value = true;
      // Both source transitions happen before a widget rebuild.
      await tester.pump();
      response.complete(proposal);
      await finishPhoto(tester);
      expect(selected, isEmpty);
      expect(key('meal-photo-proposal'), findsNothing,
          reason: 'B2B2_COALESCED_PERMISSION');
      expect(key('meal-photo-confirm'), findsNothing);
    } finally {
      await disposePanel(tester);
    }
  });

  testWidgets('source revocation before rebuild blocks stale confirmation',
      (tester) async {
    await mount(tester);
    try {
      await startPhoto(tester);
      response.complete(proposal);
      await finishPhoto(tester);
      expect(key('meal-photo-proposal'), findsOneWidget);
      final candidate = key('meal-photo-candidate-whole_grain_bread');
      await tester.ensureVisible(candidate);
      await tester.tap(candidate);
      await tester.pump();
      final confirm = tester.widget<FilledButton>(key('meal-photo-confirm')).onPressed;
      expect(confirm, isNotNull);
      expect(selected, isEmpty);
      photoConsent.markWithdrawalPending();
      photoConsent.markVerifiedConsent();
      // Invoke the previously rendered callback before any new frame.
      confirm!();
      expect(selected, isEmpty, reason: 'B2B2_STALE_CONFIRM_CALLBACK');
      await tester.pump();
      expect(key('meal-photo-proposal'), findsNothing);
    } finally {
      await disposePanel(tester);
    }
  });

  group('B2B2 real AddLog consent propagation', () {
    late PatientProfileData legacyProfile;
    setUp(() async {
      final profileDb = AppDatabase(NativeDatabase.memory());
      try {
        await profileDb.into(profileDb.patientProfiles).insert(
          PatientProfilesCompanion.insert(
            userId: const Value(734),
            preferredLanguage: const Value('fr'),
            updatedAt: DateTime.utc(2026, 11, 15),
            aiConsentGivenAt: Value(DateTime.utc(2026, 11, 15)),
          ),
        );
        legacyProfile = await profileDb.select(profileDb.patientProfiles).getSingle();
      } finally {
        await profileDb.close();
      }
    });

    for (final pending in [false, true]) {
      testWidgets('real AddLog denies timestamp-only or pending consent: $pending',
          (tester) async {
        final consent = ConsentService(hasVerifiedEvidence: pending)
          ..seedInitialProfile(legacyProfile);
        tester.view.physicalSize = const Size(390, 844);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        try {
          await tester.pumpWidget(MultiProvider(
            providers: [
              Provider<AppDatabase>.value(value: db),
              Provider<PatientProfileData?>.value(value: legacyProfile),
              ChangeNotifierProvider<PatientMealSession>.value(value: session),
              ChangeNotifierProvider<ConsentService>.value(value: consent),
            ],
            child: const MaterialApp(
              locale: Locale('fr'),
              localizationsDelegates: AppLocalizations.localizationsDelegates,
              supportedLocales: AppLocalizations.supportedLocales,
              home: Scaffold(body: AddLogSheet(focus: AddLogFocus.meal)),
            ),
          ));
          await tester.pumpAndSettle();
          final panel = find.byType(MealCapturePanel);
          expect(panel, findsOneWidget);
          expect(legacyProfile.aiConsentGivenAt, isNotNull);
          if (pending) {
            expect(consent.hasConsent, isTrue);
            expect(tester.widget<MealCapturePanel>(panel).canUsePhotoRecognition,
                isTrue, reason: 'B2B2_VERIFIED_POSITIVE_CONTROL');
            consent.markWithdrawalPending();
            await tester.pump();
          }
          expect(consent.hasConsent, isFalse);
          expect(tester.widget<MealCapturePanel>(panel).canUsePhotoRecognition,
              isFalse, reason: pending ? 'B2B2_PENDING_GATE' : 'B2B2_TIMESTAMP_GATE');
          expect(key('meal-food-search'), findsOneWidget);
        } finally {
          await tester.pumpWidget(const SizedBox.shrink());
          await tester.pumpAndSettle();
          consent.dispose();
        }
      });
    }
  });

  test('B2B2 default photo transport denied before credential lookup', () async {
    final auth = _Auth();
    final api = ApiClient(
      baseUrl: 'http://127.0.0.1:9',
      authService: auth,
    );
    expect(api.canSyncClinicalData, isFalse);
    expect(
      () => requirePilotClinicalTransport(
        Uri.parse('/api/v1/ai/analyze-meal-image'),
        () => api.canSyncClinicalData,
      ),
      throwsStateError,
    );
    expect(await api.analyzeMealImage(Uint8List.fromList([1, 2, 3])), isNull);
    verifyNever(() => auth.getIdToken());
  });

  testWidgets('withdrawal clears already displayed unconfirmed photo proposal', (tester) async {
    await mount(tester);
    try {
      await startPhoto(tester);
      response.complete(proposal);
      await finishPhoto(tester);
      expect(key('meal-photo-proposal'), findsOneWidget);
      expect(selected, isEmpty);
      photoAllowed.value = false;
      // Consent is a synchronous widget input; flush its rebuild explicitly.
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(key('meal-photo-proposal'), findsNothing,
          reason: 'B2_PHOTO_STALE_PROPOSAL');
      expect(selected, isEmpty);
    } finally {
      await disposePanel(tester);
    }
  });

  testWidgets('keyboard focus survives mandatory hidden-row revalidation safely', (tester) async {
    await mount(tester);
    try {
      final action = key('meal-habits-action');
      final add = key('meal-habitual-add-rice');
      await tester.ensureVisible(action);
      await tester.tap(action);
      await tester.pumpAndSettle();
      final controller = tester.widget<MealHabitsCard>(
        find.byType(MealHabitsCard),
      ).controller;
      expect(controller.phase, MealHabitsPhase.on);
      expect(add, findsOneWidget);
      await tester.ensureVisible(add);
      // Start at the action and use actual Tab traversal. No direct
      // FocusNode.requestFocus or controller command used.
      for (var i = 0; i < 40 && focusedMealKey() != 'meal-habitual-add-rice'; i++) {
        await tester.sendKeyEvent(LogicalKeyboardKey.tab);
        await tester.pump(const Duration(milliseconds: 10));
      }
      expect(focusedMealKey(), 'meal-habitual-add-rice', reason: 'B2_TAB_REACHABILITY');
      expect(selected, isEmpty);
      storage.readGate = Completer<void>();
      await tester.pump(const Duration(seconds: 2));
      await tester.pump();
      expect(storage.heldReads, greaterThan(0));
      expect(controller.phase, MealHabitsPhase.checking);
      expect(add, findsNothing);
      expect(controller.items, isEmpty);
      // While derived rows are absent, the safe persistent action must be
      // keyboard reachable without losing focus to the surrounding route.
      final during = focusedMealKey();
      expect(during, 'meal-habits-action', reason: 'B2_FOCUS_REVALIDATION');
      storage.readGate!.complete();
      storage.readGate = null;
      await tester.pumpAndSettle();
      expect(controller.phase, MealHabitsPhase.on);
      expect(selected, isEmpty);
      expect(focusedMealKey(), anyOf('meal-habits-action','meal-habitual-add-rice'));
    } finally {
      await disposePanel(tester);
    }
  });
}
