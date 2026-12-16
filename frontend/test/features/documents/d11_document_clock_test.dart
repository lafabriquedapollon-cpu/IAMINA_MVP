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

Map<String, dynamic> aggregateJson() => {
  'batch_id':'synthetic', 'document_type':'reported_glucose_statistics',
  'source_format':'pdf', 'confidence':1.0, 'needs_review':true,
  'reported_statistics': {
    'status':'reported_by_document','schema_version':'reported-statistics-v2',
    'source_sha256':List.filled(64,'a').join(),'review_sha256':List.filled(64,'b').join(),
    'fields': {
      'period_start': {'value':'2026-08-01','raw_value':'2026-08-01','source_ref':'text:L0002','evidence_verified':true},
      'period_end': {'value':'2026-08-14','raw_value':'2026-08-14','source_ref':'text:L0003','evidence_verified':true},
      'gmi': {'value':'7.24','raw_value':'7,24','unit':'%','source_ref':'text:L0004','evidence_verified':true},
    },
  },
};

void main() {
  test('documentary aggregates preserve original decimal and admit partial explicit report', () {
    final parsed = PulperPreview.fromJson(aggregateJson());
    expect(parsed.canConfirm, isTrue);
    expect(parsed.reportedStatistics!.fields['gmi']!.rawValue, '7,24');
    expect(parsed.labValues.isEmpty, isTrue);
    expect(parsed.glucoseReadings, isEmpty);
  });
  test('aggregate admission fails closed for missing digest, mixed facts and unknown fields', () {
    final missing = aggregateJson();
    (missing['reported_statistics'] as Map).remove('review_sha256');
    expect(PulperPreview.fromJson(missing).canConfirm, isFalse);
    final mixed = aggregateJson()..['lab_values'] = {'hba1c_pct':7.24};
    expect(PulperPreview.fromJson(mixed).canConfirm, isFalse);
    final unknown = aggregateJson();
    ((unknown['reported_statistics'] as Map)['fields'] as Map)['unknown'] = <String, Object>{};
    expect(PulperPreview.fromJson(unknown).canConfirm, isFalse);
    final blocked = aggregateJson()..['errors'] = ['blocked'];
    expect(PulperPreview.fromJson(blocked).canConfirm, isFalse);
    for (final change in [
      {'evidence_verified':false}, {'unit':'mg/dL'}, {'raw_value':'8,24'},
      {'source_ref':'unknown'},
    ]) {
      final malformed = aggregateJson();
      final fields = (malformed['reported_statistics'] as Map)['fields'] as Map;
      (fields['gmi'] as Map).addAll(change);
      expect(PulperPreview.fromJson(malformed).canConfirm, isFalse);
    }
    final wrongType = aggregateJson()..['document_type'] = 'lab_report';
    expect(PulperPreview.fromJson(wrongType).canConfirm, isFalse);
    final wrongFormat = aggregateJson()..['source_format'] = 'csv';
    expect(PulperPreview.fromJson(wrongFormat).canConfirm, isFalse);
    final noReview = aggregateJson()..['needs_review'] = false;
    expect(PulperPreview.fromJson(noReview).canConfirm, isFalse);
  });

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
