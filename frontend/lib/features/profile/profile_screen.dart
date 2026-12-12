import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';
import 'package:drift/drift.dart' as drift;
import '../../core/theme/amina_visual_language.dart';
import '../../core/theme/app_theme.dart';
import '../../core/data/ramadan_context.dart' show shouldApplyRamadanProfileContext;
export '../../core/data/ramadan_context.dart' show kWebRamadanUiEnabled;
import '../../core/widgets/amina_text_field.dart';
import '../../core/widgets/responsive_content_surface.dart';
import '../../core/widgets/mobile_page_header.dart';
import '../../core/widgets/first_use_panel.dart';
import '../../l10n/audited_page_copy.dart';
import '../../data/drift/database.dart';
import '../../data/drift/patient_treatment_declaration_store.dart';
import '../../services/auth_service.dart';
import '../../services/w01_revocation_probe.dart';
import '../../services/app_lock_service.dart';
import '../../services/api_client.dart';
import '../../services/consent_service.dart';
import '../../services/consent_evidence_store.dart';
import '../../services/d7_consent_withdrawal.dart';
import '../../services/locale_preference_service.dart';
import '../../services/sync_service.dart';
import 'd3_profile_preferences_tile.dart';
import '../../services/d3_preferences_access.dart';
import 'medical_treatment_declaration_v1.dart';
import 'medical_treatment_multi_selector.dart';

part 'profile_screen_presentation.dart';

// D21: hide the Ramadan controls in Web only, retaining persisted intervals.
bool shouldShowRamadanProfileSection({required bool isWeb}) =>
    shouldApplyRamadanProfileContext(isWeb: isWeb);

String _profileUiText(
  BuildContext context, {
  required String fr,
  required String en,
  required String ar,
}) {
  return switch (Localizations.localeOf(context).languageCode) {
    'fr' => fr,
    'ar' => ar,
    _ => en,
  };
}

// Gate A: the legacy target validator is intentionally unavailable.
// ignore: unused_element
String _profileValidationMessage(BuildContext context) {
  final code = Localizations.localeOf(context).languageCode;
  if (code == 'ar') {
    return 'أدخل نطاق غلوكوز صالحًا. يمكنك إضافة نوع السكري والعلاج لاحقًا.';
  }
  if (code == 'en') {
    return 'Enter a valid glucose range. Diagnosis and treatment can be added later.';
  }
  return 'Saisissez une plage glycémique valide. Le diagnostic et le traitement peuvent être ajoutés plus tard.';
}

bool shouldShowReturningCountryPrompt({
  required bool hasProfile,
  required bool preferenceLoaded,
  required String? confirmedCountry,
  required bool dismissed,
}) =>
    hasProfile && preferenceLoaded && confirmedCountry == null && !dismissed;

/// Do not claim remote confirmation while treatment data is pending or in conflict.
bool d7ProfileSaveCanShowConfirmed({
  required bool mirrorConfirmed,
  required String? treatmentSyncStatus,
}) =>
    mirrorConfirmed &&
    (treatmentSyncStatus == null || treatmentSyncStatus == 'confirmed');

class ProfileScreen extends StatefulWidget {
  const ProfileScreen({super.key});

