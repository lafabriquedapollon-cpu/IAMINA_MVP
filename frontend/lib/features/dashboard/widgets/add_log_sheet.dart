import 'dart:async';

import 'package:drift/drift.dart' as drift;
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';
import 'package:record/record.dart';
import 'package:uuid/uuid.dart';

import '../../../core/data/meal_food_catalog.dart';
import '../../../core/data/nutrition_catalog.dart';
import '../../../core/data/ramadan_context.dart';
import '../../../data/drift/database.dart';
import '../../../data/drift/d5_dev_capture.dart';
import '../../../core/domain/glucose_quantity_evidence.dart';
import '../../../l10n/app_localizations.dart';
import '../../../services/api_client.dart';
import '../../../services/consent_service.dart';
import '../../journal/widgets/post_save_receipt.dart';
import 'add_log_view.dart';

/// Accept only finite positive numbers entered by the patient. Do not
/// substitute defaults or silently convert malformed input into a reading.
double? parsePositiveFiniteGlucoseInput(String raw) {
  final value = double.tryParse(raw.trim().replaceAll(',', '.'));
  if (value == null || !value.isFinite || value <= 0) return null;
  return value;
}

/// Keep the existing D22 unit factor. Conversion overflow and unsupported
/// units must fail closed before a patient record is persisted.
double? normalizeFiniteGlucoseMgdl(String raw, String unit) {
  if (unit != 'mg/dL' && unit != 'mmol/L') return null;
  final value = parsePositiveFiniteGlucoseInput(raw);
  if (value == null) return null;
  final converted = unit == 'mmol/L' ? value * 18.0 : value;
  return converted.isFinite && converted > 0 ? converted : null;
}

/// Deterministic entry-safety classification for a single normalized reading.
///
/// Threshold source: American Diabetes Association, Standards of Care in
/// Diabetes—2026, Section 6: level 1 hypoglycemia is <70 and >=54 mg/dL;
/// level 2 hypoglycemia is <54 mg/dL. This function does not diagnose,
/// prescribe, or calculate treatment.
enum GlucoseEntrySafety { level2Low, level1Low, nonLow }

GlucoseEntrySafety classifyGlucoseEntrySafety(double mgdl) {
  if (mgdl < 54) return GlucoseEntrySafety.level2Low;
  if (mgdl < 70) return GlucoseEntrySafety.level1Low;
  return GlucoseEntrySafety.nonLow;
}

/// Focuses the glucose-entry flow on an optional related context.
///
/// Medication intake, including insulin, is intentionally not represented here:
/// Medications is the canonical intake journal. Add Log records a glucose
/// reading and only contextual facts that belong to that reading.
enum AddLogFocus { none, meal, activity }

typedef MealVoicePermissionCheck = Future<bool> Function();
typedef MealVoiceStartStream =
    Future<Stream<Uint8List>> Function(RecordConfig config);
typedef MealVoiceStop = Future<void> Function();
typedef MealVoiceTranscriber =
    Future<String?> Function(Uint8List audioBytes, String mimeType);
typedef MealVoiceStopAndRead = Future<Uint8List> Function();

RecordConfig mealVoiceRecordConfig({required bool isWeb}) => RecordConfig(
  encoder: isWeb ? AudioEncoder.opus : AudioEncoder.aacLc,
  sampleRate: 16000,
  numChannels: 1,
);

String mealVoiceMimeType({required bool isWeb}) =>
    isWeb ? 'audio/webm' : 'audio/mp4';

class AddLogSheet extends StatefulWidget {
  final bool isPage;
  final AddLogFocus focus;
  final D5DevCapture? devCapture;
  final bool requireExplicitUnit;
  final MealVoicePermissionCheck? voicePermissionCheck;
  final MealVoiceStartStream? voiceStartStream;
  final MealVoiceStop? voiceStop;
  final MealVoiceTranscriber? voiceTranscriber;
  final MealVoiceStopAndRead? voiceStopAndRead;

