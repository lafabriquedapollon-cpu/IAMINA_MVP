import 'dart:async';

import 'package:amina/data/drift/database.dart';
import 'package:amina/features/dashboard/widgets/add_log_sheet.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:drift/drift.dart' show Value;
import 'package:drift/native.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

const uuid = '12345678-1234-4234-9234-123456789abc';
LogEntriesCompanion draft({String id = uuid, double value = 126}) =>
    LogEntriesCompanion.insert(
      createdAt: DateTime.utc(2026, 1, 1, 12, 0, 0, 123),
      bloodSugar: value,
      clientUuid: id,
      loggedAt: Value(DateTime.utc(2026, 1, 1, 11, 59, 0, 789)),
      mealDescription: const Value('synthetic'),
    );

class ControlledDb extends AppDatabase {
  ControlledDb() : super(NativeDatabase.memory());
  int calls = 0;
  bool loseAck = false;
  Completer<void>? hold;
  final attempts = <LogEntriesCompanion>[];
  @override
  Future<void> saveManualLogOnce(LogEntriesCompanion entry) async {
    calls++;
    attempts.add(entry);
    final pending = hold;
    if (pending != null) await pending.future;
    await super.saveManualLogOnce(entry);
    if (loseAck) {
      loseAck = false;
      throw StateError('synthetic lost acknowledgement');
    }
  }
}

Widget harness(AppDatabase db, Locale locale) => MultiProvider(
  providers: [
    Provider<AppDatabase>.value(value: db),
    Provider<PatientProfileData?>.value(value: null),
  ],
  child: MaterialApp(
    locale: locale,
    localizationsDelegates: AppLocalizations.localizationsDelegates,
    supportedLocales: AppLocalizations.supportedLocales,
    home: const Scaffold(body: AddLogSheet()),
  ),
);

void main() {
  test('same UUID and exact snapshot replays without new row or mutation', () async {
    final db = AppDatabase(NativeDatabase.memory());
    addTearDown(db.close);
    final entry = draft();
    await Future.wait([db.saveManualLogOnce(entry), db.saveManualLogOnce(entry)]);
    await db.saveManualLogOnce(entry);
    final rows = await db.select(db.logEntries).get();
    expect(rows, hasLength(1));
    expect(rows.single.clientUuid, uuid);
    expect(rows.single.bloodSugar, 126);
    expect(rows.single.mealDescription, 'synthetic');
    await expectLater(db.saveManualLogOnce(draft(value: 130)), throwsStateError);
    expect(await db.select(db.logEntries).get(), rows);
  });

  test('invalid UUID / nonfinite / nonpositive rejected before persistence', () async {
    final db = AppDatabase(NativeDatabase.memory());
    addTearDown(db.close);
    for (final bad in [draft(id: 'invalid'), draft(value: 0), draft(value: double.nan)]) {
      await expectLater(db.saveManualLogOnce(bad), throwsStateError);
    }
    expect(await db.countLogs(), 0);
  });

  test('distinct explicit drafts retain independent UUIDs', () async {
    final db = AppDatabase(NativeDatabase.memory());
    addTearDown(db.close);
    await db.saveManualLogOnce(draft());
    await db.saveManualLogOnce(draft(id: '12345678-1234-4234-9234-123456789abd'));
    expect(await db.countLogs(), 2);
  });

  for (final locale in [const Locale('fr'), const Locale('ar')]) {
    for (final viewport in [const Size(390, 844), const Size(1280, 900)]) {
      testWidgets('D4-A ${locale.languageCode} ${viewport.width}: double tap, pending back, lost ACK and retry', (tester) async {
        tester.view.physicalSize = viewport;
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final db = ControlledDb();
        addTearDown(db.close);
        db.hold = Completer<void>();
        db.loseAck = true;
        await tester.pumpWidget(harness(db, locale));
        await tester.pumpAndSettle();
        final input = find.byKey(const Key('glucose-input'));
        final save = find.byKey(const Key('save-log-button'));
        await tester.enterText(input, '126');
        await tester.pump();
        final click = tester.widget<FilledButton>(save).onPressed!;
        click();
        click(); // before the next frame disables the button
        await tester.pump();
        expect(db.calls, 1);
        expect(tester.widget<FilledButton>(save).onPressed, isNull);
        expect(find.byKey(const Key('post-save-receipt')), findsNothing);
        await tester.binding.handlePopRoute();
        await tester.pump();
        expect(find.byType(AddLogSheet), findsOneWidget);
        expect(find.byType(AlertDialog), findsNothing);
        db.hold!.complete();
        await tester.pumpAndSettle();
        expect(await db.countLogs(), 1);
        expect(find.byKey(const Key('post-save-receipt')), findsNothing);
        expect(tester.widget<FilledButton>(save).onPressed, isNotNull);
        final notice = find.byKey(const Key('save-log-notice'));
        expect(notice, findsOneWidget);
        expect(find.text(locale.languageCode == 'fr'
            ? 'Enregistrement non confirmé. Réessaie sans modifier la mesure.'
            : 'لم يتم تأكيد الحفظ. أعد المحاولة دون تغيير القياس.'), findsOneWidget);
        expect(find.text(locale.languageCode == 'fr'
            ? 'Réessayer' : 'إعادة المحاولة'), findsOneWidget);
        expect(find.byType(SnackBar), findsNothing);
        expect(save.hitTestable(), findsOneWidget);
        expect(tester.getRect(notice).bottom, lessThan(tester.getRect(save).top));
        await tester.tap(save);
        await tester.pumpAndSettle();
        expect(db.calls, 2);
        expect(identical(db.attempts[0], db.attempts[1]), isTrue);
        expect(await db.countLogs(), 1);
        expect(find.byKey(const Key('post-save-receipt')), findsOneWidget);
        expect(notice, findsNothing);
        expect(tester.takeException(), isNull);
      });
    }
  }
}
