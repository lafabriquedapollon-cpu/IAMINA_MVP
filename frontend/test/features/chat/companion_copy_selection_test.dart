import 'package:amina/data/drift/database.dart';
import 'package:amina/features/companion/companion_conversation_screen.dart';
import 'package:amina/features/dashboard/widgets/add_log_sheet.dart';
import 'package:amina/features/journal/add_log_screen.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/modules/diabetes_module.dart';
import 'package:amina/services/companion_service.dart';
import 'package:drift/native.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

class _SyntheticReply extends CompanionService {
  final bool urgent;
  _SyntheticReply({this.urgent = false});

  @override
  Future<CompanionChatReply?> sendChatMessage(
    String message, {
    int contextDays = 14,
  }) async => CompanionChatReply(
    reply: 'Réponse synthétique — نص عربي',
    conversationId: 'synthetic-copy-selection',
    replyLanguage: 'fr',
    isEmergency: urgent,
  );

  @override
  void dispose() {}
}

void main() {
  for (final locale in const [Locale('fr'), Locale('ar')]) {
    testWidgets('companion handoff opens the real module entry with explicit unit ${locale.languageCode}', (tester) async {
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = const Size(390, 844);
      addTearDown(tester.view.resetDevicePixelRatio);
      addTearDown(tester.view.resetPhysicalSize);
      final db = AppDatabase(NativeDatabase.memory());
      addTearDown(db.close);
      final entry = diabetesModule.fullScreenRoutes.singleWhere((route) => route.path == '/ajouter');
      final router = GoRouter(
        initialLocation: '/companion/chat',
        routes: [
          GoRoute(
            path: '/companion/chat',
            builder: (context, state) => CompanionConversationScreen(service: _SyntheticReply()),
          ),
          GoRoute(path: entry.path, builder: (context, state) => entry.builder(state)),
        ],
      );
      addTearDown(router.dispose);
      await tester.pumpWidget(MultiProvider(
        providers: [
          Provider<AppDatabase>.value(value: db),
          Provider<PatientProfileData?>.value(value: null),
        ],
        child: MaterialApp.router(
          locale: locale,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          routerConfig: router,
        ),
      ));
      await tester.pumpAndSettle();
      final action = find.byKey(const Key('companion-record-glucose'));
      expect(action, findsOneWidget);
      expect(tester.widget<OutlinedButton>(action).onPressed, isNotNull);
      await tester.tap(action);
      await tester.pumpAndSettle();
      final form = find.byType(AddLogScreen);
      expect(form, findsOneWidget);
      expect(tester.widget<AddLogScreen>(form).requireExplicitUnit, isTrue);
      expect(tester.widget<AddLogSheet>(find.byType(AddLogSheet)).requireExplicitUnit, isTrue);
      expect(find.byKey(const Key('handoff-unit-mg')), findsOneWidget);
      expect(find.byKey(const Key('handoff-unit-mmol')), findsOneWidget);
      expect(find.byKey(const Key('glucose-input')), findsNothing);
      expect(tester.widget<FilledButton>(find.byKey(const Key('save-log-button'))).onPressed, isNull);
      expect(await db.select(db.logEntries).get(), isEmpty);
      router.go('/ajouter');
      await tester.pumpAndSettle();
      expect(tester.widget<AddLogScreen>(form).requireExplicitUnit, isFalse);
      expect(tester.widget<AddLogSheet>(find.byType(AddLogSheet)).requireExplicitUnit, isFalse);
      expect(find.byKey(const Key('handoff-unit-mg')), findsNothing);
      expect(find.byKey(const Key('glucose-input')), findsOneWidget);
      expect(await db.select(db.logEntries).get(), isEmpty);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpAndSettle();
    });
  }

  for (final locale in const [Locale('fr'), Locale('en'), Locale('ar')]) {
    for (final width in const [390.0, 768.0, 1280.0]) {
      testWidgets('decision #16 selectable replies ${locale.languageCode} ${width.toInt()}',
          (tester) async {
        final semantics = tester.ensureSemantics();
        try {
          tester.view.devicePixelRatio = 1;
          tester.view.physicalSize = Size(width, 900);
          addTearDown(tester.view.resetDevicePixelRatio);
          addTearDown(tester.view.resetPhysicalSize);

          await tester.pumpWidget(MaterialApp(
            locale: locale,
            supportedLocales: const [Locale('fr'), Locale('en'), Locale('ar')],
            localizationsDelegates: const [
              GlobalMaterialLocalizations.delegate,
              GlobalWidgetsLocalizations.delegate,
              GlobalCupertinoLocalizations.delegate,
            ],
            home: CompanionConversationScreen(service: _SyntheticReply()),
          ));
          await tester.pumpAndSettle();
          await tester.enterText(
            find.byKey(const Key('companion-chat-input')),
            'Question de test / سؤال',
          );
          await tester.tap(find.byKey(const Key('companion-chat-send')));
          await tester.pumpAndSettle();
          final selectables = tester.widgetList<SelectableText>(
            find.descendant(
              of: find.byKey(const Key('companion-chat-message-list')),
              matching: find.byType(SelectableText),
            ),
          ).toList();
          expect(selectables.map((w) => w.data), contains('Question de test / سؤال'));
          expect(selectables.map((w) => w.data), contains('Réponse synthétique — نص عربي'));
          final reply = find.byKey(const Key('companion-assistant-reply-semantics'));
          expect(reply, findsOneWidget);
          expect(tester.getSemantics(reply).label, 'Réponse synthétique — نص عربي');
          expect(find.descendant(of: reply, matching: find.byType(SelectableText)), findsOneWidget);
          expect(tester.takeException(), isNull);
        } finally {
          semantics.dispose();
        }
      });
    }
  }

  testWidgets('accessible assistant reply preserves explicit selection and copy', (tester) async {
    final semantics = tester.ensureSemantics();
    try {
      final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      final copies = <String>[];
      messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'Clipboard.setData') {
          copies.add((call.arguments as Map)['text'] as String);
        }
        if (call.method == 'Clipboard.hasStrings') return {'value': copies.isNotEmpty};
        return null;
      });
      addTearDown(() => messenger.setMockMethodCallHandler(SystemChannels.platform, null));
      await tester.pumpWidget(MaterialApp(
        home: CompanionConversationScreen(service: _SyntheticReply()),
      ));
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const Key('companion-chat-input')), 'Bonjour');
      await tester.tap(find.byKey(const Key('companion-chat-send')));
      await tester.pumpAndSettle();
      expect(copies, isEmpty);
      final editor = tester.state<EditableTextState>(find.descendant(
        of: find.byKey(const Key('companion-assistant-bubble')),
        matching: find.byType(EditableText),
      ));
      expect(editor.widget.readOnly, isTrue);
      editor.selectAll(SelectionChangedCause.keyboard);
      editor.copySelection(SelectionChangedCause.keyboard);
      await tester.pump();
      expect(copies, ['Réponse synthétique — نص عربي']);
      expect(tester.takeException(), isNull);
    } finally {
      semantics.dispose();
    }
  });

  testWidgets('urgent alert keeps readable live-region label alongside selectable text', (tester) async {
    await tester.pumpWidget(MaterialApp(
      home: CompanionConversationScreen(service: _SyntheticReply(urgent: true)),
    ));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('companion-chat-input')), 'Alerte test');
    await tester.tap(find.byKey(const Key('companion-chat-send')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('companion-emergency-bubble')), findsOneWidget);
    expect(find.descendant(
      of: find.byKey(const Key('companion-emergency-bubble')),
      matching: find.byType(SelectableText),
    ), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