  const AddLogSheet({
    super.key,
    this.isPage = false,
    this.focus = AddLogFocus.none,
    this.devCapture,
    this.requireExplicitUnit = false,
    this.voicePermissionCheck,
    this.voiceStartStream,
    this.voiceStop,
    this.voiceTranscriber,
    this.voiceStopAndRead,
  });

  @override
  AddLogSheetState createState() => AddLogSheetState();
}

class AddLogSheetState extends State<AddLogSheet> {
  // The full-page header shares this guard; it must not route independently.
  Future<void> requestExit() async {
    if (_savedReceipt != null) {
      _close();
      return;
    }
    if (await _confirmLeave(AppLocalizations.of(context)!) && mounted) {
      _close();
    }
  }

  final TextEditingController _glucoseController = TextEditingController();
  // The entry unit changes only this draft; changing it must not mutate the
  // patient's profile preference, legacy target bounds, or recorded readings.
  String? _entryUnit;
  double? _canonicalUnitSwitchMgdl;
  String? _canonicalUnitSwitchText;
  GlucoseQuantityEvidence? _devUnitSwitchEvidence;
  GlucoseQuantityEvidence? _pendingEvidence;

  final TextEditingController _mealNoteController = TextEditingController();
  AudioRecorder? _mealVoiceRecorder;
  final List<Uint8List> _mealVoiceChunks = <Uint8List>[];
  StreamSubscription<Uint8List>? _mealVoiceSubscription;
  bool _mealVoiceRecording = false;
  bool _mealVoiceTranscribing = false;
  final List<String> _selectedMealItemIds = <String>[];
  final Map<String, MealPortionSelection> _mealPortionSelections =
      <String, MealPortionSelection>{};

  String? _glycemicContext;
  String? _mealType;
  DateTime _selectedTime = DateTime.now();
  bool _mealExpanded = false;
  bool _saving = false;
  bool _saveFailed = false;
  String _draftUuid = const Uuid().v4();
  LogEntriesCompanion? _pendingSave;
  PostSaveReceiptData? _pendingReceipt;
  AppDatabase? _pendingDb;
  bool _isSick = false;
  bool _isStressed = false;
  bool _isActive = false;
  bool _badSleep = false;
  PostSaveReceiptData? _savedReceipt;

  @override
  void initState() {
    super.initState();
    _mealExpanded = widget.focus == AddLogFocus.meal;
  }

  @override
  void dispose() {
    unawaited(_mealVoiceSubscription?.cancel() ?? Future<void>.value());
    final recorder = _mealVoiceRecorder;
    if (recorder != null) unawaited(recorder.dispose());
    _glucoseController.dispose();
    _mealNoteController.dispose();
    super.dispose();
  }

  bool get _mealVoiceBusy => _mealVoiceRecording || _mealVoiceTranscribing;

  double? _displayGlucose() =>
      parsePositiveFiniteGlucoseInput(_glucoseController.text);

  GlucoseQuantityEvidence? _devEvidence(String unit) {
    if (_devUnitSwitchEvidence != null &&
        _canonicalUnitSwitchText == _glucoseController.text) {
      return _devUnitSwitchEvidence;
    }
    return D5DevCapture.capture(_glucoseController.text, unit);
  }

  double? _mgdlGlucose(String unit) {
    if (widget.requireExplicitUnit && _entryUnit == null) return null;
    if (widget.devCapture != null) return _devEvidence(unit)?.canonicalMgDl;
    // Validate the selected unit even when the presentation switch cached a
    // previous canonical value. The cache cannot bypass the numeric gate.
    if (unit != 'mg/dL' && unit != 'mmol/L') return null;
    if (_displayGlucose() == null) return null;
    if (_canonicalUnitSwitchMgdl != null &&
        _canonicalUnitSwitchText == _glucoseController.text) {
      final canonical = _canonicalUnitSwitchMgdl!;
      return canonical.isFinite && canonical > 0 ? canonical : null;
    }
    return normalizeFiniteGlucoseMgdl(_glucoseController.text, unit);
  }

