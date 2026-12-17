import 'package:amina/data/drift/database.dart';
import 'package:amina/features/dashboard/widgets/add_log_sheet.dart';
import 'package:amina/features/journal/add_log_screen.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:drift/native.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

AppDatabase _openDb() => AppDatabase(NativeDatabase.memory());

Widget _providers(AppDatabase db, Widget child) {
  return MultiProvider(
    providers: [
      Provider<AppDatabase>.value(value: db),
      Provider<PatientProfileData?>.value(value: null),
    ],
    child: child,
  );
}

Widget _sheet(AppDatabase db, {bool isPage = false}) {
  return MaterialApp(
    locale: const Locale('fr'),
    localizationsDelegates: AppLocalizations.localizationsDelegates,
    supportedLocales: AppLocalizations.supportedLocales,
    home: Scaffold(
      body: _providers(db, AddLogSheet(isPage: isPage)),
    ),
  );
}

Widget _screen(AppDatabase db) {
  return MaterialApp(
    locale: const Locale('fr'),
    localizationsDelegates: AppLocalizations.localizationsDelegates,
    supportedLocales: AppLocalizations.supportedLocales,
    home: _providers(db, const AddLogScreen()),
  );
}

void _viewport(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

void main() {
  late AppDatabase db;

  setUp(() => db = _openDb());
  tearDown(() async => db.close());

  testWidgets('glucose entry uses restrained frosted surfaces and integrated unit', (
    tester,
  ) async {
    _viewport(tester, const Size(390, 844));
    await tester.pumpWidget(_sheet(db));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('glucose-glass-card')), findsOneWidget);
    expect(find.byKey(const Key('save-log-glass-bar')), findsOneWidget);
    expect(find.byType(BackdropFilter), findsNWidgets(2));

    // Keep the existing surfaces and save-bar effect; only the costly
    // glucose-card backdrop is disabled by this qualified candidate.
    final glucoseFilter = find.ancestor(
      of: find.byKey(const Key('glucose-glass-card')),
      matching: find.byType(BackdropFilter),
    );
    expect(glucoseFilter, findsOneWidget);
    expect(tester.widget<BackdropFilter>(glucoseFilter).enabled, isFalse);
    final enabledFilters = tester.widgetList<BackdropFilter>(
      find.byType(BackdropFilter),
    ).where((filter) => filter.enabled);
    expect(enabledFilters, hasLength(1));

    final ambientBackdrop = tester.widget<DecoratedBox>(
      find.byKey(const Key('add-log-ambient-backdrop')),
    );
    final ambientDecoration = ambientBackdrop.decoration as BoxDecoration;
    expect(ambientDecoration.gradient, isA<LinearGradient>());

    final glucose = tester.widget<TextField>(
      find.byKey(const Key('glucose-input')),
    );
    // D22: direct editing within the semicircle replaces the old numeric
    // input's suffix icon and standalone unit label.
    expect(glucose.decoration?.border, InputBorder.none);
    expect(find.byKey(const Key('glucose-half-dial-unit-toggle')), findsOneWidget);
    expect(find.byKey(const Key('glucose-half-dial-arc')), findsOneWidget);
    expect(find.text('mg/dL'), findsWidgets);
    expect(glucose.style?.fontSize, 39);

    final meal = tester.widget<OutlinedButton>(
      find.byKey(const Key('add-meal-button')),
    );
    expect(meal.style?.minimumSize?.resolve(<WidgetState>{})?.height, 48);
    expect(meal.style?.alignment, Alignment.center);

    expect(find.byKey(const Key('journal-details-button')), findsNothing);
    expect(find.byKey(const Key('journal-details-card')), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('page mode suppresses the legacy internal header', (tester) async {
    _viewport(tester, const Size(390, 844));
    await tester.pumpWidget(_sheet(db, isPage: true));
    await tester.pumpAndSettle();

    expect(find.text('Nouvelle mesure'), findsNothing);
    expect(find.byKey(const Key('glucose-glass-card')), findsOneWidget);
    expect(find.byKey(const Key('glucose-half-dial-unit-toggle')), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('page content stays close beneath the canonical header', (
    tester,
  ) async {
    _viewport(tester, const Size(390, 844));
    await tester.pumpWidget(_screen(db));
    await tester.pumpAndSettle();

    expect(find.text('Nouvelle mesure'), findsOneWidget);
    final subtitle = find.text('Notez simplement ce qui vient de se passer.');
    expect(subtitle, findsOneWidget);

    final subtitleBottom = tester.getBottomLeft(subtitle).dy;
    final glucoseTop = tester
        .getTopLeft(find.byKey(const Key('glucose-glass-card')))
        .dy;
    expect(glucoseTop - subtitleBottom, lessThan(90));
    expect(glucoseTop, lessThan(210));
    expect(tester.takeException(), isNull);
  });

  testWidgets('wide page keeps save action attached to the form', (tester) async {
    _viewport(tester, const Size(768, 1024));
    await tester.pumpWidget(_screen(db));
    await tester.pumpAndSettle();

    final details = find.byKey(const Key('journal-details-card'));
    final save = find.byKey(const Key('save-log-button'));
    expect(details, findsOneWidget);
    expect(save, findsOneWidget);

    await tester.ensureVisible(details);
    await tester.pumpAndSettle();
    expect(tester.getSize(details).height, greaterThan(100));
    expect(tester.takeException(), isNull);
  });

  testWidgets('compact frosted entry stays overflow-free on harsh small screen', (
    tester,
  ) async {
    _viewport(tester, const Size(360, 560));
    await tester.pumpWidget(_sheet(db));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('glucose-input')), findsOneWidget);
    expect(find.byKey(const Key('glucose-half-dial-unit-toggle')), findsOneWidget);
    expect(find.byKey(const Key('save-log-button')), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
