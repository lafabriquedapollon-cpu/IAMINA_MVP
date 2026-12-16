// Phase 12 — Document Pulper models.
// Maps to /api/v1/documents/ingest and /api/v1/documents/ responses.

class GlucoseReadingPreview {
  final double valueMgdl;
  final String? timestamp;
  final String? context;
  final double? originalValue;
  final String? originalUnit;

  const GlucoseReadingPreview({
    required this.valueMgdl,
    this.timestamp,
    this.context,
    this.originalValue,
    this.originalUnit,
  });

  factory GlucoseReadingPreview.fromJson(Map<String, dynamic> j) =>
      GlucoseReadingPreview(
        valueMgdl:     (j['value_mgdl']     as num).toDouble(),
        timestamp:     j['timestamp']       as String?,
        context:       j['context']         as String?,
        originalValue: (j['original_value'] as num?)?.toDouble(),
        originalUnit:  j['original_unit']   as String?,
      );
}

class LabValuesPreview {
  final double? hba1cPct;
  final double? fastingGlucoseMgdl;
  final double? totalCholesterolMgdl;
  final double? hdlMgdl;
  final double? ldlMgdl;
  final double? triglyceridesMgdl;
  final double? creatinineUmol;
  final String? reportDate;

  const LabValuesPreview({
    this.hba1cPct,
    this.fastingGlucoseMgdl,
    this.totalCholesterolMgdl,
    this.hdlMgdl,
    this.ldlMgdl,
    this.triglyceridesMgdl,
    this.creatinineUmol,
    this.reportDate,
  });

  bool get isEmpty =>
      hba1cPct == null &&
      fastingGlucoseMgdl == null &&
      totalCholesterolMgdl == null &&
      hdlMgdl == null &&
      ldlMgdl == null &&
      triglyceridesMgdl == null &&
      creatinineUmol == null;

  factory LabValuesPreview.fromJson(Map<String, dynamic> j) => LabValuesPreview(
        hba1cPct:             (j['hba1c_pct']               as num?)?.toDouble(),
        fastingGlucoseMgdl:   (j['fasting_glucose_mgdl']    as num?)?.toDouble(),
        totalCholesterolMgdl: (j['total_cholesterol_mgdl']  as num?)?.toDouble(),
        hdlMgdl:              (j['hdl_mgdl']                as num?)?.toDouble(),
        ldlMgdl:              (j['ldl_mgdl']                as num?)?.toDouble(),
        triglyceridesMgdl:    (j['triglycerides_mgdl']      as num?)?.toDouble(),
        creatinineUmol:       (j['creatinine_umol']         as num?)?.toDouble(),
        reportDate:            j['report_date']             as String?,
      );
}

class MedicationPreview {
  final String name;
  final String? dose;
  final String? frequency;

  const MedicationPreview({required this.name, this.dose, this.frequency});

  factory MedicationPreview.fromJson(Map<String, dynamic> j) => MedicationPreview(
        name:      j['name']      as String,
        dose:      j['dose']      as String?,
        frequency: j['frequency'] as String?,
      );
}

/// Document-reported statistics, not calculated or converted glucose readings.
class ReportedStatisticField {
  final String rawValue;
  final String? unit;
  final String sourceRef;
  const ReportedStatisticField(this.rawValue, this.unit, this.sourceRef);
}

class ReportedStatisticsPreview {
  static const documentType = 'reported_glucose_statistics';
  static const fieldOrder = [
    'period_start', 'period_end', 'method', 'mean_glucose', 'coverage',
    'gmi', 'cv', 'tir', 'tir_lower', 'tir_upper', 'tbr', 'tbr_threshold',
    'tbr_comparator', 'tar', 'tar_threshold', 'tar_comparator',
  ];
  final String reviewSha256;
  final Map<String, ReportedStatisticField> fields;
  ReportedStatisticsPreview._(this.reviewSha256, this.fields);

