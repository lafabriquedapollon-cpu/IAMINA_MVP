import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

const _patientFacingSources = <String>[
  'lib/features/dashboard/dashboard_screen.dart',
  'lib/features/dashboard/widgets/top_bar.dart',
  'lib/features/dashboard/widgets/add_log_sheet.dart',
  'lib/features/dashboard/widgets/add_log_view.dart',
  'lib/features/journal/journal_screen.dart',
  'lib/features/journal/ai_summary_screen.dart',
  'lib/features/journal/ai_summary_screen_presentation.dart',
  'lib/features/journal/edit_log_screen.dart',
  'lib/features/import/import_screen.dart',
  'lib/features/profile/profile_screen.dart',
  'lib/features/navigation/main_shell.dart',
];

String _read(String path) => File(path).readAsStringSync();

void main() {
  test('patient-facing controls never use empty callbacks', () {
    final emptyCallback = RegExp(
      r'on(?:Tap|Pressed):\s*\(\)\s*\{\s*\}',
      multiLine: true,
    );
    final failures = <String>[];

    for (final path in _patientFacingSources) {
      final source = _read(path);
      for (final match in emptyCallback.allMatches(source)) {
        final line =
            '\n'.allMatches(source.substring(0, match.start)).length + 1;
        failures.add('$path:$line has an empty patient-facing callback');
      }
    }

    expect(failures, isEmpty, reason: failures.join('\n'));
  });

  test('the core add-view-edit-delete loop is wired to persisted data', () {
    final module = _read('lib/modules/diabetes_module.dart');
    final add = _read('lib/features/dashboard/widgets/add_log_sheet.dart');
    final journal = _read('lib/features/journal/journal_screen.dart');

    expect(module, contains("path: '/ajouter'"));
    expect(module, contains("path: '/journal/:id/edit'"));
    // D4 manual save uses a transaction and exact UUID readback.
    expect(add, contains('await db.saveManualLogOnce(_pendingSave!)'));
    expect(add, contains('clientUuid: _draftUuid'));
    final database = _read('lib/data/drift/database.dart');
    final start = database.indexOf('Future<void> saveManualLogOnce(');
    final end = database.indexOf('Future<int> countLogs()', start);
    expect(start, greaterThanOrEqualTo(0));
    expect(end, greaterThan(start));
    final save = database.substring(start, end);
    expect(save, contains('await transaction('));
    expect(save, contains('row.clientUuid.equals(draft.clientUuid.value)'));
    expect(save, contains('into(logEntries).insert(draft, mode: InsertMode.insertOrIgnore)'));
    expect(save, contains('row == null || !matches(row)'));
    expect(journal, contains("context.push('/journal/\${log.id}/edit')"));
    expect(journal, contains('db.deleteLog(log.id)'));
  });

  test(
    'mobile navigation exposes roots while Import stays reachable as a deep flow',
    () {
      final module = _read('lib/modules/diabetes_module.dart');
      final shell = _read('lib/features/navigation/main_shell.dart');
      final today = _read(
        'lib/features/dashboard/widgets/dashboard_today_section.dart',
      );
      final navBlock = module.split('shellRoutes:').first;

      expect(navBlock, isNot(contains("route: '/importer'")));
      expect(module, contains("path: '/importer'"));
      expect(shell, contains('_GlassNavDestination('));
      expect(shell, contains('entry: mobileEntries[index]'));
      expect(shell, contains("ValueKey('mobile-nav-\${entry.route}')"));
      expect(
        RegExp(
          r'GoRouter\.of\(\s*context,?\s*\)\s*\.go\(mobileEntries\[index\]\.route\)',
        ).hasMatch(shell),
        isTrue,
      );
      expect(shell, contains("GoRouter.of(context).go('/ajouter')"));
      final premium = _read('lib/features/dashboard/dashboard_premium_screen.dart');
      expect(premium, contains("ValueKey('dashboard-data-import')"));
      expect(premium, contains("context.go('/importer')"));
      final companion = _read(
        'lib/features/dashboard/widgets/dashboard_companion_fab.dart',
      );
      expect(today, isNot(contains('DashboardCompanionCallout')));
      expect(companion, contains("'dashboard-companion-chat-action'"));
      expect(companion, contains("context.push('/companion/chat')"));
    },
  );

  test('CGM integrations expose real governed actions without fake availability', () {
    final importer = _read('lib/features/import/import_screen.dart');
    final cgmScreen = _read('lib/features/import/cgm_screen.dart');
    final cgm = _read('lib/features/import/cgm_connections_section.dart');
    final service = _read('lib/services/cgm_service.dart');

    expect(
      importer,
      contains("_CgmGuideEntryCard(onTap: () => context.push('/cgm'))"),
    );
    expect(cgmScreen, contains('class CgmScreen'));
    expect(cgmScreen, contains('CgmConnectionsSection(service: service, sourceFilter: sourceId)'));
    expect(cgmScreen, contains("ValueKey('cgm-wizard-nightscout-yes')"));
    expect(cgm, contains("id: 'dexcom'"));
    expect(cgm, contains("id: 'libre'"));
    expect(cgm, contains("id: 'linx'"));
    expect(cgm, contains('IconButton('));
    expect(cgm, contains('FilledButton.icon('));
    expect(cgm, contains('TextButton(onPressed: _disconnect'));
    expect(cgm, isNot(contains('Notifiez-moi')));
    expect(cgm, isNot(contains("rejoignez la liste d'attente")));
    expect(service, contains('class CgmService'));
    expect(service, contains('Future<CgmConnectionState> getConnection'));
    expect(service, contains('Future<CgmConnectionState> configure'));
    expect(service, contains('Future<CgmSyncResult> sync'));
  });

  test('summary contains no fallback dose or basal adjustment advice', () {
    final summary = _read('lib/features/journal/ai_summary_screen.dart');
    final presentation =
        _read('lib/features/journal/ai_summary_screen_presentation.dart');
    final localizedCopy =
        _read('lib/core/localization/ai_summary_localized_copy.dart');
    final combined = '$summary\n$presentation\n$localizedCopy';
    const forbidden = <String>[
      'Diviser la dose repas glucidique',
      'Fractionner bolus avant et après le repas',
      'Basale nocturne −15 %',
      "PLAN D'ACTION",
      'Recommandation :',
      'notifications_none',
      'class _ActionBtn',
    ];

    for (final phrase in forbidden) {
      expect(
        combined,
        isNot(contains(phrase)),
        reason: 'Forbidden UI contract: $phrase',
      );
    }
    expect(combined, contains('l10n.discussionPoints'));
    expect(combined, contains('l10n.discussionSuggestion(card.action)'));
    expect(localizedCopy, contains('POINTS À DISCUTER'));
    expect(localizedCopy, contains('Piste à discuter :'));
    expect(combined, contains('onDiscoverTap: _scrollToInsights'));
  });
}