  void _setGlucoseFromDial(double mgdl, String unit) {
    if (widget.devCapture != null) {
      // The number shown in the selected unit is the new explicit input.
      // A dial movement is not an invisible higher-precision measurement.
      final factor = GlucoseConversionContract.mgDlPerMmolL;
      final text = unit == 'mmol/L' ? (mgdl / factor).toStringAsFixed(1)
          : mgdl.round().toString();
      setState(() {
        _entryUnit = unit;
        _glucoseController.value = TextEditingValue(text: text,
          selection: TextSelection.collapsed(offset: text.length));
        _devUnitSwitchEvidence = null;
        _canonicalUnitSwitchText = null;
        _canonicalUnitSwitchMgdl = null;
      });
      return;
    }
    final text = unit == 'mmol/L'
        ? (mgdl / 18.0).toStringAsFixed(1)
        : mgdl.round().toString();
    setState(() {
      _glucoseController.value = TextEditingValue(
        text: text,
        selection: TextSelection.collapsed(offset: text.length),
      );
      _canonicalUnitSwitchMgdl = mgdl;
      _canonicalUnitSwitchText = text;
    });
  }

  void _changeEntryUnit(String oldUnit) {
    final next = oldUnit == 'mg/dL' ? 'mmol/L' : 'mg/dL';
    if (widget.devCapture != null) {
      final evidence = _devEvidence(oldUnit);
      final display = evidence == null ? null : D5DevCapture.display(evidence, next);
      setState(() {
        _entryUnit = next;
        _glucoseController.text = display ?? '';
        _devUnitSwitchEvidence = display == null ? null : evidence;
        _canonicalUnitSwitchText = display;
        _canonicalUnitSwitchMgdl = null;
      });
      return;
    }
    final sourceMgdl = _mgdlGlucose(oldUnit);
    setState(() {
      _entryUnit = next;
      if (sourceMgdl != null && sourceMgdl > 0 && sourceMgdl.isFinite) {
        final display = next == 'mmol/L'
            ? (sourceMgdl / 18.0).toStringAsFixed(1)
            : sourceMgdl.round().toString();
        _glucoseController.value = TextEditingValue(
          text: display,
          selection: TextSelection.collapsed(offset: display.length),
        );
        _canonicalUnitSwitchMgdl = sourceMgdl;
        _canonicalUnitSwitchText = display;
      }
    });
  }

  bool get _hasUnsavedData =>
      _glucoseController.text.trim().isNotEmpty ||
      _glycemicContext != null ||
      _mealType != null ||
      _selectedMealItemIds.isNotEmpty ||
      _mealNoteController.text.trim().isNotEmpty ||
      _isSick ||
      _isStressed ||
      _isActive ||
      _badSleep;

  String _voiceCopy(String fr, String en, String ar) {
    final code = Localizations.localeOf(context).languageCode;
    if (code == 'ar') return ar;
    if (code == 'en') return en;
    return fr;
  }

  AudioRecorder get _defaultMealVoiceRecorder =>
      _mealVoiceRecorder ??= AudioRecorder();

  Future<bool> _hasMealVoicePermission() async {
    final check = widget.voicePermissionCheck;
    return check != null
        ? check()
        : _defaultMealVoiceRecorder.hasPermission();
  }

  Future<Stream<Uint8List>> _startMealVoiceStream(RecordConfig config) {
    final start = widget.voiceStartStream;
    return start != null
        ? start(config)
        : _defaultMealVoiceRecorder.startStream(config);
  }

  Future<void> _stopMealVoiceRecorder() async {
    final stop = widget.voiceStop;
    if (stop != null) {
      await stop();
      return;
    }
    await _mealVoiceRecorder?.stop();
  }

  Future<String?> _transcribeMealVoice(
    Uint8List audioBytes,
    String mimeType,
  ) {
    final transcriber = widget.voiceTranscriber;
    return transcriber != null
        ? transcriber(audioBytes, mimeType)
        : ApiClient().transcribeAudio(audioBytes, mimeType);
  }

  Future<void> _toggleMealVoice() async {
    if (_mealVoiceTranscribing) return;
    if (_mealVoiceRecording) {
      await _stopAndTranscribeMealVoice();
      return;
    }
    await _startMealVoice();
  }