  static ReportedStatisticsPreview? tryFromJson(Object? input) {
    if (input is! Map ||
        input['status'] != 'reported_by_document' ||
        input['schema_version'] != 'reported-statistics-v2') {
      return null;
    }
    final review = input['review_sha256'];
    final source = input['source_sha256'];
    final rawFields = input['fields'];
    final digest = RegExp(r'^[a-f0-9]{64}$');
    if (review is! String || !digest.hasMatch(review) ||
        source is! String || !digest.hasMatch(source) ||
        rawFields is! Map || rawFields.keys.any((k) => !fieldOrder.contains(k))) {
      return null;
    }
    final fields = <String, ReportedStatisticField>{};
    for (final code in fieldOrder) {
      if (!rawFields.containsKey(code)) continue;
      final field = rawFields[code];
      if (field is! Map || field['evidence_verified'] != true) return null;
      final raw = field['raw_value'];
      final value = field['value'];
      final unit = field['unit'];
      final sourceRef = field['source_ref'];
      if (raw is! String || value is! String || raw.isEmpty ||
          raw.replaceAll(',', '.') != value ||
          (unit != null && unit is! String) ||
          sourceRef is! String || !RegExp(r'^text:L[0-9]{4,}$').hasMatch(sourceRef)) {
        return null;
      }
      if (code.startsWith('period_')) {
        if (unit != null || !RegExp(r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$').hasMatch(raw)) {
          return null;
        }
      } else if (code == 'method') {
        if (unit != null || raw != 'AGP') return null;
      } else if (code.endsWith('_comparator')) {
        if (unit != null || raw != (code == 'tbr_comparator' ? '<' : '>')) return null;
      } else {
        if (!RegExp(r'^[0-9]+(?:[.,][0-9]+)?$').hasMatch(raw)) return null;
        final percent = const ['coverage', 'gmi', 'cv', 'tir', 'tbr', 'tar'].contains(code);
        if (percent ? unit != '%' : unit != 'mg/dL' && unit != 'mmol/L') return null;
      }
      fields[code] = ReportedStatisticField(raw, unit is String ? unit : null, sourceRef);
    }
    const metrics = ['mean_glucose', 'coverage', 'gmi', 'cv', 'tir', 'tbr', 'tar'];
    if (!fields.containsKey('period_start') || !fields.containsKey('period_end') ||
        !metrics.any(fields.containsKey)) {
      return null;
    }
    for (final group in const [
      ['tir', 'tir_lower', 'tir_upper'],
      ['tbr', 'tbr_threshold', 'tbr_comparator'],
      ['tar', 'tar_threshold', 'tar_comparator'],
    ]) {
      final count = group.where(fields.containsKey).length;
      if (count != 0 && count != group.length) return null;
    }
    return ReportedStatisticsPreview._(
      review, Map<String, ReportedStatisticField>.unmodifiable(fields),
    );
  }
}

/// Returned by POST /api/v1/documents/ingest (confirm=false).
/// Nothing is persisted yet — this is the preview for user confirmation.
class PulperPreview {
  final String   batchId;
  final String   documentType;
  final String   sourceFormat;
  final double   confidence;
  final bool     needsReview;
  final List<GlucoseReadingPreview> glucoseReadings;
  final LabValuesPreview            labValues;
  final List<MedicationPreview>     medications;
  final String   clinicalNotes;
  final List<String> warnings;
  final List<String> errors;
  final ReportedStatisticsPreview? reportedStatistics;
  final bool hasReportedStatisticsPayload;

  const PulperPreview({
    required this.batchId,
    required this.documentType,
    required this.sourceFormat,
    required this.confidence,
    required this.needsReview,
    required this.glucoseReadings,
    required this.labValues,
    required this.medications,
    required this.clinicalNotes,
    required this.warnings,
    required this.errors,
    this.reportedStatistics,
    this.hasReportedStatisticsPayload = false,
  });

  bool get isReportedStatistics => documentType == ReportedStatisticsPreview.documentType || hasReportedStatisticsPayload || reportedStatistics != null;

  /// Data the current confirm endpoint actually persists.
  /// Medication extraction remains preview-only until a medication-store
  /// contract is implemented; it must not enable a misleading confirmation.
  bool get hasUsefulData =>
      glucoseReadings.isNotEmpty ||
      !labValues.isEmpty ||
      clinicalNotes.isNotEmpty || reportedStatistics != null;

