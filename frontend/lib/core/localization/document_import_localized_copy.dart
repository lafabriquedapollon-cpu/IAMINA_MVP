import 'package:amina/l10n/app_localizations.dart';

extension DocumentImportLocalizedCopy on AppLocalizations {
  String get _languageCode => localeName.split(RegExp('[-_]')).first;

  String _pick({required String en, required String fr, required String ar}) {
    return switch (_languageCode) {
      'ar' => ar,
      'fr' => fr,
      _ => en,
    };
  }

  String get fileReadFailed => _pick(en: 'Unable to read this file.', fr: 'Impossible de lire le fichier.', ar: 'تعذر قراءة الملف.');
  String documentError(Object error) => fileReadFailed;
  String get documentAnalysisFailed => _pick(en: 'The server could not analyze this document. Please try again.', fr: 'Le serveur n’a pas pu analyser ce document. Veuillez réessayer.', ar: 'تعذر على الخادم تحليل هذا المستند. يرجى المحاولة مرة أخرى.');
  String get documentConfirmationFailed => _pick(en: 'Confirmation result unavailable. Check your history before reimporting.', fr: 'Résultat de confirmation indisponible. Vérifiez votre historique avant de réimporter.', ar: 'نتيجة التأكيد غير متاحة. تحقق من السجل قبل إعادة الاستيراد.');
  String get csvClockTitle => _pick(en: 'Source dates and time zone', fr: 'Dates et fuseau du fichier', ar: 'تواريخ الملف والمنطقة الزمنية');
  String get csvClockBody => _pick(en: 'Use the date order and time zone of the source device, not necessarily your current location. Leave blank only if not needed. Ambiguous times cannot be saved.', fr: 'Utilisez le format de date et le fuseau de l’appareil source, pas forcément votre position actuelle. Laissez vide uniquement si inutile. Les heures ambiguës ne peuvent pas être enregistrées.', ar: 'استخدم ترتيب التاريخ والمنطقة الزمنية للجهاز المصدر، وليس بالضرورة موقعك الحالي. اترك الحقل فارغًا فقط إن لم يكن مطلوبًا. لا يمكن حفظ الأوقات الملتبسة.');
  String get csvTimezoneLabel => _pick(en: 'Source time zone (IANA)', fr: 'Fuseau source (IANA)', ar: 'المنطقة الزمنية للمصدر (IANA)');
  String get csvDateOrderLabel => _pick(en: 'Source date order', fr: 'Ordre des dates du fichier', ar: 'ترتيب تواريخ الملف');
  String get csvDateOrderUnspecified => _pick(en: 'Not specified / ISO dates', fr: 'Non précisé / dates ISO', ar: 'غير محدد / تواريخ ISO');
  String get csvDateOrderDmy => _pick(en: 'Day / Month / Year', fr: 'Jour / Mois / Année', ar: 'يوم / شهر / سنة');
  String get csvDateOrderMdy => _pick(en: 'Month / Day / Year', fr: 'Mois / Jour / Année', ar: 'شهر / يوم / سنة');
  String get csvAnalyze => _pick(en: 'Analyze file', fr: 'Analyser le fichier', ar: 'تحليل الملف');
  String get csvClockBlocked => _pick(en: 'Import blocked. Check the file, glucose units, dates and source time zone. Select the file again to correct the options.', fr: 'Import bloqué. Vérifiez le fichier, les unités glycémiques, les dates et le fuseau source. Sélectionnez à nouveau le fichier pour corriger les options.', ar: 'تم إيقاف الاستيراد. تحقق من الملف ووحدات الغلوكوز والتواريخ والمنطقة الزمنية للمصدر. اختر الملف مجددًا لتصحيح الخيارات.');
  String get spreadsheetBlocked => _pick(en: 'Use a single-sheet XLSX file with literal glucose values, explicit units and timestamps with UTC offsets. Legacy XLS and formulas are not supported.', fr: 'Utilisez un fichier XLSX à une seule feuille, avec des valeurs glycémiques non calculées, des unités explicites et des dates avec décalage UTC. Les anciens XLS et les formules ne sont pas pris en charge.', ar: 'استخدم ملف XLSX بورقة واحدة وقيم غلوكوز غير محسوبة ووحدات صريحة وتواريخ تتضمن فرق التوقيت عن UTC. ملفات XLS القديمة والصيغ غير مدعومة.');
  String get importReviewTitle => _pick(en: 'Review before saving', fr: 'Vérification avant enregistrement', ar: 'المراجعة قبل الحفظ');
  String get importBlockedTitle => _pick(en: 'Import blocked', fr: 'Import bloqué', ar: 'تم إيقاف الاستيراد');
  String get importBlockedBody => _pick(en: 'Nothing from this preview has been saved. Correct the source document before trying again.', fr: 'Aucune donnée de cet aperçu n’a été enregistrée. Corrigez le fichier source avant de réessayer.', ar: 'لم تُحفظ أي بيانات من هذه المعاينة. صحح المستند المصدر قبل المحاولة مجددًا.');
  String get importReviewBody => _pick(en: 'Compare the extracted data with your document. This is not a medical validation.', fr: 'Comparez les données extraites avec votre document. Il ne s’agit pas d’une validation médicale.', ar: 'قارن البيانات المستخرجة بمستندك. هذا ليس تحققًا طبيًا.');
  String get importUnknownWarning => _pick(en: 'Some extracted information requires review. Compare it with the original file.', fr: 'Certaines informations extraites nécessitent une vérification. Comparez-les au fichier original.', ar: 'تحتاج بعض المعلومات المستخرجة إلى المراجعة. قارنها بالملف الأصلي.');
  String get importSkippedRows => _pick(en: 'Some rows were excluded. Compare the preview with the original file.', fr: 'Certaines lignes ont été exclues. Comparez l’aperçu au fichier original.', ar: 'تم استبعاد بعض الصفوف. قارن المعاينة بالملف الأصلي.');
  String get importClockIssue => _pick(en: 'Some dates or times cannot be verified. Check the source time zone and date order.', fr: 'Certaines dates ou heures ne peuvent pas être vérifiées. Contrôlez le fuseau source et l’ordre des dates.', ar: 'تعذر التحقق من بعض التواريخ أو الأوقات. تحقق من المنطقة الزمنية للمصدر وترتيب التواريخ.');
  String get importUnitIssue => _pick(en: 'Some glucose units are missing or inconsistent. Check the units in the original file.', fr: 'Certaines unités glycémiques sont absentes ou incohérentes. Vérifiez les unités du fichier original.', ar: 'بعض وحدات الغلوكوز مفقودة أو غير متسقة. تحقق من الوحدات في الملف الأصلي.');
  String get importRetrySource => _pick(en: 'Choose another file or correct the source', fr: 'Choisir un autre fichier ou corriger la source', ar: 'اختر ملفًا آخر أو صحح المصدر');
  String get importSaveIssue => _pick(en: 'The import could not be confirmed. Check your history before trying again.', fr: 'L’import n’a pas pu être confirmé. Vérifiez votre historique avant de réessayer.', ar: 'تعذر تأكيد الاستيراد. تحقق من السجل قبل المحاولة مجددًا.');