  Future<void> _startMealVoice() async {
    try {
      if (!kIsWeb && !await _hasMealVoicePermission()) {
        if (mounted) {
          _message(
            _voiceCopy(
              'Accès au micro refusé. Vérifie les permissions.',
              'Microphone access was denied. Check your permissions.',
              'تم رفض الوصول إلى الميكروفون. تحقّق من الأذونات.',
            ),
          );
        }
        return;
      }

      await _mealVoiceSubscription?.cancel();
      _mealVoiceSubscription = null;
      _mealVoiceChunks.clear();

      final stream = await _startMealVoiceStream(
        mealVoiceRecordConfig(isWeb: kIsWeb),
      );
      if (widget.voiceStopAndRead == null) {
        _mealVoiceSubscription = stream.listen(
          _mealVoiceChunks.add,
          onError: (_) {
            if (!mounted) return;
            _mealVoiceChunks.clear();
            unawaited(_stopMealVoiceRecorder());
            setState(() => _mealVoiceRecording = false);
            _message(
              _voiceCopy(
                'Le micro a rencontré une erreur. Réessaie.',
                'The microphone encountered an error. Try again.',
                'حدث خطأ في الميكروفون. حاول مجددًا.',
              ),
            );
          },
        );
      }

      if (mounted) setState(() => _mealVoiceRecording = true);
    } catch (_) {
      if (!mounted) return;
      _mealVoiceChunks.clear();
      setState(() => _mealVoiceRecording = false);
      _message(
        _voiceCopy(
          'Impossible de démarrer le micro. Vérifie les permissions.',
          'Unable to start the microphone. Check your permissions.',
          'تعذر تشغيل الميكروفون. تحقّق من الأذونات.',
        ),
      );
    }
  }

