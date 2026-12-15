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
  String documentError(Object error) => _pick(en: 'Error: $error', fr: 'Erreur : $error', ar: 'خطأ: $error');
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
  String get analyzedDocument => _pick(en: 'Analyzed document', fr: 'Document analysé', ar: 'المستند المحلل');
  String get glucoseReadings => _pick(en: 'Glucose readings', fr: 'Glycémies', ar: 'قراءات الغلوكوز');
  String get labResults => _pick(en: 'Lab results', fr: 'Bilan biologique', ar: 'نتائج التحاليل');
  String get medicines => _pick(en: 'Medications detected — not imported', fr: 'Médicaments détectés — non importés', ar: 'أدوية مكتشفة — لن يتم استيرادها');
  String get clinicalNotes => _pick(en: 'Clinical notes', fr: 'Observations cliniques', ar: 'ملاحظات سريرية');
  String get confirmImport => _pick(en: '✓ Confirm import', fr: '✓ Confirmer l’import', ar: '✓ تأكيد الاستيراد');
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