  /// CSV diagnostics are internal counters, not patient-facing prose.
  /// Ignore only the two proven informational counters; unknown positive
  /// counters and unknown messages produce a visible review notice.
  List<String> localizedImportWarnings(List<String> warnings) {
    final result = <String>{};
    final counter = RegExp(r'^([a-z_]+)=([0-9]+)$');
    for (final warning in warnings) {
      final parts = warning.split(';');
      final matches = parts.map(counter.firstMatch).toList();
      if (matches.any((match) => match == null)) {
        result.add(importUnknownWarning);
        continue;
      }
      for (final match in matches.whereType<RegExpMatch>()) {
        final key = match.group(1)!;
        final value = int.tryParse(match.group(2)!);
        if (value == 0 || key == 'extracted') continue;
        if (key == 'timestamp_requires_review' ||
            key == 'repeated_unresolved_wall_time_groups' ||
            key.startsWith('dst_')) {
          result.add(importClockIssue);
        } else if (key == 'unit_missing_or_conflicting') {
          result.add(importUnitIssue);
        } else if (const {
          'non_egv', 'non_glucose_event', 'row_width',
          'glucose_missing_or_conflicting', 'non_numeric_glucose',
          'out_of_existing_range',
        }.contains(key)) {
          result.add(importSkippedRows);
        } else {
          result.add(importUnknownWarning);
        }
      }
    }
    return result.toList(growable: false);
  }