  Future<void> _stopAndTranscribeMealVoice() async {
    try {
      final injectedStopAndRead = widget.voiceStopAndRead;
      late final Uint8List audioBytes;
      if (injectedStopAndRead != null) {
        audioBytes = await injectedStopAndRead();
        await _mealVoiceSubscription?.cancel();
        _mealVoiceSubscription = null;
        _mealVoiceChunks.clear();
      } else {
        await _stopMealVoiceRecorder();
        await _mealVoiceSubscription?.cancel();
        _mealVoiceSubscription = null;

        final totalLength = _mealVoiceChunks.fold<int>(
          0,
          (total, chunk) => total + chunk.length,
        );
        audioBytes = Uint8List(totalLength);
        var offset = 0;
        for (final chunk in _mealVoiceChunks) {
          audioBytes.setRange(offset, offset + chunk.length, chunk);
          offset += chunk.length;
        }
        _mealVoiceChunks.clear();
      }

      if (!mounted) return;
      setState(() {
        _mealVoiceRecording = false;
        _mealVoiceTranscribing = true;
      });

      if (audioBytes.isEmpty) {
        if (!mounted) return;
        setState(() => _mealVoiceTranscribing = false);
        _message(
          _voiceCopy(
            'Aucun son détecté. Réessaie.',
            'No audio was detected. Try again.',
            'لم يتم اكتشاف صوت. حاول مجددًا.',
          ),
        );
        return;
      }

      final transcript = await _transcribeMealVoice(
        audioBytes,
        mealVoiceMimeType(isWeb: kIsWeb),
      );
      if (!mounted) return;

      final cleanTranscript = transcript?.trim() ?? '';
      if (cleanTranscript.isEmpty) {
        _message(
          _voiceCopy(
            'La transcription est indisponible. Réessaie.',
            'Transcription is unavailable. Try again.',
            'النسخ الصوتي غير متاح. حاول مجددًا.',
          ),
        );
      } else {
        final current = _mealNoteController.text.trimRight();
        final next = current.isEmpty
            ? cleanTranscript
            : '$current $cleanTranscript';
        _mealNoteController.value = TextEditingValue(
          text: next,
          selection: TextSelection.collapsed(offset: next.length),
        );
      }

      setState(() => _mealVoiceTranscribing = false);
    } catch (_) {
      if (!mounted) return;
      _mealVoiceChunks.clear();
      setState(() {
        _mealVoiceRecording = false;
        _mealVoiceTranscribing = false;
      });
      _message(
        _voiceCopy(
          'La dictée vocale a échoué. Réessaie.',
          'Voice dictation failed. Try again.',
          'فشل الإملاء الصوتي. حاول مجددًا.',
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final db = context.read<AppDatabase>();
    final profile = context.watch<PatientProfileData?>();
    final consent = context.watch<ConsentService?>();
    final unit = _entryUnit ?? profile?.unitPreference ?? 'mg/dL';
    final l10n = AppLocalizations.of(context)!;

    final savedReceipt = _savedReceipt;
    if (savedReceipt != null) {
      return PostSaveReceipt(
        key: const Key('post-save-receipt'),
        data: savedReceipt,
        onViewJournal: _openJournal,
        onAddAnother: () => setState(() => _savedReceipt = null),
        onDone: _close,
      );
    }

    final ramadanActive =
        shouldApplyRamadanProfileContext(isWeb: kIsWeb) &&
        isRamadanProfileDate(
      _selectedTime,
      profile?.ramadanStartDate,
      profile?.ramadanEndDate,
    );
    final mealTypes = mealTypesForSurfaceDate(
      _selectedTime,
      profile?.ramadanStartDate,
      profile?.ramadanEndDate,
      isWeb: kIsWeb,
    );

    final primaryEvent = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        if (widget.requireExplicitUnit) ...[
          Text(_voiceCopy('Unité affichée par ton appareil', 'Unit shown by your meter', 'الوحدة الظاهرة على جهاز القياس'),
            style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
          const SizedBox(height: 8),
          Wrap(spacing: 8, runSpacing: 8, children: [
            for (final choice in ['mg/dL', 'mmol/L'])
              ChoiceChip(
                key: Key(choice == 'mg/dL' ? 'handoff-unit-mg' : 'handoff-unit-mmol'),
                label: Text(choice, textDirection: TextDirection.ltr),
                labelPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                materialTapTargetSize: MaterialTapTargetSize.padded,
                selected: _entryUnit == choice,
                onSelected: (_) {
                  if (_entryUnit == choice || _saving || _pendingSave != null) return;
                  setState(() {
                    _entryUnit = choice;
                    _glucoseController.clear();
                    _devUnitSwitchEvidence = null;
                    _canonicalUnitSwitchMgdl = null;
                    _canonicalUnitSwitchText = null;
                  });
                },
              ),
          ]),
          Text(_voiceCopy(
            'Si ton appareil affiche une autre unité, ne convertis pas la valeur ici.',
            'If your meter shows another unit, do not convert the value here.',
            'إذا أظهر جهازك وحدة أخرى، فلا تحوّل القيمة هنا.',
          )),
          const SizedBox(height: 12),
        ],
        if (!widget.requireExplicitUnit || _entryUnit != null)
        AddLogGlucoseCard(
          controller: _glucoseController,
          unit: unit,
          mgdl: _mgdlGlucose(unit),
          conversionFactor: widget.devCapture == null ? 18.0 : GlucoseConversionContract.mgDlPerMmolL,
          onChanged: (_) => setState(() {
            if (widget.devCapture != null) _entryUnit = unit;
            _devUnitSwitchEvidence = null;
            _canonicalUnitSwitchMgdl = null;
            _canonicalUnitSwitchText = null;
          }),
          onValueSelected: (mgdl) => _setGlucoseFromDial(mgdl, unit),
          onToggleUnit: widget.requireExplicitUnit ? null : () => _changeEntryUnit(unit),
        ),
        const SizedBox(height: 18),
        AddLogMeasurementContext(
          selected: _glycemicContext,
          onChanged: (value) => setState(() => _glycemicContext = value),
        ),
        const SizedBox(height: 18),
        AddLogMealCapture(
          expanded: _mealExpanded,
          ramadanActive: ramadanActive,
          mealTypes: mealTypes,
          selectedMealType: _mealType,
          selectedMealItemIds: _selectedMealItemIds,
          mealPortionSelections: _mealPortionSelections,
          mealNoteController: _mealNoteController,
          canUsePhotoRecognition: consent?.hasConsent ?? false,
          voiceRecording: _mealVoiceRecording,
          voiceTranscribing: _mealVoiceTranscribing,
          onVoiceToggle: _toggleMealVoice,
          onExpand: () => setState(() => _mealExpanded = true),
          onRemove: _mealVoiceBusy
              ? null
              : () => setState(() {
                  _mealExpanded = false;
                  _mealType = null;
                  _selectedMealItemIds.clear();
                  _mealPortionSelections.clear();
                  _mealNoteController.clear();
                }),
          onMealTypeChanged: (value) => setState(() => _mealType = value),
          onSelectedMealItemIdsChanged: (ids) => setState(() {
            _selectedMealItemIds
              ..clear()
              ..addAll(ids);
            _mealPortionSelections.removeWhere(
              (foodId, _) => !ids.contains(foodId),
            );
          }),
          onPortionsChanged: (next) => setState(() {
            _mealPortionSelections
              ..clear()
              ..addAll(next);
          }),
        ),
      ],
    );

    final detailsCard = AddLogDetailsCard(
      timeLabel: addLogTimeLabel(l10n, _selectedTime),
      onPickDateTime: _pickDateTime,
      isSick: _isSick,
      isStressed: _isStressed,
      isActive: _isActive,
      badSleep: _badSleep,
      onSickChanged: (value) => setState(() => _isSick = value),
      onStressedChanged: (value) => setState(() => _isStressed = value),
      onActiveChanged: (value) => setState(() => _isActive = value),
      onBadSleepChanged: (value) => setState(() => _badSleep = value),
    );

    final frozen = _saving || _pendingSave != null;
    final sessionChanged = _pendingDb != null && !identical(_pendingDb, db);
    final retrying = _pendingSave != null;
    final saveNotice = sessionChanged
        ? _voiceCopy(
            'Session modifiée. Enregistrement refusé.',
            'Session changed. Save refused.',
            'تغيرت الجلسة. تم رفض الحفظ.',
          )
        : _saveFailed
            ? _voiceCopy(
                'Enregistrement non confirmé. Réessaie sans modifier la mesure.',
                'Save not confirmed. Retry without changing the reading.',
                'لم يتم تأكيد الحفظ. أعد المحاولة دون تغيير القياس.',
              )
            : null;
    Widget freeze(Widget child) => ExcludeFocus(
      excluding: frozen,
      child: AbsorbPointer(absorbing: frozen, child: child),
    );
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) async {
        if (didPop) return;
        await requestExit();
      },
      child: AddLogSurface(
        isPage: widget.isPage,
        onBack: requestExit,
        primaryEvent: freeze(primaryEvent),
        detailsCard: freeze(detailsCard),
        saveBar: AddLogSaveBar(
          saving: _saving,
          enabled: !sessionChanged &&
              (retrying || (_mgdlGlucose(unit) != null && !_mealVoiceBusy)),
          notice: saveNotice,
          retryLabel: retrying
              ? _voiceCopy('Réessayer', 'Retry', 'إعادة المحاولة')
              : null,
          onSave: () => _saveLog(db, unit, l10n),
        ),
      ),
    );
  }