  @override
  State<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends State<ProfileScreen> {
  final _targetLowController = TextEditingController();
  final _targetHighController = TextEditingController();
  // No target source, owner attestation or authorization in Drift v12.
  bool get _d22TargetsEditable => false;
  String? _diabetesType;
  String? _treatment; // legacy clinical scalar stays unchanged
  D7TreatmentDeclaration _declaredTreatments = D7TreatmentDeclaration.later();
  bool _treatmentTouched = false;
  bool _treatmentConflict = false;
  bool _resolvingTreatmentConflict = false;
  String _unit = 'mg/dL';
  bool _hasPersistedProfile = false;
  bool _countryReminderDismissed = false;
  DateTime? _ramadanStartDate;
  DateTime? _ramadanEndDate;
  bool _savingRamadan = false;
  bool _savingLockPreference = false;
  bool _withdrawingConsent = false;
  bool _w01ProbeRunning = false;

  // Fail closed when no clinical transport provider is mounted (e.g. offline
  // pilot widget tests). The remote conflict action stays unavailable until
  // a separately governed clinical-sync capability is explicitly enabled.
  bool get _canResolveRemoteTreatmentConflict =>
      context.read<ApiClient?>()?.canSyncClinicalData ?? false;

  void _setPresentationState(VoidCallback fn) => setState(fn);

  @override
  void initState() {
    super.initState();
    _loadProfile();
  }

  void _loadProfile() async {
    final db = context.read<AppDatabase>();
    final profile = await db.getProfileForLocalUserId(db.activeProfileRowId);
    if (profile != null) {
      if (!mounted) return;
      setState(() {
        _hasPersistedProfile = true;
        _diabetesType = profile.diabetesType;
        _treatment = profile.treatment;
        _unit = profile.unitPreference;
        // Never expose legacy numeric bounds as editable targets.
        _ramadanStartDate = profile.ramadanStartDate;
        _ramadanEndDate = profile.ramadanEndDate;
      });
    }
    if (db.patientVaultScope != null) {
      final record = await PatientTreatmentDeclarationStore(db).read();
      if (!mounted || record == null) return;
      final status = D7TreatmentStatus.values.firstWhere(
        (value) => d7StateCode(value) == record.state,
      );
      setState(() {
        _declaredTreatments = D7TreatmentDeclaration(status, record.codes);
        _treatmentConflict = record.syncStatus == 'conflict';
      });
    }
  }

  @override
  Widget build(BuildContext context) => _buildPresentation(context);


  Future<void> _pickRamadanDate({required bool start}) async {
    final initial = start
        ? (_ramadanStartDate ?? DateTime.now())
        : (_ramadanEndDate ?? _ramadanStartDate ?? DateTime.now());
    final picked = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(2020),
      lastDate: DateTime(2035, 12, 31),
    );
    if (picked == null || !mounted) return;
    setState(() {
      if (start) {
        _ramadanStartDate = DateTime(picked.year, picked.month, picked.day);
      } else {
        _ramadanEndDate = DateTime(picked.year, picked.month, picked.day);
      }
    });
  }