  String get reportedStatisticsTitle => _pick(en: 'Glucose statistics reported by the document', fr: 'Statistiques glycémiques rapportées par le document', ar: 'إحصاءات الغلوكوز الواردة في المستند');
  String get reportedStatisticsBody => _pick(en: 'Values and thresholds copied from the document. No clinical validation, recalculation or glucose readings created.', fr: 'Valeurs et seuils repris du document. Aucune validation clinique, aucun recalcul ni création de mesures glycémiques.', ar: 'القيم والعتبات من المستند. لا تحقق طبي ولا إعادة حساب ولا إنشاء قراءات غلوكوز.');
  String get reportedStatisticsReview => _pick(en: 'I compared these values, units and source lines with the original document.', fr: 'J’ai comparé ces valeurs, unités et lignes source avec le document original.', ar: 'قارنت هذه القيم والوحدات وأسطر المصدر بالمستند الأصلي.');
  String get reportedStatisticsSource => _pick(en: 'Source', fr: 'Source', ar: 'المصدر');
  String get reportedStatisticsSaved => _pick(en: 'Reported statistics saved as a document, not as glucose readings.', fr: 'Statistiques enregistrées comme document, et non comme mesures glycémiques.', ar: 'حُفظت الإحصاءات كمستند وليس كقراءات غلوكوز.');
  String reportedStatisticsFieldLabel(String code) => switch (code) {
    'period_start' => _pick(en: 'Period start', fr: 'Début de période', ar: 'بداية الفترة'),
    'period_end' => _pick(en: 'Period end', fr: 'Fin de période', ar: 'نهاية الفترة'),
    'method' => _pick(en: 'Reported method', fr: 'Méthode rapportée', ar: 'الطريقة المذكورة'),
    'mean_glucose' => _pick(en: 'Mean glucose', fr: 'Glucose moyen', ar: 'متوسط الغلوكوز'),
    'coverage' => _pick(en: 'Reported coverage', fr: 'Couverture rapportée', ar: 'التغطية المذكورة'),
    'gmi' => _pick(en: 'GMI (not laboratory HbA1c)', fr: 'GMI (distinct de l’HbA1c du laboratoire)', ar: 'GMI (ليس HbA1c المخبري)'),
    'cv' => _pick(en: 'CV', fr: 'CV', ar: 'CV'),
    'tir' => _pick(en: 'TIR', fr: 'TIR', ar: 'TIR'),
    'tir_lower' => _pick(en: 'TIR lower bound', fr: 'Borne basse TIR', ar: 'الحد الأدنى لـ TIR'),
    'tir_upper' => _pick(en: 'TIR upper bound', fr: 'Borne haute TIR', ar: 'الحد الأعلى لـ TIR'),
    'tbr' => _pick(en: 'TBR', fr: 'TBR', ar: 'TBR'),
    'tbr_threshold' => _pick(en: 'TBR threshold', fr: 'Seuil TBR', ar: 'عتبة TBR'),
    'tbr_comparator' => _pick(en: 'TBR comparison', fr: 'Comparateur TBR', ar: 'مقارنة TBR'),
    'tar' => _pick(en: 'TAR', fr: 'TAR', ar: 'TAR'),
    'tar_threshold' => _pick(en: 'TAR threshold', fr: 'Seuil TAR', ar: 'عتبة TAR'),
    'tar_comparator' => _pick(en: 'TAR comparison', fr: 'Comparateur TAR', ar: 'مقارنة TAR'),
    _ => reportedStatisticsTitle,
  };