  /// A blocking server error is never overridden by the confirmation UI.
  bool get canConfirm {
    if (isReportedStatistics) {
      return errors.isEmpty && reportedStatistics != null &&
          documentType == ReportedStatisticsPreview.documentType &&
          sourceFormat == 'pdf' && needsReview &&
          glucoseReadings.isEmpty && labValues.isEmpty &&
          labValues.reportDate == null && medications.isEmpty &&
          clinicalNotes.isEmpty;
    }
    return hasUsefulData && errors.isEmpty;
  }

  factory PulperPreview.fromJson(Map<String, dynamic> j) => PulperPreview(
        batchId:       j['batch_id']      as String,
        documentType:  j['document_type'] as String,
        sourceFormat:  j['source_format'] as String,
        confidence:    (j['confidence']   as num).toDouble(),
        needsReview:   j['needs_review']  as bool,
        glucoseReadings: (j['glucose_readings'] as List? ?? [])
            .map((e) => GlucoseReadingPreview.fromJson(e as Map<String, dynamic>))
            .toList(),
        labValues:     LabValuesPreview.fromJson(
            (j['lab_values'] as Map<String, dynamic>?) ?? {}),
        medications:   (j['medications'] as List? ?? [])
            .map((e) => MedicationPreview.fromJson(e as Map<String, dynamic>))
            .toList(),
        clinicalNotes: j['clinical_notes'] as String? ?? '',
        warnings:      List<String>.from(j['warnings'] ?? []),
        errors:        List<String>.from(j['errors']   ?? []),
        reportedStatistics: ReportedStatisticsPreview.tryFromJson(j['reported_statistics']),
        hasReportedStatisticsPayload: j['reported_statistics'] != null,
      );
}

/// Returned by POST /api/v1/documents/confirm/{batchId}.
class PulperConfirmResult {
  final bool   ok;
  final int?   labReportId;
  final int    glucoseReadingsSaved;
  final int    glucoseDuplicates;
  final List<String> errors;

  const PulperConfirmResult({
    required this.ok,
    this.labReportId,
    required this.glucoseReadingsSaved,
    required this.glucoseDuplicates,
    required this.errors,
  });

  factory PulperConfirmResult.fromJson(Map<String, dynamic> j) =>
      PulperConfirmResult(
        ok:                    j['ok']                      as bool,
        labReportId:           j['lab_report_id']           as int?,
        glucoseReadingsSaved:  (j['glucose_readings_saved'] as num).toInt(),
        glucoseDuplicates:     (j['glucose_duplicates']     as num).toInt(),
        errors:                List<String>.from(j['errors'] ?? []),
      );
}

/// Row from GET /api/v1/documents/
class LabReportSummary {
  final int    id;
  final String documentType;
  final String sourceFormat;
  final String? reportDate;
  final double? hba1cPct;
  final double? fastingGlucoseMgdl;
  final int    glucoseReadingsImported;
  final double confidence;
  final String clinicalNotes;
  final String createdAt;

  const LabReportSummary({
    required this.id,
    required this.documentType,
    required this.sourceFormat,
    this.reportDate,
    this.hba1cPct,
    this.fastingGlucoseMgdl,
    required this.glucoseReadingsImported,
    required this.confidence,
    required this.clinicalNotes,
    required this.createdAt,
  });

  factory LabReportSummary.fromJson(Map<String, dynamic> j) => LabReportSummary(
        id:                       (j['id']   as num).toInt(),
        documentType:              j['document_type']  as String,
        sourceFormat:              j['source_format']  as String,
        reportDate:                j['report_date']    as String?,
        hba1cPct:                 (j['hba1c_pct']      as num?)?.toDouble(),
        fastingGlucoseMgdl:       (j['fasting_glucose_mgdl'] as num?)?.toDouble(),
        glucoseReadingsImported:  (j['glucose_readings_imported'] as num).toInt(),
        confidence:               (j['confidence'] as num).toDouble(),
        clinicalNotes:             j['clinical_notes'] as String? ?? '',
        createdAt:                 j['created_at']    as String,
      );
}
