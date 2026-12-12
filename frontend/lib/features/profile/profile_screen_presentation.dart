part of 'profile_screen.dart';

String _profileActionCopy(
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

extension _ProfileScreenPresentation on _ProfileScreenState {
  Widget _buildPresentation(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    final localePreferences = context.watch<LocalePreferenceService?>();
    final isMobile = MediaQuery.sizeOf(context).width < 700;
    final title = _profileUiText(context,
        fr: 'Paramètres', en: 'Settings', ar: 'الإعدادات');
    return Scaffold(
      appBar: isMobile
          ? null
          : AppBar(title: Text(title), centerTitle: true),
      body: Column(
        children: [
          if (isMobile) AminaMobilePageHeader(title: title),
          Expanded(
            child: ResponsiveContentSurface(
              maxWidth: 1040,
              child: SingleChildScrollView(
                padding: const EdgeInsetsDirectional.fromSTEB(24, 20, 24, 40),
                child: LayoutBuilder(
                  builder: (context, constraints) {
                    final sections = Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        if (!_hasPersistedProfile) ...[
                          AminaFirstUsePanel(
                            key: const ValueKey('profile-first-use'),
                            icon: Icons.tune_rounded,
                            title: l10n.profileMedicalSection,
                            body: AuditedPageCopy.of(
                              context,
                            ).profileCompletionPrompt,
                            compact: true,
                          ),
                          const SizedBox(height: 14),
                        ],
                        if (shouldShowReturningCountryPrompt(
                          hasProfile: _hasPersistedProfile,
                          preferenceLoaded: (localePreferences?.loaded ?? false) &&
                              (localePreferences?.countryScopeReady ?? false),
                          confirmedCountry: localePreferences?.country,
                          dismissed: _countryReminderDismissed,
                        )) ...[
                          Card(
                            key: const ValueKey('d5-country-legacy-prompt'),
                            child: Padding(
                              padding: const EdgeInsets.all(16),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    _profileActionCopy(context,
                                      fr: 'Précisez votre pays d’utilisation',
                                      en: 'Confirm your country of use',
                                      ar: 'حدّد بلد استخدامك',
                                    ),
                                    style: const TextStyle(fontWeight: FontWeight.w700),
                                  ),
                                  const SizedBox(height: 6),
                                  Text(_profileActionCopy(context,
                                    fr: 'Cette information est facultative pour continuer. Vous pouvez la renseigner plus tard.',
                                    en: 'You can keep using the app and choose your country later.',
                                    ar: 'يمكنك متابعة استخدام التطبيق واختيار البلد لاحقًا.',
                                  )),
                                  const SizedBox(height: 8),
                                  Wrap(
                                    spacing: 8,
                                    runSpacing: 4,
                                    children: [
                                      TextButton(
                                        key: const ValueKey('d5-country-later'),
                                        onPressed: () => _setPresentationState(
                                          () => _countryReminderDismissed = true,
                                        ),
                                        child: Text(_profileActionCopy(context,
                                          fr: 'Plus tard',
                                          en: 'Later',
                                          ar: 'لاحقًا',
                                        )),
                                      ),
                                      OutlinedButton(
                                        key: const ValueKey('d5-country-choose'),
                                        onPressed: () => context.push('/preferences'),
                                        child: Text(_profileActionCopy(context,
                                          fr: 'Choisir mon pays',
                                          en: 'Choose my country',
                                          ar: 'اختر بلدي',
                                        )),
                                      ),
                                    ],
                                  ),
                                ],
                              ),
                            ),
                          ),
                          const SizedBox(height: 14),
                        ],
                        _buildMedicalSection(l10n),
                        const SizedBox(height: 14),
                        if (shouldShowRamadanProfileSection(isWeb: kIsWeb)) ...[
                          _buildRamadanSection(l10n),
                          const SizedBox(height: 14),
                        ],
                        _buildProfileSection(
                          key: const ValueKey('profile-iamina-section'),
                          icon: Icons.tune_rounded,
                          title: _profileUiText(context,
                            fr: 'Paramètres de l’application',
                            en: 'App settings', ar: 'إعدادات التطبيق'),
                          subtitle: _profileUiText(context,
                            fr: 'Langue et pays', en: 'Language and country',
                            ar: 'اللغة والبلد'),
                          initiallyExpanded: false,
                          children: [_buildIASetupCard(l10n)],
                        ),
                        const SizedBox(height: 14),
                        _buildDataSection(),
                        const SizedBox(height: 14),
                        _buildPrivacySection(l10n),
                        const SizedBox(height: 14),
                        _buildNotificationsSection(),
                        const SizedBox(height: 14),
                        _buildAccountSection(l10n),
                      ],
                    );
                    if (constraints.maxWidth < 900) return sections;
                    return Container(
                      padding: const EdgeInsets.all(16),
                      decoration: BoxDecoration(
                        color: AminaVisualLanguage.controlSurface(context),
                        borderRadius: BorderRadius.circular(
                          AminaTheme.radius3XL,
                        ),
                        border: Border.all(color: AminaVisualLanguage.controlBorder(context)),
                      ),
                      child: sections,
                    );
                  },
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildMedicalSection(AppLocalizations l10n) {
    return _buildProfileSection(
      key: const ValueKey('profile-medical-section'),
      icon: Icons.favorite_border_rounded,
      title: l10n.profileMedicalSection,
      subtitle: _medicalSummary(l10n),
      initiallyExpanded: false,
      children: [
        _buildSectionTitle(Icons.favorite_border, l10n.diabetesType),
        const SizedBox(height: 12),
        _buildChoiceGrid(
          [
            l10n.diabetesType1,
            l10n.diabetesType2,
            l10n.diabetesGestational,
            l10n.diabetesPreDiabetes,
            _profileUiText(context,
              fr: 'Autre diagnostic déclaré',
              en: 'Another declared condition',
              ar: 'تشخيص آخر مصرّح به',
            ),
            _profileUiText(context,
              fr: 'Je ne sais pas / plus tard',
              en: 'Not sure / later',
              ar: 'لا أعرف / لاحقًا',
            ),
          ],
          ['type1', 'type2', 'gestational', 'pre', 'other', 'unknown'],
          _diabetesType,
          (val) => _setPresentationState(() => _diabetesType = val),
        ),
        const SizedBox(height: 28),
        _buildSectionTitle(Icons.science_outlined, l10n.treatment),
        const SizedBox(height: 12),
        MedicalTreatmentMultiSelector(
          diabetesType: _diabetesType,
          value: _declaredTreatments,
          onChanged: (value) => _setPresentationState(() {
            _declaredTreatments = value;
            _treatmentTouched = true;
          }),
        ),
        if (_treatmentConflict && _canResolveRemoteTreatmentConflict)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: SizedBox(
              width: double.infinity,
              child: OutlinedButton(
                key: const Key('d7-resolve-treatment-conflict'),
                onPressed: (_resolvingTreatmentConflict || _treatmentTouched)
                    ? null : _resolveTreatmentConflict,
                child: Row(
                  children: [
                    const Icon(Icons.sync_problem, size: 20),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        _profileUiText(context,
                          fr: 'Comparer et résoudre le conflit',
                          en: 'Review and resolve conflict',
                          ar: 'مراجعة التعارض وحلّه',
                        ),
                        textAlign: TextAlign.center,
                        softWrap: true,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        const SizedBox(height: 28),
        _buildSectionTitle(Icons.straighten, l10n.measureUnit),
        const SizedBox(height: 12),
        _buildChoiceGrid(
          ['mg/dL', 'mmol/L'],
          ['mg/dL', 'mmol/L'],
          _unit,
          (val) => _setPresentationState(() => _unit = val),
        ),
        const SizedBox(height: 28),
        // D22 Gate A: a display preference cannot label legacy targets as
        // verified or imply that their source unit has been certified.
        // The verified-target branch remains gated pending G1/G2/G4 review.
        _buildSectionTitle(
          Icons.show_chart,
          _d22TargetsEditable
              ? l10n.glucoseTarget
              : _profileUiText(
                  context,
                  fr: 'Objectifs non vérifiés',
                  en: 'Glucose targets unverified',
                  ar: 'أهداف سكر الدم غير مؤكدة',
                ),
        ),
        const SizedBox(height: 12),
        if (!_d22TargetsEditable)
          Container(
            key: const Key('d22-unverified-target-blocked'),
            width: double.infinity,
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: Theme.of(context).colorScheme.surfaceContainerLow,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Text(_profileUiText(
              context,
              fr: 'Objectifs non vérifiés. Aucun classement médical avant validation.',
              en: 'Targets unverified. No medical classification before review.',
              ar: 'الأهداف غير مؤكدة. لا تصنيف طبي قبل التحقق.',
            )),
          )
        else
          LayoutBuilder(
          builder: (context, constraints) {
            final compact = constraints.maxWidth < 460;
            final low = _buildTextField(
              AuditedPageCopy.of(context).minimum,
              _targetLowController,
              l10n,
            );
            final high = _buildTextField(
              AuditedPageCopy.of(context).maximum,
              _targetHighController,
              l10n,
            );
            if (compact) {
              return Column(children: [low, const SizedBox(height: 12), high]);
            }
            return Row(
              children: [
                Expanded(child: low),
                const SizedBox(width: 16),
                Expanded(child: high),
              ],
            );
          },
        ),
        const SizedBox(height: 28),
        SizedBox(
          width: double.infinity,
          child: ElevatedButton(
            onPressed: _saveProfile,
            style: ElevatedButton.styleFrom(
              backgroundColor: AminaVisualLanguage.actionGreen,
              foregroundColor: Colors.white,
              minimumSize: const Size.fromHeight(48),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(14),
              ),
              elevation: 0,
            ),
            child: Text(
              l10n.saveProfile,
              style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15),
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildRamadanSection(AppLocalizations l10n) {
    final configured = _ramadanStartDate != null && _ramadanEndDate != null;
    return _buildProfileSection(
      key: const ValueKey('profile-ramadan-section'),
      icon: Icons.nightlight_round,
      title: l10n.ramadanProfileSection,
      subtitle: configured
          ? '${_dateLabel(_ramadanStartDate!)} → ${_dateLabel(_ramadanEndDate!)}'
          : l10n.ramadanNotConfigured,
      initiallyExpanded: false,
      children: [
        Text(
          l10n.ramadanProfileHint,
          style: TextStyle(
            color: AminaVisualLanguage.secondary(context),
            fontSize: 13,
            height: 1.45,
          ),
        ),
        const SizedBox(height: 16),
        LayoutBuilder(
          builder: (context, constraints) {
            final compact = constraints.maxWidth < 460;
            final start = _ramadanDateButton(
              key: const Key('ramadan-start-date'),
              label: l10n.ramadanStartDate,
              value: _ramadanStartDate,
              onTap: () => _pickRamadanDate(start: true),
            );
            final end = _ramadanDateButton(
              key: const Key('ramadan-end-date'),
              label: l10n.ramadanEndDate,
              value: _ramadanEndDate,
              onTap: () => _pickRamadanDate(start: false),
            );
            if (compact) {
              return Column(children: [start, const SizedBox(height: 10), end]);
            }
            return Row(
              children: [
                Expanded(child: start),
                const SizedBox(width: 12),
                Expanded(child: end),
              ],
            );
          },
        ),
        const SizedBox(height: 12),
        LayoutBuilder(
          builder: (context, constraints) {
            final clearButton = configured
                ? TextButton(
                    key: const Key('ramadan-clear-period'),
                    onPressed: _savingRamadan
                        ? null
                        : () => _setPresentationState(() {
                            _ramadanStartDate = null;
                            _ramadanEndDate = null;
                          }),
                    child: Text(l10n.ramadanClear),
                  )
                : null;
            final saveButton = FilledButton(
              key: const Key('ramadan-save-period'),
              onPressed: _savingRamadan ? null : () => _saveRamadanPeriod(l10n),
              child: Text(
                _savingRamadan ? l10n.journalSaving : l10n.ramadanSave,
              ),
            );

            if (constraints.maxWidth < 300) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (clearButton != null) ...[
                    clearButton,
                    const SizedBox(height: 8),
                  ],
                  saveButton,
                ],
              );
            }

            return Row(
              children: [
                if (clearButton != null) clearButton,
                const Spacer(),
                saveButton,
              ],
            );
          },
        ),
      ],
    );
  }

  Widget _ramadanDateButton({
    required Key key,
    required String label,
    required DateTime? value,
    required VoidCallback onTap,
  }) {
    return OutlinedButton(
      key: key,
      onPressed: _savingRamadan ? null : onTap,
      style: OutlinedButton.styleFrom(
        minimumSize: const Size.fromHeight(52),
        alignment: AlignmentDirectional.centerStart,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: TextStyle(fontSize: 11, color: AminaVisualLanguage.secondary(context)),
          ),
          const SizedBox(height: 3),
          Text(
            value == null
                ? AppLocalizations.of(context)!.ramadanChooseDate
                : _dateLabel(value),
            style: TextStyle(
              fontWeight: FontWeight.w700,
              color: AminaVisualLanguage.primaryText(context),
            ),
          ),
        ],
      ),
    );
  }

  String _dateLabel(DateTime value) {
    final dd = value.day.toString().padLeft(2, '0');
    final mm = value.month.toString().padLeft(2, '0');
    return '$dd/$mm/${value.year}';
  }

  Widget _buildDataSection() {
    return _buildProfileSection(
      key: const ValueKey('profile-data-section'),
      icon: Icons.devices_other_outlined,
      title: _profileUiText(
        context,
        fr: 'Données & appareils',
        en: 'Data & devices',
        ar: 'البيانات والأجهزة',
      ),
      subtitle: _profileUiText(
        context,
        fr: 'Import et connexions',
        en: 'Import and connections',
        ar: 'الاستيراد والاتصالات',
      ),
      initiallyExpanded: false,
      children: [
        _buildSettingsAction(
          key: const ValueKey('profile-data-import'),
          icon: Icons.upload_file_outlined,
          label: _profileUiText(
            context,
            fr: 'Importer un document',
            en: 'Import a document',
            ar: 'استيراد مستند',
          ),
          onTap: () => context.push('/importer'),
        ),
        const SizedBox(height: 8),
        _buildSettingsAction(
          key: const ValueKey('profile-data-cgm'),
          icon: Icons.sensors_outlined,
          label: _profileUiText(
            context,
            fr: 'Guide de connexion CGM',
            en: 'CGM connection guide',
            ar: 'دليل ربط جهاز CGM',
          ),
          onTap: () => context.push('/cgm'),
        ),
        const SizedBox(height: 8),
        Text(_profileUiText(context,
          fr: 'Ce guide ne confirme pas la connexion d’un capteur.',
          en: 'This guide does not confirm a sensor connection.',
          ar: 'هذا الدليل لا يؤكد اتصال المستشعر.'),
          style: TextStyle(color: AminaVisualLanguage.secondary(context),
            fontSize: 12, height: 1.4)),
      ],
    );
  }

  Widget _buildSettingsAction({
    required Key key,
    required IconData icon,
    required String label,
    required VoidCallback? onTap,
  }) {
    return Material(
      color: AminaVisualLanguage.controlSurface(context),
      borderRadius: BorderRadius.circular(14),
      child: InkWell(
        key: key,
        onTap: onTap,
        borderRadius: BorderRadius.circular(14),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 13),
          child: Row(
            children: [
              Icon(icon, size: 19, color: AminaVisualLanguage.actionGreen),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  label,
                  style: TextStyle(
                    fontWeight: FontWeight.w700,
                    color: AminaVisualLanguage.primaryText(context),
                  ),
                ),
              ),
              const Icon(Icons.chevron_right_rounded, size: 19),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildPrivacySection(AppLocalizations l10n) {
    final consent = context.watch<ConsentService>();
    final d3Preferences = context.watch<D3PreferencesAccess?>();
    final consentLabel = consent.hasWithdrawalPending
        ? _profileUiText(context, fr: 'Retrait du consentement en attente',
            en: 'Consent withdrawal pending', ar: 'سحب الموافقة قيد الانتظار')
        : consent.hasConsent
        ? _profileUiText(
            context,
            fr: 'Consentement IAmina actif',
            en: 'IAmina consent active',
            ar: 'موافقة IAmina مفعلة',
          )
        : _profileUiText(
            context,
            fr: 'Consentement IAmina non activé',
            en: 'IAmina consent not active',
            ar: 'موافقة IAmina غير مفعلة',
          );
    return _buildProfileSection(
      key: const ValueKey('profile-privacy-section'),
      icon: Icons.privacy_tip_outlined,
      title: _profileUiText(context, fr: 'IA et confidentialité',
        en: 'AI and privacy', ar: 'الذكاء الاصطناعي والخصوصية'),
      subtitle: _profileUiText(context, fr: 'Consentement et traitement des données',
        en: 'Consent and data processing', ar: 'الموافقة ومعالجة البيانات'),
      initiallyExpanded: false,
      children: [
        _buildAccountInfoRow(
          icon: Icons.privacy_tip_outlined,
          label: consentLabel,
        ),
        const SizedBox(height: 8),
        Text(_profileUiText(context,
          fr: 'Le consentement seul ne confirme pas la disponibilité des services IA.',
          en: 'Consent alone does not establish availability of AI services.',
          ar: 'الموافقة وحدها لا تؤكد توفر خدمات الذكاء الاصطناعي.'),
          style: TextStyle(color: AminaVisualLanguage.secondary(context),
            fontSize: 12, height: 1.4)),
        if (d3Preferences != null)
          D3ProfilePreferencesTile(access: d3Preferences),
        Consumer<ConsentService>(
          builder: (context, consent, _) {
            if (!consent.hasConsent && !consent.hasWithdrawalPending) {
              return const SizedBox.shrink();
            }
            return Padding(
              padding: const EdgeInsets.only(top: 8),
              child: OutlinedButton.icon(
                onPressed: () => _confirmWithdrawConsent(l10n),
                icon: const Icon(
                  Icons.psychology_outlined,
                  size: 16,
                  color: AminaTheme.dangerFg,
                ),
                label: Text(
                  consent.hasWithdrawalPending
                      ? _profileUiText(
                          context,
                          fr: 'Réessayer le retrait du consentement IA',
                          en: 'Retry AI consent withdrawal',
                          ar: 'إعادة محاولة سحب موافقة الذكاء الاصطناعي',
                        )
                      : l10n.consentWithdraw,
                  style: const TextStyle(
                    color: AminaTheme.dangerFg,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                style: OutlinedButton.styleFrom(
                  minimumSize: const Size.fromHeight(48),
                  side: BorderSide(
                    color: AminaTheme.dangerFg.withValues(alpha: 0.4),
                  ),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(12),
                  ),
                ),
              ),
            );
          },
        ),
      ],
    );
  }

  Widget _buildNotificationsSection() {
    return _buildProfileSection(
      key: const ValueKey('profile-notifications-section'),
      icon: Icons.notifications_none_rounded,
      title: _profileUiText(context, fr: 'Notifications',
        en: 'Notifications', ar: 'الإشعارات'),
      subtitle: _profileUiText(context, fr: 'Centre de notifications',
        en: 'Notification center', ar: 'مركز الإشعارات'),
      initiallyExpanded: false,
      children: [
        _buildSettingsAction(
          key: const ValueKey('profile-notifications-inbox'),
          icon: Icons.notifications_none_rounded,
          label: _profileUiText(context, fr: 'Voir les notifications',
            en: 'View notifications', ar: 'عرض الإشعارات'),
          onTap: () => context.push('/notifications'),
        ),
        const SizedBox(height: 8),
        Text(_profileUiText(context,
          fr: 'Les réglages de notifications proactives ne sont pas disponibles ici.',
          en: 'Proactive notification settings are not available here.',
          ar: 'إعدادات الإشعارات الاستباقية غير متاحة هنا.'),
          style: TextStyle(color: AminaVisualLanguage.secondary(context),
            fontSize: 12, height: 1.4)),
      ],
    );
  }

  Widget _buildAccountSection(AppLocalizations l10n) {
    final auth = context.watch<AuthService>();
    final accountIdentity = auth.firebaseUser?.email ??
        _profileUiText(
          context,
          fr: 'Session locale',
          en: 'Local session',
          ar: 'جلسة محلية',
        );
    return _buildProfileSection(
      key: const ValueKey('profile-account-section'),
      icon: Icons.shield_outlined,
      title: _profileUiText(context, fr: 'Sécurité et compte',
        en: 'Security and account', ar: 'الأمان والحساب'),
      subtitle: _profileUiText(context, fr: 'Verrouillage et session',
        en: 'App lock and session', ar: 'قفل التطبيق والجلسة'),
      initiallyExpanded: false,
      children: [
        _buildAccountInfoRow(
          icon: Icons.person_outline_rounded,
          label: accountIdentity,
        ),
        const SizedBox(height: 12),
        Consumer<AppLockService>(
          builder: (context, lock, _) {
            final enabled = lock.isConfigured && !lock.isExplicitlySkipped;
            return _buildSettingsAction(
              key: const ValueKey('d30-profile-lock-preference'),
              icon: enabled ? Icons.lock_outline : Icons.lock_open_outlined,
              label: lock.recoveryRequired
                  ? _profileUiText(context,
                      fr: 'Verrouillage à récupérer',
                      en: 'Lock recovery required',
                      ar: 'يجب استعادة القفل')
                  : (enabled && !lock.canOptOutOfAppLock)
                  ? _profileUiText(context,
                      fr: 'Verrouillage obligatoire sur le Web',
                      en: 'App lock required on Web',
                      ar: 'قفل التطبيق إلزامي على الويب')
                  : _profileUiText(context,
                      fr: enabled ? 'Désactiver le verrouillage' : 'Activer le verrouillage',
                      en: enabled ? 'Disable app lock' : 'Enable app lock',
                      ar: enabled ? 'إيقاف قفل التطبيق' : 'تفعيل قفل التطبيق'),
              onTap: (lock.recoveryRequired ||
                      _savingLockPreference ||
                      (enabled && !lock.canOptOutOfAppLock))
                  ? null
                  : () { _changeAppLockPreference(); },
            );
          },
        ),
        if (kIsWeb &&
            kW01RevocationProbeEnabled &&
            auth.hasRemoteApiCredential &&
            !auth.isAuditSession) ...[
          const SizedBox(height: 14),
          Container(
            key: const ValueKey('w01-revocation-probe-card'),
            width: double.infinity,
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: AminaVisualLanguage.cardSurface(context),
              borderRadius: BorderRadius.circular(14),
              border: Border.all(
                color: AminaVisualLanguage.controlBorder(context),
              ),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  _profileUiText(context,
                    fr: 'W01 · Contrôle temporaire Preview',
                    en: 'W01 · Temporary Preview check',
                    ar: 'W01 · فحص تجريبي مؤقت',
                  ),
                  style: const TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: 7),
                Text(
                  _profileUiText(context,
                    fr: 'Vérifie 200 → 200 → 401 avec le même jeton. Lecture seule du Journal. Ferme votre session.',
                    en: 'Verifies 200 → 200 → 401 with the same token. Read-only Journal. Signs you out.',
                    ar: 'يفحص 200 ← 200 ← 401 لنفس الرمز. قراءة السجل فقط وتسجيل الخروج.',
                  ),
                  style: TextStyle(
                    fontSize: 12,
                    color: AminaVisualLanguage.secondary(context),
                  ),
                ),
                const SizedBox(height: 10),
                OutlinedButton.icon(
                  key: const Key('w01-revocation-probe-button'),
                  onPressed: _w01ProbeRunning
                      ? null
                      : _runW01RevocationCheck,
                  icon: _w01ProbeRunning
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.verified_user_outlined, size: 19),
                  label: Text(_profileUiText(context,
                    fr: 'Tester la révocation serveur',
                    en: 'Test server token revocation',
                    ar: 'اختبار إبطال رمز الخادم',
                  )),
                  style: OutlinedButton.styleFrom(
                    minimumSize: const Size.fromHeight(48),
                  ),
                ),
              ],
            ),
          ),
        ],
        const SizedBox(height: 14),
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            color: AminaTheme.dangerBg,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(
              color: AminaTheme.dangerFg.withValues(alpha: 0.2),
            ),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                l10n.dangerZone,
                style: const TextStyle(
                  fontSize: 11,
                  fontWeight: FontWeight.w700,
                  color: AminaTheme.dangerFg,
                  letterSpacing: 0.5,
                ),
              ),
              const SizedBox(height: 8),
              OutlinedButton.icon(
                onPressed: _confirmSignOut,
                icon: const Icon(
                  Icons.logout,
                  size: 16,
                  color: AminaTheme.dangerFg,
                ),
                label: Text(
                  l10n.signOut,
                  style: const TextStyle(
                    color: AminaTheme.dangerFg,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                style: OutlinedButton.styleFrom(
                  minimumSize: const Size.fromHeight(48),
                  side: BorderSide(
                    color: AminaTheme.dangerFg.withValues(alpha: 0.4),
                  ),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(12),
                  ),
                ),
              ),

            ],
          ),
        ),
      ],
    );
  }

  Widget _buildAccountInfoRow({
    required IconData icon,
    required String label,
  }) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: BoxDecoration(
        color: AminaVisualLanguage.controlSurface(context),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: AminaVisualLanguage.controlBorder(context)),
      ),
      child: Row(
        children: [
          Icon(icon, size: 18, color: AminaVisualLanguage.actionGreen),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              label,
              style: TextStyle(
                fontSize: 12.5,
                fontWeight: FontWeight.w600,
                color: AminaVisualLanguage.primaryText(context),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildProfileSection({
    required Key key,
    required IconData icon,
    required String title,
    required String subtitle,
    required bool initiallyExpanded,
    required List<Widget> children,
  }) {
    final largeText = MediaQuery.textScalerOf(context).scale(16) > 20;
    return Container(
      key: key,
      decoration: BoxDecoration(
        color: AminaVisualLanguage.cardSurface(context),
        borderRadius: BorderRadius.circular(AminaTheme.radius2XL),
        border: Border.all(color: AminaVisualLanguage.controlBorder(context)),
        boxShadow: AminaVisualLanguage.cardShadow(context),
      ),
      clipBehavior: Clip.antiAlias,
      child: Theme(
        data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
        child: ExpansionTile(
          maintainState: true,
          initiallyExpanded: initiallyExpanded,
          tilePadding: const EdgeInsetsDirectional.fromSTEB(18, 10, 14, 10),
          childrenPadding: const EdgeInsetsDirectional.fromSTEB(18, 0, 18, 20),
          leading: Container(
            width: 40,
            height: 40,
            decoration: BoxDecoration(
              color: AminaVisualLanguage.actionGreen.withValues(alpha: 0.09),
              borderRadius: BorderRadius.circular(12),
            ),
            child: Icon(icon, color: AminaVisualLanguage.actionGreen, size: 21),
          ),
          title: Text(
            title,
            style: TextStyle(
              fontSize: 15,
              fontWeight: FontWeight.w800,
              color: AminaVisualLanguage.primaryText(context),
            ),
          ),
          subtitle: Padding(
            padding: const EdgeInsets.only(top: 3),
            child: Text(
              subtitle,
              key: const ValueKey('d7-section-subtitle'),
              maxLines: largeText ? null : 2,
              overflow: largeText ? TextOverflow.visible : TextOverflow.ellipsis,
              style: TextStyle(
                fontSize: 12,
                height: 1.35,
                color: AminaVisualLanguage.secondary(context),
              ),
            ),
          ),
          children: children,
        ),
      ),
    );
  }

  String _medicalSummary(AppLocalizations l10n) {
    if (!_hasPersistedProfile) return l10n.profileMedicalSectionHint;

    final diabetes = switch (_diabetesType) {
      'type1' => l10n.diabetesType1,
      'type2' => l10n.diabetesType2,
      'gestational' => l10n.diabetesGestational,
      'pre' => l10n.diabetesPreDiabetes,
      'other' => _profileUiText(context,
        fr: 'Autre diagnostic déclaré',
        en: 'Another declared condition',
        ar: 'تشخيص آخر مصرّح به',
      ),
      'unknown' => _profileUiText(context,
        fr: 'Diagnostic non précisé',
        en: 'Diagnosis not specified',
        ar: 'لم يحدد التشخيص',
      ),
      _ => null,
    };
    final treatment = switch (_treatment) {
      'insulin' => l10n.treatmentInsulin,
      'tablets' => _profileUiText(context,
        fr: 'Médicaments déclarés',
        en: 'Medicines I take',
        ar: 'أدوية أتناولها',
      ),
      'lifestyle' => _profileUiText(context,
        fr: 'Habitudes de vie',
        en: 'Lifestyle measures',
        ar: 'نمط الحياة',
      ),
      'other' => _profileUiText(context,
        fr: 'Autre traitement déclaré',
        en: 'Other declared treatment',
        ar: 'علاج آخر مصرّح به',
      ),
      'unknown' => _profileUiText(context,
        fr: 'Traitement non précisé',
        en: 'Treatment not specified',
        ar: 'لم يحدد العلاج',
      ),
      _ => null,
    };
    final reported = _declaredTreatments.state == D7TreatmentStatus.declared
        ? _declaredTreatments.codes.map((code) => switch (code) {
            'insulin' => l10n.treatmentInsulin,
            'oral_meds' => _profileUiText(context, fr: 'Médicaments oraux',
                en: 'Oral medicines', ar: 'أدوية فموية'),
            'lifestyle' => _profileUiText(context, fr: 'Habitudes de vie',
                en: 'Lifestyle measures', ar: 'نمط الحياة'),
            'other' => _profileUiText(context, fr: 'Autre traitement déclaré',
                en: 'Other reported treatment', ar: 'علاج آخر مصرّح به'),
            _ => code,
          }).join(' + ')
        : switch (_declaredTreatments.state) {
            D7TreatmentStatus.unsure => _profileUiText(context,
                fr: 'Traitements inconnus', en: 'Treatments unknown',
                ar: 'العلاجات غير معروفة'),
            D7TreatmentStatus.noneDeclared => _profileUiText(context,
                fr: 'Aucun traitement déclaré', en: 'No treatment reported',
                ar: 'لا يوجد علاج مصرّح به'),
            _ => treatment,
          };
    final parts = <String>[
      if (diabetes != null) diabetes,
      if (reported != null) reported,
      _unit,
    ];
    return parts.join(' · ');
  }

  Widget _buildIASetupCard(AppLocalizations l10n) {
    return InkWell(
      onTap: () => context.push('/preferences'),
      borderRadius: BorderRadius.circular(24),
      child: Container(
        padding: const EdgeInsets.all(20),
        decoration: BoxDecoration(
          color: AminaVisualLanguage.actionGreen.withValues(alpha: 0.05),
          borderRadius: BorderRadius.circular(AminaTheme.radius2XL),
          border: Border.all(
            color: AminaVisualLanguage.actionGreen.withValues(alpha: 0.2),
          ),
          boxShadow: AminaTheme.shadowClinical,
        ),
        child: Row(
          children: [
            Container(
              width: 48,
              height: 48,
              decoration: BoxDecoration(
                gradient: AminaVisualLanguage.primaryGradient,
                borderRadius: BorderRadius.circular(12),
              ),
              child: const Icon(
                Icons.auto_awesome,
                color: Colors.white,
                size: 24,
              ),
            ),
            const SizedBox(width: 16),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    _profileActionCopy(
                      context,
                      fr: 'Langue et pays',
                      en: 'Language & country',
                      ar: 'اللغة والبلد',
                    ),
                    style: const TextStyle(
                      fontWeight: FontWeight.w800,
                      fontSize: 16,
                    ),
                  ),
                  Text(
                    _profileActionCopy(
                      context,
                      fr: 'Français · English · العربية',
                      en: 'Français · English · العربية',
                      ar: 'Français · English · العربية',
                    ),
                    style: TextStyle(
                      color: AminaVisualLanguage.secondary(context),
                      fontSize: 13,
                    ),
                  ),
                ],
              ),
            ),
            const Icon(Icons.chevron_right, color: AminaVisualLanguage.actionGreen),
          ],
        ),
      ),
    );
  }

  Widget _buildSectionTitle(IconData icon, String title) {
    return Row(
      children: [
        Icon(icon, size: 20, color: AminaVisualLanguage.primaryText(context)),
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            title,
            softWrap: true,
            style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w800),
          ),
        ),
      ],
    );
  }

  Widget _buildChoiceGrid(
    List<String> labels,
    List<String> values,
    String? current,
    Function(String) onSelect,
  ) {
    return Wrap(
      spacing: 10,
      runSpacing: 10,
      children: List.generate(labels.length, (index) {
        final isSelected = current == values[index];
        return InkWell(
          onTap: () => onSelect(values[index]),
          borderRadius: BorderRadius.circular(12),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
            decoration: BoxDecoration(
              color: isSelected
                  ? AminaVisualLanguage.actionGreen
                  : Colors.grey.withValues(alpha: 0.05),
              borderRadius: BorderRadius.circular(12),
              border: Border.all(
                color: isSelected ? AminaVisualLanguage.actionGreen : Colors.transparent,
              ),
            ),
            child: Text(
              labels[index],
              style: TextStyle(
                fontWeight: FontWeight.w700,
                color: isSelected ? Colors.white : AminaVisualLanguage.primaryText(context),
              ),
            ),
          ),
        );
      }),
    );
  }

  Widget _buildTextField(
    String label,
    TextEditingController controller,
    AppLocalizations l10n,
  ) {
    return AminaTextField(
      label: label,
      hint: l10n.enterValue,
      controller: controller,
      keyboardType: TextInputType.number,
    );
  }
}