  String get analyzedDocument => _pick(en: 'Analyzed document', fr: 'Document analysé', ar: 'المستند المحلل');
  String get glucoseReadings => _pick(en: 'Glucose readings', fr: 'Glycémies', ar: 'قراءات الغلوكوز');
  String get labResults => _pick(en: 'Lab results', fr: 'Bilan biologique', ar: 'نتائج التحاليل');
  String get medicines => _pick(en: 'Medications detected — not imported', fr: 'Médicaments détectés — non importés', ar: 'أدوية مكتشفة — لن يتم استيرادها');
  String get clinicalNotes => _pick(en: 'Clinical notes', fr: 'Observations cliniques', ar: 'ملاحظات سريرية');
  String get confirmImport => _pick(en: 'Confirm import', fr: 'Confirmer l’import', ar: 'تأكيد الاستيراد');
  String get cancelImport => _pick(en: 'Cancel', fr: 'Annuler', ar: 'إلغاء');
  String get documentImported => _pick(en: 'Document imported!', fr: 'Document importé !', ar: 'تم استيراد المستند!');
  String get importFailed => _pick(en: 'Import failed', fr: 'Erreur lors de l’import', ar: 'فشل الاستيراد');
  String get importedGlucoseReadings => _pick(en: 'Glucose readings imported', fr: 'Glycémies importées', ar: 'قراءات الغلوكوز المستوردة');
  String get duplicatesIgnored => _pick(en: 'Duplicates ignored', fr: 'Doublons ignorés', ar: 'التكرارات المتجاهلة');
  String get backToDashboard => _pick(en: 'Back to dashboard', fr: 'Retour au tableau de bord', ar: 'العودة إلى لوحة المتابعة');
  String get importAnotherDocument => _pick(en: 'Import another document', fr: 'Importer un autre document', ar: 'استيراد مستند آخر');
  String get analyzingDocument => _pick(en: 'Analyzing document…', fr: 'Analyse du document en cours…', ar: 'جارٍ تحليل المستند…');
  String get savingDocument => _pick(en: 'Saving…', fr: 'Enregistrement en cours…', ar: 'جارٍ الحفظ…');
  String confidencePercent(int value) => _pick(en: 'Confidence: $value%', fr: 'Confiance : $value %', ar: 'الثقة: $value٪');
  String get verifyBeforeConfirming => _pick(en: 'Review the data below before confirming.', fr: 'Vérifiez les données ci-dessous avant de confirmer.', ar: 'راجع البيانات أدناه قبل التأكيد.');
  String additionalReadings(int value) => _pick(en: '+ $value more readings', fr: '+ $value autres mesures', ar: '+ $value قراءات إضافية');
  String get fastingGlucose => _pick(en: 'Fasting glucose', fr: 'Glucose à jeun', ar: 'غلوكوز الصيام');
  String get totalCholesterol => _pick(en: 'Total cholesterol', fr: 'Cholestérol total', ar: 'الكوليسترول الكلي');
  String get triglycerides => _pick(en: 'Triglycerides', fr: 'Triglycérides', ar: 'الدهون الثلاثية');
  String get creatinine => _pick(en: 'Creatinine', fr: 'Créatinine', ar: 'الكرياتينين');
  String get reportDate => _pick(en: 'Report date', fr: 'Date du bilan', ar: 'تاريخ التحليل');
  String get noMedicalDataDetected => _pick(en: 'No importable medical data was detected in this document.', fr: 'Aucune donnée médicale importable détectée dans ce document.', ar: 'لم يتم اكتشاف بيانات طبية قابلة للاستيراد في هذا المستند.');
  String get privacyProcessingBody => _pick(
    en: 'The file is processed locally first. Only pseudonymized text extracted from it may be sent to an authorized AI provider when AI consent is enabled.',
    fr: 'Le fichier est d’abord traité localement. Seul le texte pseudonymisé qui en est extrait peut être envoyé à un fournisseur d’IA autorisé lorsque le consentement IA est activé.',
    ar: 'تتم معالجة الملف محليًا أولًا. لا يجوز إرسال سوى النص المستعار الهوية المستخرج منه إلى مزود ذكاء اصطناعي معتمد عند تفعيل موافقة الذكاء الاصطناعي.',
  );
}