  Future<void> _pickDateTime() async {
    final date = await showDatePicker(
      context: context,
      initialDate: _selectedTime,
      firstDate: DateTime.now().subtract(const Duration(days: 90)),
      lastDate: DateTime.now(),
    );
    if (date == null || !mounted) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(_selectedTime),
    );
    if (time == null || !mounted) return;
    final profile = context.read<PatientProfileData?>();
    setState(() {
      _selectedTime = DateTime(
        date.year,
        date.month,
        date.day,
        time.hour,
        time.minute,
      );
      final allowed = mealTypesForSurfaceDate(
        _selectedTime,
        profile?.ramadanStartDate,
        profile?.ramadanEndDate,
        isWeb: kIsWeb,
      );
      if (_mealType != null && !allowed.contains(_mealType)) {
        _mealType = null;
      }
    });
  }

  Future<bool> _confirmLowGlucose(double mgdl, AppLocalizations l10n) async {
    final band = _pendingEvidence == null ? null : D5DevCapture.boundary(_pendingEvidence!).band;
    final level = band == null ? classifyGlucoseEntrySafety(mgdl)
        : band == 'L2' ? GlucoseEntrySafety.level2Low
        : band == 'L1' ? GlucoseEntrySafety.level1Low : GlucoseEntrySafety.nonLow;
    if (level == GlucoseEntrySafety.nonLow) return true;

    final level2 = level == GlucoseEntrySafety.level2Low;
    final proceed = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (dialogContext) => AlertDialog(
        key: Key(level2 ? 'level2-low-dialog' : 'level1-low-dialog'),
        title: Text(level2 ? l10n.journalVeryLowTitle : l10n.journalLowTitle),
        content: Text(
          level2 ? l10n.journalVeryLowSafety : l10n.journalLowSafety,
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: Text(l10n.journalBackToEntry),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: Text(l10n.journalSaveAnyway),
          ),
        ],
      ),
    );
    return proceed == true;
  }

  Future<void> _saveLog(
    AppDatabase db,
    String unit,
    AppLocalizations l10n,
  ) async {
    if (_saving || _savedReceipt != null) return;
    if (_pendingDb != null && !identical(_pendingDb, db)) {
      // The current session cannot reconcile a different database's draft.
      // The inline notice is rendered from the session mismatch.
      return;
    }
    if (_mealVoiceBusy) {
      _message(
        _voiceCopy(
          'Termine la dictée avant d’enregistrer.',
          'Finish voice dictation before saving.',
          'أكمل الإملاء الصوتي قبل الحفظ.',
        ),
      );
      return;
    }

    // Acquire the lock synchronously before any confirmation or database await.
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() {
      _saving = true;
      _saveFailed = false;
    });
    try {
      if (_pendingSave == null) {
        if (widget.requireExplicitUnit && (_entryUnit == null || _entryUnit != unit)) return;
        final dev = widget.devCapture;
        if (dev != null && !dev.matches(db)) return;
        final evidence = dev == null ? null : _devEvidence(unit);
        if (dev != null && evidence == null) {
          _message(l10n.journalInvalidGlucose);
          return;
        }
        final projection = evidence == null ? null : D5DevCapture.display(evidence, unit);
        final glucose = projection == null ? _displayGlucose() : double.tryParse(projection);
        final mgdl = evidence?.canonicalMgDl ?? _mgdlGlucose(unit);
        if (glucose == null ||
            !glucose.isFinite ||
            mgdl == null ||
            !mgdl.isFinite ||
            mgdl <= 0) {
          _message(l10n.journalInvalidGlucose);
          return;
        }
        final note = _mealNoteController.text.trim();
        final snapshot = LogEntriesCompanion.insert(
          createdAt: DateTime.now(),
          bloodSugar: mgdl,
          insulinUnits: const drift.Value(null),
          glycemicContext: drift.Value(_glycemicContext),
          mealType: drift.Value(_mealType),
          mealDescription: drift.Value(note.isEmpty ? null : note),
          mealItemsJson: drift.Value(
            encodeMealItemIds(_selectedMealItemIds),
          ),
          mealPortionsJson: drift.Value(
            encodeMealPortionSelections(_mealPortionSelections.values),
          ),
          clientUuid: _draftUuid,
          loggedAt: drift.Value(_selectedTime),
          isSick: drift.Value(_isSick),
          isStressed: drift.Value(_isStressed),
          isTired: const drift.Value(false),
          isActive: drift.Value(_isActive),
          sleepQuality: drift.Value(_badSleep ? 'bad' : null),
          fatigueLevel: const drift.Value(null),
        );
        final receipt = PostSaveReceiptData(
          glucose: glucose,
          glucoseText: projection,
          unit: unit,
          timeLabel: addLogTimeLabel(l10n, _selectedTime),
          measurementContextLabel: _glycemicContext == null
              ? null
              : addLogContextLabel(l10n, _glycemicContext!),
          mealTypeLabel: _mealType == null
              ? null
              : addLogMealLabel(l10n, _mealType!),
          additionalContextLabels: <String>[
            if (_isSick) l10n.journalSick,
            if (_isStressed) l10n.journalUnusualStress,
            if (_isActive) l10n.journalPhysicalActivity,
            if (_badSleep) l10n.journalPoorSleep,
          ],
        );
 
        _pendingEvidence = evidence;
        if (!await _confirmLowGlucose(mgdl, l10n) || !mounted) {
          _pendingEvidence = null;
          return;
        }
        if (!identical(context.read<AppDatabase>(), db)) return;
        _pendingSave = snapshot;
        _pendingReceipt = receipt;
        _pendingDb = db;
      }

      // A lost acknowledgement retains exactly the same immutable snapshot.
      // A retry may not select another database or create a new UUID.
      if (!mounted || !identical(context.read<AppDatabase>(), db) ||
          !identical(_pendingDb, db)) {
        return;
      }
      final dev = widget.devCapture;
      if (_pendingEvidence != null) {
        if (dev == null || !dev.matches(db)) return; // never fall back to legacy
        await dev.save(db, _pendingSave!, _pendingEvidence!);
      } else {
        if (dev != null) return;
        await db.saveManualLogOnce(_pendingSave!);
      }
      if (!mounted || !identical(context.read<AppDatabase>(), db)) return;
      final receipt = _pendingReceipt!;
      _clearDraftForNextEntry();
      setState(() => _savedReceipt = receipt);
      unawaited(HapticFeedback.mediumImpact());
    } catch (_) {
      if (mounted && identical(context.read<AppDatabase>(), db)) {
        setState(() => _saveFailed = true);
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  void _clearDraftForNextEntry() {
    _saveFailed = false;
    _pendingSave = null;
    _pendingEvidence = null;
    _devUnitSwitchEvidence = null;
    _pendingReceipt = null;
    _pendingDb = null;
    _draftUuid = const Uuid().v4();
    if (widget.requireExplicitUnit) _entryUnit = null;
    _glucoseController.clear();
    _canonicalUnitSwitchMgdl = null;
    _canonicalUnitSwitchText = null;
    _mealNoteController.clear();
    _selectedMealItemIds.clear();
    _mealPortionSelections.clear();
    _glycemicContext = null;
    _mealType = null;
    _selectedTime = DateTime.now();
    _mealExpanded = false;
    _isSick = false;
    _isStressed = false;
    _isActive = false;
    _badSleep = false;
  }

  Future<void> _openJournal() async {
    final router = GoRouter.of(context);
    if (!widget.isPage) {
      await Navigator.maybePop(context);
    }
    router.go('/journal');
  }

  void _message(String text) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(text), behavior: SnackBarBehavior.floating),
    );
  }

  Future<bool> _confirmLeave(AppLocalizations l10n) async {
    if (_saving) return false;
    if (_mealVoiceBusy) {
      _message(
        _voiceCopy(
          'Termine la dictée avant de quitter.',
          'Finish voice dictation before leaving.',
          'أكمل الإملاء الصوتي قبل المغادرة.',
        ),
      );
      return false;
    }
    if (!_hasUnsavedData && _pendingSave == null) return true;
    final leave = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(l10n.journalDiscardTitle),
        content: Text(_pendingSave == null ? l10n.journalDiscardBody : _voiceCopy(
          'La sauvegarde a peut-être abouti. Vérifie le journal avant de saisir à nouveau cette mesure.',
          'The save may have completed. Check the journal before entering this reading again.',
          'ربما اكتمل الحفظ. تحقق من السجل قبل إدخال هذا القياس مجددًا.',
        )),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: Text(l10n.journalContinueEditing),
          ),
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: Text(l10n.journalDiscard),
          ),
        ],
      ),
    );
    return leave == true && !_saving;
  }

  void _close() {
    if (_saving) return;
    if (widget.isPage) {
      GoRouter.of(context).go('/dashboard');
    } else {
      Navigator.maybePop(context);
    }
  }
}
