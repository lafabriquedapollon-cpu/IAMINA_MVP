import 'dart:async';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../core/theme/app_theme.dart';
import '../data/drift/database.dart';
import '../data/drift/patient_vault_scope.dart';
import '../main.dart' show AminaApp;
import '../routes/app_router.dart';
import 'api_client.dart';
import 'app_lock_service.dart';
import 'auth_service.dart';
import 'consent_evidence_store.dart';
import 'consent_service.dart';
import 'd3_preferences_access.dart';
import 'locale_preference_service.dart';
import 'modules_provider.dart';
import 'offline_demo_audit_seed.dart';
import 'patient_vault_session_controller.dart';
import 'patient_meal_session.dart';
import 'sync_service.dart';

/// Each subtree holds ONLY ONE physical patient vault and its own consent,
/// profile stream, sync queue and router. No legacy 'amina' database is
/// injected into patient-facing providers.
class _VaultBindings {
  final AppDatabase db;
  final PatientVaultScope scope;
  final ConsentEvidenceStore evidence;
  final ConsentService consent;
  final SyncService sync;
  final AppRouterHolder router;
  final int authEpoch;
  final PatientMealSession meals;
  final D3PreferencesAccess d3Preferences;
  bool syncStarted = false;

  _VaultBindings(this.db, this.scope, this.evidence, this.consent,
      this.sync, this.router, this.authEpoch, this.meals, this.d3Preferences);

  void dispose() {
    d3Preferences.dispose();
    meals.dispose();
    router.dispose();
    consent.dispose();
    sync.dispose();
    // The vault controller exclusively owns and closes the physical DB.
  }
}

class PatientVaultAppHost extends StatefulWidget {
  final AuthService auth;
  final ApiClient api;
  final AppLockService appLock;
  final LocalePreferenceService locale;
  final PatientVaultSessionController controller;
  final bool auditAllowed;

  const PatientVaultAppHost({
    super.key,
    required this.auth,
    required this.api,
    required this.appLock,
    required this.locale,
    required this.controller,
    required this.auditAllowed,
  });

  @override
  State<PatientVaultAppHost> createState() => _PatientVaultAppHostState();
}

