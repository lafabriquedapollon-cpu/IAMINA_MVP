import 'package:amina/data/models/document_models.dart';
import 'package:amina/core/localization/document_import_localized_copy.dart';
import 'package:amina/features/documents/document_source_clock_dialog.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

PulperPreview preview({List<String> errors = const [], bool hasReading = true}) =>
    PulperPreview(
      batchId: 'synthetic-batch',
      documentType: 'glucose_log',
      sourceFormat: 'csv',
      confidence: .95,
      needsReview: errors.isNotEmpty,
      glucoseReadings: hasReading ? const [GlucoseReadingPreview(valueMgdl: 126)] : const [],
      labValues: const LabValuesPreview(),
      medications: const [],
      clinicalNotes: '',
      warnings: const [],
      errors: errors,
    );

void main() {
  testWidgets('localized diagnostics retain actionable warnings without raw codes', (tester) async {
    for (final lang in ['fr', 'ar', 'en']) {
      late AppLocalizations copy;
      await tester.pumpWidget(MaterialApp(
        locale: Locale(lang),
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        home: Builder(builder: (context) {
          copy = AppLocalizations.of(context)!;
          return const SizedBox();
        }),
      ));
      await tester.pumpAndSettle();
      expect(copy.localizedImportWarnings(['extracted=1;repeated_unresolved_wall_time_groups=0']), isEmpty);
      final warnings = copy.localizedImportWarnings([
        'dst_fold=1;extracted=1;timestamp_requires_review=1;unit_missing_or_conflicting=2;non_egv=3',
        'unknown_positive_counter=1', 'private diagnostic',
      ]);
      expect(warnings, containsAll([copy.importClockIssue, copy.importUnitIssue, copy.importSkippedRows, copy.importUnknownWarning]));
      expect(warnings.length, 4);
      expect(warnings.join(), isNot(contains('dst_fold')));
      expect(warnings.join(), isNot(contains('private diagnostic')));
      expect(copy.documentError(StateError('private diagnostic')), copy.fileReadFailed);
    }
  });
  test('blocking errors cannot enable confirmation even with extracted values', () {
    expect(preview(errors: ['csv_review_required']).hasUsefulData, isTrue);
    expect(preview(errors: ['csv_review_required']).canConfirm, isFalse);
    expect(preview(hasReading: false).canConfirm, isFalse);
    expect(preview().canConfirm, isTrue);
  });

  Future<void> open(WidgetTester tester, void Function(DocumentSourceClock?) receive,
      {Locale locale = const Locale('en')}) async {
    await tester.pumpWidget(MaterialApp(
      locale: locale,
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      home: Builder(builder: (context) => Scaffold(
        body: TextButton(
          onPressed: () async => receive(await showDialog<DocumentSourceClock>(
            context: context,
            builder: (_) => const DocumentSourceClockDialog(),
          )),
          child: const Text('open'),
        ),
      )),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
  }

  testWidgets('source clock has no inferred defaults', (tester) async {
    DocumentSourceClock? result;
    await open(tester, (value) => result = value);
    await tester.tap(find.byKey(const ValueKey('d11-source-clock-analyze')));
    await tester.pumpAndSettle();
    expect(result, isNotNull);
    expect(result!.timezone, isNull);
    expect(result!.dateOrder, isNull);
  });

  testWidgets('explicit IANA zone and day first order are returned unchanged', (tester) async {
    DocumentSourceClock? result;
    await open(tester, (value) => result = value);
    await tester.enterText(find.byKey(const ValueKey('d11-source-timezone')), 'Africa/Casablanca');
    await tester.tap(find.byKey(const ValueKey('d11-source-date-order')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Day / Month / Year').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('d11-source-clock-analyze')));
    await tester.pumpAndSettle();
    expect(result?.timezone, 'Africa/Casablanca');
    expect(result?.dateOrder, 'DMY');
  });

  testWidgets('Arabic dialog is RTL and can be cancelled without metadata', (tester) async {
    bool returned = false;
    DocumentSourceClock? result;
    await open(tester, (value) {returned = true; result = value;}, locale: const Locale('ar'));
    final context = tester.element(find.byType(DocumentSourceClockDialog));
    expect(Directionality.of(context), TextDirection.rtl);
    await tester.tap(find.text('إلغاء'));
    await tester.pumpAndSettle();
    expect(returned, isTrue);
    expect(result, isNull);
  });
}
