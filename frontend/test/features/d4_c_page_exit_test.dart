import 'dart:async';

import 'package:amina/data/drift/database.dart';
import 'package:amina/features/journal/add_log_screen.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:drift/native.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

class HeldDb extends AppDatabase {
  HeldDb() : super(NativeDatabase.memory());
  final hold = Completer<void>();
  int calls = 0;

  @override
  Future<void> saveManualLogOnce(LogEntriesCompanion draft) async {
    calls++;
    await hold.future;
    await super.saveManualLogOnce(draft);
  }
}

void main() {
  for (final locale in [const Locale('fr'), const Locale('ar')]) {
    for (final viewport in [const Size(390, 844), const Size(1280, 900)]) {
      testWidgets('full page exit uses form guard ${locale.languageCode} ${viewport.width}', (tester) async {
        tester.view.physicalSize = viewport;
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final db = HeldDb();
        addTearDown(db.close);
        final router = GoRouter(
          initialLocation: '/add-log',
          routes: [
            GoRoute(path: '/add-log', builder: (_, _) => const AddLogScreen()),
            GoRoute(path: '/dashboard', builder: (_, _) =>
                const Scaffold(body: Text('synthetic-dashboard'))),
          ],
        );
        addTearDown(router.dispose);
        await tester.pumpWidget(MultiProvider(
          providers: [
            Provider<AppDatabase>.value(value: db),
            Provider<PatientProfileData?>.value(value: null),
          ],
          child: MaterialApp.router(
            routerConfig: router,
            locale: locale,
            localizationsDelegates: AppLocalizations.localizationsDelegates,
            supportedLocales: AppLocalizations.supportedLocales,
          ),
        ));
        await tester.pumpAndSettle();
        final input = find.byKey(const Key('glucose-input'));
        final save = find.byKey(const Key('save-log-button'));
        final exit = find.byKey(const ValueKey('amina-page-exit'));
        await tester.enterText(input, '126');
        await tester.pumpAndSettle();
        // Unsaved exit must prompt, not navigate the router directly.
        await tester.tap(exit);
        await tester.pumpAndSettle();
        expect(find.byType(AlertDialog), findsOneWidget);
        expect(find.text('synthetic-dashboard'), findsNothing);
        final l10n = AppLocalizations.of(tester.element(input))!;
        await tester.tap(find.text(l10n.journalContinueEditing));
        await tester.pumpAndSettle();
        expect(await db.countLogs(), 0);
        await tester.tap(save);
        await tester.pump();
        expect(db.calls, 1);
        expect(tester.widget<FilledButton>(save).onPressed, isNull);
        await tester.tap(exit);
        await tester.pump();
        expect(find.byType(AlertDialog), findsNothing);
        expect(find.byType(AddLogScreen), findsOneWidget);
        expect(find.text('synthetic-dashboard'), findsNothing);
        expect(await db.countLogs(), 0);
        db.hold.complete();
        await tester.pumpAndSettle();
        expect(await db.countLogs(), 1);
        expect(find.byKey(const Key('post-save-receipt')), findsOneWidget);
        await tester.tap(exit);
        await tester.pumpAndSettle();
        expect(find.text('synthetic-dashboard'), findsOneWidget);
        expect(await db.countLogs(), 1);
        expect(tester.takeException(), isNull);
      });
    }
  }
}