class _PatientVaultAppHostState extends State<PatientVaultAppHost> {
  late final AppDatabase _guestDatabase;
  late final AppRouterHolder _guestRouter;
  _VaultBindings? _bindings;
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    // Guest login only: this synthetic audit namespace is never a clinical
    // account, nor can it access quarantined pre-D7 'amina' rows.
    _guestDatabase = AppDatabase.forPatientVault(
      PatientVaultScope.auditOnly(),
    );
    _guestRouter = createAppRouterHolder(authService: widget.auth);
    widget.controller.addListener(_onVaultChanged);
    widget.appLock.addListener(_onLockChanged);
    unawaited(_bindCurrentVault());
  }

  void _onLockChanged() => _maybeStartSync();

  void _maybeStartSync() {
    final current = _bindings;
    if (current == null ||
        current.authEpoch != AuthService.authEpoch ||
        !widget.appLock.isUnlocked ||
        !widget.auth.hasRemoteApiCredential ||
        current.scope.nativeDjangoUserId == null) {
      return;
    }
    if (current.syncStarted) {
      // A lock transition may have interrupted an upload or a GET.
      // Resume safely on unlock; never reuse the retired account's sync.
      unawaited(current.sync.resumeAfterUnlock());
      return;
    }
    current.syncStarted = true;
    current.sync.init();
  }

  void _retire(_VaultBindings old) {
    // First remove providers from the widget tree, then dispose stream/router
    // clients after the frame. Auth epoch already stops stale sync egress.
    old.d3Preferences.retire();
    old.meals.retire();
    WidgetsBinding.instance.addPostFrameCallback((_) => old.dispose());
  }

  void _onVaultChanged() {
    if (_bindings != null &&
        widget.controller.activeDatabase == _bindings?.db) {
      return;
    }
    // Clear A's country before B can enter the patient-facing widget tree.
    unawaited(widget.locale.bindCountryScope(null));
    final old = _bindings;
    _bindings = null;
    ++_generation;
    if (old != null) _retire(old);
    if (mounted) setState(() {});
    unawaited(_bindCurrentVault());
  }

  Future<void> _bindCurrentVault() async {
    final db = widget.controller.activeDatabase;
    final scope = widget.controller.activeScope;
    if (db == null || scope == null || !mounted) return;
    if (db == _bindings?.db) return;
    final epoch = AuthService.authEpoch;
    final generation = ++_generation;
    final evidence = ConsentEvidenceStore.forPatientVault(scope);
    bool hasVerifiedEvidence = false;
    bool withdrawalPending = false;
    try {
      withdrawalPending = await evidence.hasWithdrawalPending();
      hasVerifiedEvidence = !withdrawalPending && await evidence.hasCurrentEvidence();
    } catch (_) {
      // Unknown secure storage state must fail closed and remain retryable.
      withdrawalPending = true;
      hasVerifiedEvidence = false;
    }
    if (!mounted || generation != _generation ||
        widget.controller.activeDatabase != db ||
        epoch != AuthService.authEpoch) {
      return;
    }
    try {
      await seedOfflineDemoAuditData(
        db, auditAllowed: widget.auditAllowed, offlineDemo: kOfflineDemo,
      );
      final profile = await db.getProfileForLocalUserId(db.activeProfileRowId);
      if (!mounted || generation != _generation ||
          widget.controller.activeDatabase != db ||
          epoch != AuthService.authEpoch) {
        return;
      }
      final consent = ConsentService(hasVerifiedEvidence: hasVerifiedEvidence)
        ..seedInitialProfile(profile)
        ..attachStream(db.watchProfileForLocalUserId(db.activeProfileRowId));
      if (withdrawalPending) consent.markWithdrawalPending();
      final sync = SyncService(
        db,
        widget.api,
        canUseNetwork: () =>
            mounted &&
            widget.appLock.isUnlocked &&
            widget.auth.hasRemoteApiCredential &&
            widget.controller.activeDatabase == db &&
            AuthService.authEpoch == epoch,
      );
      final router = createAppRouterHolder(
        authService: widget.auth,
        consentService: consent,
        appLockService: widget.appLock,
      );
      final meals = PatientMealSession(
        scope: scope,
        admissionChanges: Listenable.merge([
          widget.controller, widget.appLock, widget.auth,
        ]),
        canUseVault: () =>
            mounted &&
            widget.auth.isInitialized &&
            widget.auth.isAuthenticated &&
            !widget.auth.isAnonymous &&
            !widget.auth.isAuditSession &&
            widget.appLock.isInitialized &&
            widget.appLock.isConfigured &&
            widget.appLock.isUnlocked &&
            !widget.appLock.isExplicitlySkipped &&
            identical(widget.controller.activeDatabase, db) &&
            widget.controller.activeScope?.databaseName == scope.databaseName &&
            AuthService.authEpoch == epoch &&
            (scope.nativeDjangoUserId == null
                ? !widget.auth.hasRemoteApiCredential
                : widget.auth.boundNativeAccountId == scope.nativeDjangoUserId &&
                    widget.auth.hasRemoteApiCredential),
      );
      final d3Preferences = D3PreferencesAccess(
        admissionChanges: Listenable.merge([
          widget.controller, widget.appLock, widget.auth,
        ]),
        canUse: () =>
            mounted &&
            widget.api.canSyncClinicalData &&
            widget.auth.isInitialized &&
            widget.auth.isAuthenticated &&
            !widget.auth.isAnonymous &&
            !widget.auth.isAuditSession &&
            widget.appLock.isInitialized &&
            widget.appLock.isConfigured &&
            widget.appLock.isUnlocked &&
            !widget.appLock.isExplicitlySkipped &&
            identical(widget.controller.activeDatabase, db) &&
            widget.controller.activeScope?.databaseName == scope.databaseName &&
            scope.nativeDjangoUserId != null &&
            widget.auth.boundNativeAccountId == scope.nativeDjangoUserId &&
            widget.auth.hasRemoteApiCredential &&
            AuthService.authEpoch == epoch,
        read: (locale) async {
          final response = await widget.api.client.get(Uri(
            path: '/api/v1/account/ai-feature-intents',
            queryParameters: {'locale': locale},
          ));
          final body = response.body;
          if (!response.isSuccessful || body is! Map<String, dynamic>) {
            throw StateError('Preferences unavailable');
          }
          return body;
        },
        write: (feature, body) async {
          final response = await widget.api.client.put(
            Uri(path: '/api/v1/account/ai-feature-intents/$feature'),
            body: body,
          );
          final result = response.body;
          if (!response.isSuccessful || result is! Map ||
              result['feature'] != feature ||
              result['revision'] != (body['expected_revision'] as int) + 1 ||
              result['intent_enabled'] != body['enabled'] ||
              result['activation_available'] != false ||
              result['external_ai_authorized'] != false) {
            throw StateError('Preference not confirmed');
          }
        },
      );
      final bundle = _VaultBindings(
        db, scope, evidence, consent, sync, router, epoch, meals, d3Preferences,
      );
      if (!mounted || generation != _generation ||
          widget.controller.activeDatabase != db ||
          epoch != AuthService.authEpoch) {
        bundle.dispose();
        return;
      }
      // Resolve the country under this verified vault namespace before
      // rendering patient UI. Stale A->B->A async responses are discarded.
      await widget.locale.bindCountryScope(scope.databaseName);
      if (!mounted || generation != _generation ||
          widget.controller.activeDatabase != db ||
          epoch != AuthService.authEpoch) {
        bundle.dispose();
        return;
      }
      setState(() => _bindings = bundle);
      _maybeStartSync();
    } catch (_) {
      // Any inaccessible/migrating vault must stay fail-closed. No legacy
      // fallback or cross-account copy is ever attempted.
    }
  }

  @override
  void dispose() {
    ++_generation;
    widget.controller.removeListener(_onVaultChanged);
    widget.appLock.removeListener(_onLockChanged);
    final b = _bindings;
    if (b != null) b.dispose();
    _guestRouter.dispose();
    unawaited(_guestDatabase.close());
    super.dispose();
  }

  Widget _buildAuditLockPreview() => MultiProvider(
    providers: [
      Provider<AppDatabase>.value(value: _guestDatabase),
      ChangeNotifierProvider<AuthService>.value(value: widget.auth),
      ChangeNotifierProvider<AppLockService>.value(value: widget.appLock),
      Provider<ApiClient>.value(value: widget.api),
      ChangeNotifierProvider<LocalePreferenceService>.value(value: widget.locale),
      ChangeNotifierProvider<TweaksNotifier>(create: (_) => TweaksNotifier()),
    ],
    child: AminaApp(router: _guestRouter.router, appLockService: widget.appLock),
  );

  @override
  Widget build(BuildContext context) {
    // Only loopback+compile-time audit visual previews may render an app-lock
    // route before resolving a patient vault. No clinical vault or consent
    // provider is ever exposed in this synthetic preview.
    final auditLockVisual = widget.auditAllowed &&
        widget.auth.isAuditSession &&
        Uri.base.queryParameters['audit'] == 'visual-cert' &&
        Uri.base.fragment.startsWith('/app-lock/');
    if (auditLockVisual) return _buildAuditLockPreview();

    final bundle = _bindings;
    if (bundle != null &&
        widget.controller.activeDatabase == bundle.db &&
        bundle.authEpoch == AuthService.authEpoch) {
      return MultiProvider(
        key: ValueKey('d7-patient-vault-${bundle.scope.databaseName}'),
        providers: [
          Provider<AppDatabase>.value(value: bundle.db),
          ChangeNotifierProvider<AuthService>.value(value: widget.auth),
          ChangeNotifierProvider<AppLockService>.value(value: widget.appLock),
          Provider<ApiClient>.value(value: widget.api),
          Provider<SyncService>.value(value: bundle.sync),
          ChangeNotifierProvider<PatientMealSession>.value(value: bundle.meals),
          ChangeNotifierProvider<D3PreferencesAccess>.value(value: bundle.d3Preferences),
          Provider<ConsentEvidenceStore>.value(value: bundle.evidence),
          ChangeNotifierProvider<ConsentService>.value(value: bundle.consent),
          ChangeNotifierProvider<LocalePreferenceService>.value(
            value: widget.locale,
          ),
          ChangeNotifierProvider<ModulesProvider>(
            create: (_) => ModulesProvider(widget.api)..refresh(),
          ),
          StreamProvider<PatientProfileData?>(
            create: (_) => bundle.db.watchProfileForLocalUserId(
              bundle.db.activeProfileRowId,
            ),
            initialData: null,
          ),
          ChangeNotifierProvider<TweaksNotifier>(
            create: (_) => TweaksNotifier(),
          ),
        ],
        child: AminaApp(router: bundle.router.router, appLockService: widget.appLock),
      );
    }

    if (!widget.controller.isResolving && !widget.auth.isAuthenticated) {
      return MultiProvider(
        providers: [
          Provider<AppDatabase>.value(value: _guestDatabase),
          ChangeNotifierProvider<AuthService>.value(value: widget.auth),
          ChangeNotifierProvider<AppLockService>.value(value: widget.appLock),
          Provider<ApiClient>.value(value: widget.api),
          ChangeNotifierProvider<LocalePreferenceService>.value(
            value: widget.locale,
          ),
          ChangeNotifierProvider<TweaksNotifier>(
            create: (_) => TweaksNotifier(),
          ),
        ],
        child: AminaApp(router: _guestRouter.router, appLockService: widget.appLock),
      );
    }

    // A verified local patient namespace is unavailable or being switched.
    // Never show the previous patient's screen, even for one new route.
    return MaterialApp(
      home: Scaffold(
        body: Center(
          child: widget.controller.isResolving
              ? const CircularProgressIndicator()
              : Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Icon(Icons.lock_outline, size: 40),
                    const SizedBox(height: 12),
                    Text(switch (widget.locale.locale.languageCode) {
                      'fr' => 'Session patient indisponible. Reconnexion requise.',
                      'ar' => 'جلسة المريض غير متاحة. يجب تسجيل الدخول مجددًا.',
                      _ => 'Patient session unavailable. Please sign in again.',
                    }),
                    TextButton(
                      onPressed: () => unawaited(widget.auth.signOut()),
                      child: Text(switch (widget.locale.locale.languageCode) {
                        'fr' => 'Se déconnecter',
                        'ar' => 'تسجيل الخروج',
                        _ => 'Sign out',
                      }),
                    ),
                  ],
                ),
        ),
      ),
    );
  }
}