  Future<void> _saveRamadanPeriod(AppLocalizations l10n) async {
    final start = _ramadanStartDate;
    final end = _ramadanEndDate;
    if ((start == null) != (end == null)) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(l10n.ramadanNeedsBothDates)));
      return;
    }
    if (start != null && end != null && start.isAfter(end)) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(l10n.ramadanDateOrderError)));
      return;
    }

    setState(() => _savingRamadan = true);
    try {
      final db = context.read<AppDatabase>();
      final api = context.read<ApiClient>();
      final localSaved = await db.setRamadanPeriod(start: start, end: end);
      final serverSaved = await api.patchProfile({
        'ramadan_start_date': start == null ? null : _apiDate(start),
        'ramadan_end_date': end == null ? null : _apiDate(end),
      });
      if (!mounted) return;
      if (localSaved) setState(() => _hasPersistedProfile = true);

      late final String message;
      late final Color backgroundColor;
      if (localSaved && serverSaved) {
        message = l10n.ramadanSaved;
        backgroundColor = AminaTheme.successEmerald;
      } else if (localSaved) {
        message = l10n.ramadanSavedLocalOnly;
        backgroundColor = AminaTheme.warningOrange;
      } else if (serverSaved) {
        message = l10n.ramadanSavedServerOnly;
        backgroundColor = AminaTheme.warningOrange;
      } else {
        message = l10n.ramadanSaveFailed;
        backgroundColor = AminaTheme.dangerFg;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(message),
          backgroundColor: backgroundColor,
          behavior: SnackBarBehavior.floating,
        ),
      );
    } finally {
      if (mounted) setState(() => _savingRamadan = false);
    }
  }


  String _apiDate(DateTime value) {
    final mm = value.month.toString().padLeft(2, '0');
    final dd = value.day.toString().padLeft(2, '0');
    return '${value.year}-$mm-$dd';
  }


  Future<void> _changeAppLockPreference() async {
    if (_savingLockPreference) return;
    final lock = context.read<AppLockService>();
    final disabling = lock.isConfigured && !lock.isExplicitlySkipped;
    // Web plaintext medical vaults cannot have their last application lock
    // disabled until an independently certified encrypted-vault cutover.
    if (lock.recoveryRequired ||
        (disabling && !lock.canOptOutOfAppLock)) return;
    final question = disabling
        ? _profileUiText(context,
            fr: 'Désactiver le verrouillage pour ce profil ? Une nouvelle vérification sera exigée. Toute personne ayant accès à ce navigateur pourra consulter vos données de santé locales. La synchronisation clinique demeure suspendue sans verrouillage actif.',
            en: 'Disable the lock for this profile? Fresh verification is required. Anyone using this browser could read your local health data. Clinical sync stays paused without an active lock.',
            ar: 'هل تريد إيقاف القفل لهذا الملف؟ ستُطلب مصادقة جديدة. قد يتمكن أي مستخدم لهذا المتصفح من قراءة بياناتك الصحية المحلية.')
        : _profileUiText(context,
            fr: 'Activer le verrouillage de ce profil ? Une vérification ou une nouvelle configuration sera demandée.',
            en: 'Enable the lock for this profile? You will be asked to verify or set up the device lock.',
            ar: 'هل تريد تفعيل القفل لهذا الملف؟ ستُطلب مصادقة أو إعداد حماية جديدة.');
    final approved = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(_profileUiText(context,
            fr: 'Protection du profil', en: 'Profile protection',
            ar: 'حماية الملف الشخصي')),
        content: Text(question),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: Text(_profileUiText(context,
                fr: 'Annuler', en: 'Cancel', ar: 'إلغاء')),
          ),
          FilledButton(
            key: const Key('d30-confirm-profile-lock-choice'),
            onPressed: () => Navigator.pop(dialogContext, true),
            child: Text(_profileUiText(context,
                fr: 'Confirmer', en: 'Confirm', ar: 'تأكيد')),
          ),
        ],
      ),
    );
    if (approved != true || !mounted) return;
    setState(() => _savingLockPreference = true);
    try {
      if (disabling) {
        await lock.disableForCurrentVault();
      } else if (lock.isExplicitlySkipped) {
        await lock.enableForCurrentVault();
      } else {
        await lock.configure();
      }
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(_profileUiText(context,
          fr: disabling ? 'Verrouillage désactivé pour ce profil.' : 'Verrouillage activé.',
          en: disabling ? 'Lock disabled for this profile.' : 'Lock enabled.',
          ar: disabling ? 'تم إيقاف القفل لهذا الملف.' : 'تم تفعيل القفل.',
        )),
      ));
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(_profileUiText(context,
          fr: 'Modification refusée : vérification ou accès au coffre non validé.',
          en: 'Change denied: verification or vault access could not be confirmed.',
          ar: 'تم رفض التغيير: تعذر تأكيد المصادقة أو الوصول إلى الخزنة.',
        )),
      ));
    } finally {
      if (mounted) setState(() => _savingLockPreference = false);
    }
  }

  Future<void> _runW01RevocationCheck() async {
    if (!kIsWeb || !kW01RevocationProbeEnabled || _w01ProbeRunning) return;
    final auth = context.read<AuthService>();
    final lock = context.read<AppLockService>();
    if (!auth.hasRemoteApiCredential ||
        auth.isAuditSession ||
        (!lock.isUnlocked && !lock.isExplicitlySkipped)) return;
    final proceed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(_profileUiText(context,
          fr: 'Test de révocation W01',
          en: 'W01 session revocation test',
          ar: 'اختبار إبطال الجلسة W01',
        )),
        content: Text(_profileUiText(context,
          fr: 'Réservé aux comptes synthétiques. Le test lit le Journal sans le modifier, révoque votre jeton puis vérifie son refus. Il fermera votre session.',
          en: 'Synthetic accounts only. The test reads but never changes the Journal, revokes your token and verifies rejection. You will be signed out.',
          ar: 'للحسابات التجريبية فقط. يقرأ الاختبار السجل دون تغييره ويتحقق من إبطال الرمز ثم يسجل خروجك.',
        )),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: Text(_profileUiText(context,
              fr: 'Annuler', en: 'Cancel', ar: 'إلغاء')),
          ),
          FilledButton(
            key: const Key('w01-revocation-confirm'),
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: Text(_profileUiText(context,
              fr: 'Tester et me déconnecter',
              en: 'Test and sign out',
              ar: 'اختبار وتسجيل الخروج',
            )),
          ),
        ],
      ),
    );
    if (proceed != true || !mounted) return;

    setState(() => _w01ProbeRunning = true);
    final router = GoRouter.of(context);
    W01RevocationProbeResult result;
    try {
      // No bearer is ever inserted into UI state, a URL, a log or storage.
      final bearer = await auth.getIdToken();
      result = await runW01RevocationProbe(
        bearer: bearer,
        baseUrl: kAuthBaseUrl,
      );
    } catch (_) {
      result = const W01RevocationProbeResult(
        failureCode: 'diagnostic_unavailable',
      );
    }
    // No token in notice; the three HTTP codes alone are retained in memory.
    w01RevocationProbeNotice.value = result;
    try {
      await auth.signOut();
    } catch (_) {
      w01RevocationProbeNotice.value = result.withCleanupFailure();
    }
    if (mounted) {
      setState(() => _w01ProbeRunning = false);
      router.go('/login');
    }
  }

  void _confirmSignOut() {
    final l10n = AppLocalizations.of(context)!;
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      backgroundColor: Colors.transparent,
      builder: (_) => SingleChildScrollView(
        child: Container(
          padding: const EdgeInsetsDirectional.fromSTEB(24, 20, 24, 40),
          decoration: BoxDecoration(
            color: AminaVisualLanguage.cardSurface(context),
            borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                width: 36,
                height: 4,
                decoration: BoxDecoration(
                  color: AminaVisualLanguage.controlBorder(context),
                  borderRadius: BorderRadius.circular(100),
                ),
              ),
              const SizedBox(height: 20),
              Container(
                width: 52,
                height: 52,
                decoration: BoxDecoration(
                  color: AminaTheme.dangerBg,
                  borderRadius: BorderRadius.circular(16),
                ),
                child: const Icon(
                  Icons.logout,
                  color: AminaTheme.dangerFg,
                  size: 24,
                ),
              ),
              const SizedBox(height: 16),
              Text(
                l10n.signOutConfirmTitle,
                style: TextStyle(
                  fontSize: 17,
                  fontWeight: FontWeight.w700,
                  color: AminaVisualLanguage.primaryText(context),
                ),
              ),
              const SizedBox(height: 8),
              Text(
                l10n.signOutConfirmBody,
                textAlign: TextAlign.center,
                style: TextStyle(
                  fontSize: 13,
                  color: AminaVisualLanguage.secondary(context),
                  height: 1.5,
                ),
              ),
              const SizedBox(height: 24),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton(
                      onPressed: () => Navigator.pop(context),
                      style: OutlinedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(vertical: 14),
                        side: BorderSide(color: AminaVisualLanguage.controlBorder(context)),
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(12),
                        ),
                      ),
                      child: Text(
                        l10n.cancel,
                        style: TextStyle(
                          color: AminaVisualLanguage.primaryText(context),
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: FilledButton(
                      onPressed: () async {
                        // Capture everything before the async gap
                        final auth = context.read<AuthService>();
                        final router = GoRouter.of(context);
                        Navigator.pop(context);
                        await auth.signOut();
                        router.go('/login');
                      },
                      style: FilledButton.styleFrom(
                        backgroundColor: AminaTheme.dangerFg,
                        padding: const EdgeInsets.symmetric(vertical: 14),
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(12),
                        ),
                      ),
                      child: Text(
                        l10n.confirmSignOut,
                        style: const TextStyle(fontWeight: FontWeight.w600),
                      ),
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  void _confirmWithdrawConsent(AppLocalizations l10n) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (sheetCtx) => Container(
        decoration: BoxDecoration(
          color: Theme.of(context).scaffoldBackgroundColor,
          borderRadius: const BorderRadius.vertical(top: Radius.circular(24)),
        ),
        padding: const EdgeInsetsDirectional.fromSTEB(24, 16, 24, 36),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 40,
              height: 4,
              decoration: BoxDecoration(
                color: AminaVisualLanguage.controlBorder(context),
                borderRadius: BorderRadius.circular(2),
              ),
            ),
            const SizedBox(height: 20),
            Container(
              width: 52,
              height: 52,
              decoration: BoxDecoration(
                color: AminaTheme.dangerBg,
                borderRadius: BorderRadius.circular(16),
              ),
              child: const Icon(
                Icons.psychology_outlined,
                color: AminaTheme.dangerFg,
                size: 24,
              ),
            ),
            const SizedBox(height: 16),
            Text(
              l10n.consentWithdrawConfirmTitle,
              style: TextStyle(
                fontSize: 17,
                fontWeight: FontWeight.w700,
                color: AminaVisualLanguage.primaryText(context),
              ),
            ),
            const SizedBox(height: 8),
            Text(
              l10n.consentWithdrawConfirmBody,
              textAlign: TextAlign.center,
              style: TextStyle(
                fontSize: 13,
                color: AminaVisualLanguage.secondary(context),
                height: 1.5,
              ),
            ),
            const SizedBox(height: 24),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => Navigator.pop(sheetCtx),
                    style: OutlinedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 14),
                      side: BorderSide(color: AminaVisualLanguage.controlBorder(context)),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(12),
                      ),
                    ),
                    child: Text(
                      l10n.cancel,
                      style: TextStyle(
                        color: AminaVisualLanguage.primaryText(context),
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: FilledButton(
                    onPressed: _withdrawingConsent ? null : () async {
                      final api = context.read<ApiClient>();
                      final db = context.read<AppDatabase>();
                      final consent = context.read<ConsentService>();
                      final evidence = context.read<ConsentEvidenceStore>();
                      Navigator.pop(sheetCtx);
                      if (mounted) setState(() => _withdrawingConsent = true);
                      try {
                        final result = await withdrawD7AiConsent(
                          consent: consent,
                          markPending: evidence.markWithdrawalPending,
                          revokeServer: api.withdrawConsent,
                          clearEvidence: evidence.clear,
                          clearLocalRecord: () => db.setAiConsent(granted: false),
                          clearPending: evidence.clearWithdrawalPending,
                        );
                        if (!mounted) return;
                        final message = switch (result) {
                          D7WithdrawalResult.confirmed =>
                            AppLocalizations.of(context)!.consentWithdrawn,
                          D7WithdrawalResult.awaitingServer => _profileUiText(
                            context,
                            fr: 'Traitement IA suspendu sur cet appareil. Retrait serveur non confirmé : réessayez une fois connecté.',
                            en: 'AI processing paused on this device. Server withdrawal not confirmed: retry when connected.',
                            ar: 'تم إيقاف معالجة الذكاء الاصطناعي على هذا الجهاز. لم يُؤكد السحب من الخادم، حاول مجددًا عند الاتصال.',
                          ),
                          D7WithdrawalResult.localSafetyFailed => _profileUiText(
                            context,
                            fr: 'Impossible de sécuriser le retrait local. Vérifiez cet appareil et réessayez ; le retrait complet n’est pas confirmé.',
                            en: 'Could not securely save the local withdrawal. Check this device and retry; full withdrawal is not confirmed.',
                            ar: 'تعذّر تأمين السحب محليًا. تحقق من هذا الجهاز وأعد المحاولة؛ لم يتم تأكيد السحب الكامل.',
                          ),
                        };
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(
                            key: const Key('d7-withdraw-consent-result'),
                            backgroundColor: result == D7WithdrawalResult.confirmed
                                ? null : AminaTheme.warningOrange,
                            content: Text(message),
                          ),
                        );
                      } finally {
                        if (mounted) setState(() => _withdrawingConsent = false);
                      }
                    },
                    style: FilledButton.styleFrom(
                      backgroundColor: AminaTheme.dangerFg,
                      padding: const EdgeInsets.symmetric(vertical: 14),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(12),
                      ),
                    ),
                    child: Text(
                      l10n.consentWithdraw,
                      style: const TextStyle(fontWeight: FontWeight.w600),
                    ),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  String _conflictSummary(String state, List<String> codes) {
    if (state != 'declared') {
      return switch (state) {
        'unsure' => _profileUiText(context, fr: 'Je ne sais pas',
          en: 'Not sure', ar: 'لا أعرف'),
        'none_declared' => _profileUiText(context, fr: 'Aucun traitement déclaré',
          en: 'No treatment reported', ar: 'لا يوجد علاج مصرّح به'),
        _ => _profileUiText(context, fr: 'Je répondrai plus tard',
          en: 'Answer later', ar: 'سأجيب لاحقًا'),
      };
    }
    return codes.map((code) => switch (code) {
      'insulin' => _profileUiText(context,
        fr: 'Insuline', en: 'Insulin', ar: 'الأنسولين'),
      'oral_meds' => _profileUiText(context,
        fr: 'Médicaments oraux', en: 'Oral medicines', ar: 'أدوية فموية'),
      'lifestyle' => _profileUiText(context,
        fr: 'Habitudes de vie', en: 'Lifestyle measures', ar: 'نمط الحياة'),
      _ => _profileUiText(context,
        fr: 'Autre traitement déclaré', en: 'Other reported treatment',
        ar: 'علاج آخر مصرّح به'),
    }).join(' + ');
  }

  Future<void> _resolveTreatmentConflict() async {
    if (_resolvingTreatmentConflict) return;
    final db = context.read<AppDatabase>();
    final api = context.read<ApiClient>();
    final auth = context.read<AuthService>();
    final lock = context.read<AppLockService>();
    final sync = context.read<SyncService>();
    final epoch = AuthService.authEpoch;
    if (db.patientVaultScope?.nativeDjangoUserId == null ||
        !auth.hasRemoteApiCredential || !lock.isUnlocked) return;
    setState(() => _resolvingTreatmentConflict = true);
    try {
      final store = PatientTreatmentDeclarationStore(db);
      final local = await store.read();
      if (!mounted || AuthService.authEpoch != epoch ||
          !lock.isUnlocked || local == null ||
          local.syncStatus != 'conflict') return;
      final remote = await api.getProfile();
      if (!mounted || AuthService.authEpoch != epoch ||
          !lock.isUnlocked || remote == null) return;
      final remoteState = remote['treatment_declaration_state'];
      final remoteCodes = remote['treatment_declarations'];
      final serverAt = verifiedServerTreatmentRevision(remote);
      if (remote['treatment_declaration_source'] != 'patient_declared' ||
          remote['treatment_declaration_version'] != 1 ||
          remoteState is! String || remoteCodes is! List ||
          remoteCodes.any((item) => item is! String) ||
          serverAt == null) return;
      final codes = remoteCodes.cast<String>().toList(growable: false);
      try {
        validatePatientTreatmentDeclarationV1(
          state: remoteState, codes: codes,
        );
      } on ArgumentError {
        return;
      }
      final apply = await showDialog<bool>(
        context: context,
        builder: (dialogContext) => AlertDialog(
          title: Text(_profileUiText(context,
            fr: 'Conflit de synchronisation',
            en: 'Synchronization conflict',
            ar: 'تعارض في المزامنة')),
          content: SingleChildScrollView(child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(_profileUiText(context, fr: 'Sur cet appareil :',
                en: 'On this device:', ar: 'على هذا الجهاز:')),
              Text(_conflictSummary(local.state, local.codes)),
              const SizedBox(height: 12),
              Text(_profileUiText(context, fr: 'Sur votre compte :',
                en: 'On your account:', ar: 'على حسابك:')),
              Text(_conflictSummary(remoteState, codes)),
              const SizedBox(height: 12),
              Text(_profileUiText(context,
                fr: 'Conserver ma version remplacera la déclaration distante après confirmation du serveur.',
                en: 'Keeping my version will replace the remote declaration only after server confirmation.',
                ar: 'الاحتفاظ بنسختي سيستبدل التصريح البعيد فقط بعد تأكيد الخادم.')),
            ])),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: Text(_profileUiText(context, fr: 'Annuler',
                en: 'Cancel', ar: 'إلغاء')),
            ),
            FilledButton(
              key: const Key('d7-keep-local-conflict'),
              onPressed: () => Navigator.pop(dialogContext, true),
              child: Text(_profileUiText(context,
                fr: 'Conserver ma version', en: 'Keep my version',
                ar: 'الاحتفاظ بنسختي')),
            ),
          ],
        ),
      );
      if (apply != true || !mounted || AuthService.authEpoch != epoch ||
          !lock.isUnlocked) return;
      final rebased = await store.retryConflictAfterExplicitReview(
        expectedGeneration: local.localGeneration,
        currentServerRevisionUtc: serverAt,
      );
      if (!rebased || !mounted || AuthService.authEpoch != epoch ||
          !lock.isUnlocked) return;
      final confirmed = await sync.sendPendingTreatmentDeclaration();
      if (!mounted || AuthService.authEpoch != epoch) return;
      final latest = await store.read();
      if (!mounted || AuthService.authEpoch != epoch) return;
      setState(() => _treatmentConflict = latest?.syncStatus == 'conflict');
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(confirmed
          ? _profileUiText(context, fr: 'Déclaration synchronisée.',
              en: 'Declaration synchronized.', ar: 'تمت مزامنة التصريح.')
          : _profileUiText(context,
              fr: 'Déclaration conservée sur cet appareil. Synchronisation non confirmée.',
              en: 'Declaration kept on this device. Remote synchronization not confirmed.',
              ar: 'تم الاحتفاظ بالتصريح على هذا الجهاز. لم يتم تأكيد المزامنة.')),
      ));
    } catch (_) {
      if (mounted && AuthService.authEpoch == epoch) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(_profileUiText(context,
            fr: 'Impossible de vérifier la déclaration distante. Les données locales sont conservées.',
            en: 'Unable to verify remote declaration. Local data is preserved.',
            ar: 'تعذر التحقق من التصريح البعيد. تم الاحتفاظ بالبيانات المحلية.')),
        ));
      }
    } finally {
      if (mounted) setState(() => _resolvingTreatmentConflict = false);
    }
  }

  void _saveProfile() async {
    final diabetesType = _diabetesType;
    final treatment = _treatment;
    final db = context.read<AppDatabase>();
    final userId = db.activeProfileRowId;
    final locale = Localizations.localeOf(context).languageCode;
    final existing = await db.getProfileForLocalUserId(userId);
    // Gate A: preserve all legacy bounds as-is when saving the display unit.
    // An insert may still receive SQL defaults; these remain unauthorized.
    if (existing != null) {
      await (db.update(db.patientProfiles)
            ..where((row) => row.userId.equals(userId)))
          .write(PatientProfilesCompanion(
            preferredLanguage: drift.Value(locale),
            updatedAt: drift.Value(DateTime.now()),
            diabetesType: drift.Value(diabetesType),
            treatment: drift.Value(treatment),
            unitPreference: drift.Value(_unit),
          ));
    } else {
      await db.into(db.patientProfiles).insert(
        PatientProfilesCompanion.insert(
          userId: drift.Value(userId),
          preferredLanguage: drift.Value(locale),
          updatedAt: DateTime.now(),
          diabetesType: drift.Value(diabetesType),
          treatment: drift.Value(treatment),
          unitPreference: drift.Value(_unit),
        ),
      );
    }

    bool remoteMirrorConfirmed = context.read<ApiClient>().canSyncClinicalData;
    if (_treatmentTouched && db.patientVaultScope != null) {
      // Durable local-first write. Do not use legacy unconditioned PATCH:
      // only the vault-bound synchronizer may upload and ACK this generation.
      await PatientTreatmentDeclarationStore(db).write(
        state: d7StateCode(_declaredTreatments.state),
        codes: _declaredTreatments.codes,
      );
      final auth = context.read<AuthService>();
      remoteMirrorConfirmed = false;
      if (mounted && auth.hasRemoteApiCredential &&
          db.patientVaultScope?.nativeDjangoUserId != null) {
        remoteMirrorConfirmed =
            await context.read<SyncService>().sendPendingTreatmentDeclaration();
      }
    }

    if (mounted) {
      final latest = db.patientVaultScope != null
          ? await PatientTreatmentDeclarationStore(db).read()
          : null;
      if (!mounted) return;
      final fullyConfirmed = d7ProfileSaveCanShowConfirmed(
        mirrorConfirmed: remoteMirrorConfirmed,
        treatmentSyncStatus: latest?.syncStatus,
      );
      setState(() {
        _hasPersistedProfile = true;
        _treatmentTouched = false;
        _treatmentConflict = latest?.syncStatus == 'conflict';
      });
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(fullyConfirmed
              ? AppLocalizations.of(context)!.profileUpdated
              : !context.read<ApiClient>().canSyncClinicalData
                ? AppLocalizations.of(context)!.syncLocalOnly
                : _profileUiText(context,
                  fr: 'Enregistré localement. Synchronisation non confirmée.',
                  en: 'Saved locally. Remote sync not confirmed.',
                  ar: 'تم الحفظ محليًا. لم يتم تأكيد المزامنة.',
                )),
          backgroundColor: fullyConfirmed
              ? AminaTheme.successEmerald : AminaTheme.warningOrange,
          behavior: SnackBarBehavior.floating,
        ),
      );
    }
  }
}
