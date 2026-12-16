// Dedicated synthetic hosted-review candidate. Not a product bootstrap,
// not an audit admission, no real patient identity, credential or database.
import 'dart:async';
import 'dart:convert';
import 'dart:ui' show FrameTiming, FramePhase;
import 'hosted_first_frame_wakeup.dart';
import 'dart:js_interop';
import 'd10_hosted_screen.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/features/auth/onboarding_chat_screen.dart';
import 'package:amina/features/companion/companion_premium_screen.dart';
import 'package:amina/features/dashboard/dashboard_premium_screen.dart';
import 'package:amina/features/journal/add_log_screen.dart';
import 'package:amina/features/journal/journal_screen.dart';
import 'package:amina/features/journal/reports_screen.dart';
import 'package:amina/features/navigation/main_shell.dart';
import 'package:amina/features/profile/profile_screen.dart';
import 'package:amina/services/api_client.dart';
import 'package:amina/services/app_lock_authenticator.dart';
import 'package:amina/services/app_lock_service.dart';
import 'package:amina/services/audit_access_policy.dart';
import 'package:amina/modules/module_registry.dart';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/local_meal_personalization_store.dart';
import 'package:drift/drift.dart' show Value;
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:go_router/go_router.dart';
import 'package:amina/services/auth_service.dart';
import 'package:amina/services/consent_evidence_store.dart';
import 'package:amina/services/consent_service.dart';
import 'package:amina/services/d1_cutover_policy.dart';
import 'package:amina/services/firebase_migration_policy.dart';
import 'package:amina/services/locale_preference_service.dart';
import 'package:amina/services/modules_provider.dart';
import 'package:amina/services/patient_meal_session.dart';
import 'package:amina/services/sync_service.dart';
import 'package:drift/wasm.dart';
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:sqlite3/wasm.dart';


@JS('iaminaHostedState')
external set _state(JSFunction callback);
@JS('iaminaHostedRows')
external set _rows(JSFunction callback);
@JS('iaminaHostedBootMark')
external void _bootMark(JSString stage);
@JS('iaminaHostedBootTiming')
external void _bootTiming(JSNumber rasterFinishMs);
class _MemoryStorage implements FlutterSecureStorage {
  final Map<String, String> _values = {};
  @override
  dynamic noSuchMethod(Invocation invocation) {
    final key = invocation.namedArguments[#key];
    if (key is String) {
      if (invocation.memberName == #read) {
        return Future<String?>.value(_values[key]);
      }
      if (invocation.memberName == #write) {
        final value = invocation.namedArguments[#value] as String?;
        if (value == null) {
          _values.remove(key);
        } else {
          _values[key] = value;
        }
        return Future<void>.value();
      }
      if (invocation.memberName == #delete) {
        _values.remove(key);
        return Future<void>.value();
      }
    }
    return super.noSuchMethod(invocation);
  }
}

class _RefuseAuthenticator implements AppLockAuthenticator {
  @override
  Future<AppLockCapability> capability() async => AppLockCapability.unavailable;
  @override
  Future<AppLockCredential> enroll() async =>
      throw const AppLockException('synthetic_visual_only');
  @override
  Future<AppLockAssertion> unlock(AppLockCredential credential) async =>
      throw const AppLockException('synthetic_visual_only');
}


const _origin = String.fromEnvironment('IAMINA_HOSTED_REVIEW_ORIGIN');
const _enabled = bool.fromEnvironment('IAMINA_HOSTED_REVIEW_CANDIDATE');
const _proof = bool.fromEnvironment('IAMINA_HOSTED_REVIEW_PROOF');
bool _eligible() => _enabled && kD1CutoverCandidate &&
    !kD1SyntheticEntryCandidate && kOfflineDemo &&
    !kFirebaseMigrationEnabled && !kRemoteAccountEnrollmentEnabled &&
    !kRemoteAccountSignInEnabled && !AuditAccessPolicy.compiledIn &&
    Uri.base.scheme == 'https' && _origin.isNotEmpty &&
    Uri.base.origin == _origin && Uri.base.path == '/' &&
    Uri.base.queryParametersAll['recette']?.length == 1 &&
    Uri.base.queryParameters['recette'] == 'synthetic';

void _refuse() => runApp(const Directionality(
  textDirection: TextDirection.ltr,
  child: ColoredBox(color: Colors.white, child: Center(
    child: Text('RECETTE_REFUSEE', style: TextStyle(color: Colors.black, fontSize: 16, locale: Locale('fr'))),
  )),
));

Future<void> _seed(AppDatabase db) async {
  if (!db.isSyntheticTestVault || db.patientVaultScope?.nativeDjangoUserId != null ||
      db.patientVaultScope?.databaseName.startsWith('amina_vault_v1_device_') != true) {
    throw StateError('Synthetic-only fixture required');
  }
  final now = DateTime.now();
  await db.transaction(() async {
    await db.into(db.patientProfiles).insert(PatientProfilesCompanion.insert(
      userId: const Value(1), updatedAt: now,
      diabetesType: const Value('type2'), unitPreference: const Value('mg/dL'),
    ));
    for (var day = 20; day >= 0; day--) {
      for (var slot = 0; slot < 3; slot++) {
        final at = now.subtract(Duration(days: day, hours: 1 + slot * 3));
        final suffix = (day * 3 + slot + 1).toString().padLeft(12, '0');
        await db.into(db.logEntries).insert(LogEntriesCompanion.insert(
          createdAt: at, loggedAt: Value(at),
          clientUuid: '10000000-0000-4000-8000-$suffix',
          bloodSugar: (98 + (day * 7 + slot * 29) % 67).toDouble(),
          glycemicContext: Value(slot == 0 ? 'fasting' : 'post_meal'),
          syncStatus: const Value('synced'),
        ));
      }
    }
  });
}

const _externalRoutes = {'/companion/chat', '/importer', '/pulper', '/cgm', '/consent',
  '/login', '/reset-password', '/app-lock/setup', '/app-lock/unlock'};
class _Unavailable extends StatelessWidget {
  const _Unavailable();
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(leading: BackButton(onPressed: () => context.go('/dashboard'))),
    body: Center(child: Text(Localizations.localeOf(context).languageCode == 'ar'
        ? 'غير متاح في النسخة التجريبية المعزولة'
        : 'Indisponible dans la recette isolée')),
  );
}

class _Closed extends StatelessWidget {
  const _Closed();
  @override
  Widget build(BuildContext context) => const Scaffold(
    body: Center(child: Text('Session de recette terminée — actualiser pour recommencer')),
  );
}

SemanticsHandle? _semantics;

ThemeData _timedBootTheme({required bool dark}) {
  final name = dark ? 'dark-theme' : 'light-theme';
  _bootMark('$name-start'.toJS);
  final theme = AminaVisualLanguage.harmonize(dark ? AminaTheme.dark : AminaTheme.light);
  _bootMark('$name-end'.toJS);
  return theme;
}

Future<void> main() async {
  if (!_eligible()) {
    WidgetsFlutterBinding.ensureInitialized();
    _refuse();
    return;
  }
  _bootMark('dart-entry'.toJS);
  WidgetsFlutterBinding.ensureInitialized();
  _semantics ??= SemanticsBinding.instance.ensureSemantics();
  final storage = _MemoryStorage();
  var authRequests = 0;
  final auth = AuthService(storage: storage, httpClient: MockClient((_) async {
    authRequests++;
    return http.Response('{}', 403);
  }));
  await auth.initialize();
  await auth.enrollLocalDevice();
  final scope = await auth.resolvePatientVaultScope();
  if (scope == null || auth.isAuditSession || auth.hasRemoteApiCredential ||
      !scope.databaseName.startsWith('amina_vault_v1_device_')) {
    _refuse(); return;
  }
  _bootMark('auth-ready'.toJS);
  final sqlite = await WasmSqlite3.loadFromUrl(Uri.base.resolve('sqlite3.wasm'));
  _bootMark('sqlite-ready'.toJS);
  sqlite.registerVirtualFileSystem(InMemoryFileSystem(), makeDefault: true);
  final db = AppDatabase.testPatientVault(
    WasmDatabase(sqlite3: sqlite, path: '/iamina-hosted-synthetic.sqlite'), scope,
  );
  await _seed(db);
  _bootMark('seed-ready'.toJS);
  final lock = AppLockService(authService: auth, storage: storage,
    authenticator: _RefuseAuthenticator(), protectedLocalStateProbe: () async => true);
  await lock.initialize();
  final api = ApiClient(baseUrl: 'https://iamina-recette-unrouted.invalid',
    authService: auth, canUsePatientSyncTransport: () => false,
    allowClinicalTransportForSyntheticTests: () => false);
  final evidence = ConsentEvidenceStore.forPatientVault(scope, storage: storage);
  final consent = ConsentService()
    ..seedInitialProfile(await db.getProfileForLocalUserId(db.activeProfileRowId))
    ..attachStream(db.watchProfileForLocalUserId(db.activeProfileRowId));
  final sync = SyncService(db, api, canUseNetwork: () => false);
  sync.state.value = SyncUiState.localOnly;
  var retired = false;
  final meals = PatientMealSession(scope: scope, admissionChanges: auth,
    storage: SecureLocalMealPreferenceStorage(storage),
    canUseVault: () => !retired && _eligible() && db.isSyntheticTestVault &&
      identical(db.patientVaultScope, scope) && auth.isAuthenticated &&
      !auth.isAuditSession && !auth.hasRemoteApiCredential);
  auth.addListener(() {
    if (!auth.isAuthenticated || auth.isAuditSession || auth.hasRemoteApiCredential) {
      retired = true;
      meals.retire();
    }
  });
  final locale = LocalePreferenceService(api, storage: storage,
    systemLocale: Locale(Uri.base.queryParameters['lang'] == 'ar' ? 'ar' : 'fr'));
  await locale.refresh();
  await locale.bindCountryScope(scope.databaseName);
  _bootMark('services-ready'.toJS);
  final router = GoRouter(
    initialLocation: '/dashboard',
    refreshListenable: auth,
    redirect: (_, state) {
      if (retired || !auth.isAuthenticated) {
        return state.uri.path == '/closed' ? null : '/closed';
      }
      if (state.uri.path == '/closed') return '/dashboard';
      return null;
    },
    errorBuilder: (_, _) => const _Unavailable(),
    routes: [
      GoRoute(path: '/', redirect: (_, _) => '/dashboard'),
      GoRoute(path: '/closed', builder: (_, _) => const _Closed()),
      GoRoute(path: '/d10-habits', builder: (_, _) => D10HostedScreen(eligible: () => !retired && _eligible() && db.isSyntheticTestVault && auth.isAuthenticated && !auth.isAuditSession && !auth.hasRemoteApiCredential && !api.canSyncClinicalData)),
      GoRoute(path: '/onboarding', builder: (_, _) => const OnboardingChatScreen()),
      GoRoute(path: '/preferences', builder: (_, _) => const OnboardingChatScreen(preferencesOnly: true)),
      GoRoute(path: '/profile', redirect: (_, _) => '/settings'),
      for (final path in _externalRoutes)
        GoRoute(path: path, builder: (_, _) => const _Unavailable()),
      for (final m in ModuleRegistry.all())
        for (final route in m.fullScreenRoutes)
          if (!_externalRoutes.contains(route.path))
            GoRoute(path: route.path, builder: (_, state) => route.builder(state)),
      ShellRoute(builder: (_, _, child) => MainShell(child: child), routes: [
        GoRoute(path: '/settings', builder: (_, _) => const ProfileScreen()),
        for (final m in ModuleRegistry.all())
          for (final route in m.shellRoutes)
            GoRoute(path: route.path, builder: (_, _) => route.builder()),
      ]),
    ],
  );
  final root = GlobalKey();
  final errors = <String>[];
  FlutterError.onError = (details) {
    errors.add(details.exception.runtimeType.toString());
    FlutterError.presentError(details);
  };
  if (_proof) {
    _state = (() {
      final screens = <String>{};
      final logos = <String>{};
      final keys = <String>{};
      final boxes = <String, List<double>>{};
      void inspect(Element element) {
        final w = element.widget;
        if (w is MainShell) screens.add('shell');
        if (w is DashboardPremiumScreen) screens.add('dashboard');
        if (w is JournalScreen) screens.add('journal');
        if (w is ReportsScreen) screens.add('reports');
        if (w is ProfileScreen) screens.add('settings');
        if (w is AddLogScreen) screens.add('add');
        if (w is OnboardingChatScreen) screens.add('onboarding');
        if (w is CompanionPremiumScreen) screens.add('companion');
        if (w is D10HostedScreen) screens.add('d10-habits');
        if (w is _Closed) screens.add('closed');
        if (w is _Unavailable) screens.add('unavailable');
        if (w is Image && w.image is AssetImage) {
          final name = (w.image as AssetImage).assetName;
          if (name.contains('iamina_logo')) logos.add(name);
        }
        final key = w.key;
        if (key is ValueKey<String>) {
          keys.add(key.value);
          final render = element.findRenderObject();
          if (render is RenderBox && render.attached && render.hasSize) {
            final pos = render.localToGlobal(Offset.zero);
            if (pos.dx.isFinite && pos.dy.isFinite) {
              boxes[key.value] = [pos.dx, pos.dy, render.size.width, render.size.height];
            }
          }
        }
        element.visitChildren(inspect);
      }
      root.currentContext?.visitChildElements(inspect);
      return jsonEncode({
        'screens': screens.toList(), 'logos': logos.toList(), 'keys': keys.toList(), 'boxes': boxes,
        'route': router.routeInformationProvider.value.uri.path,
        'locale': locale.locale.languageCode, 'syntheticDb': db.isSyntheticTestVault,
        'audit': auth.isAuditSession, 'remote': auth.hasRemoteApiCredential,
        'clinicalTransport': api.canSyncClinicalData, 'realUnlock': lock.isUnlocked,
        'mealSynthetic': meals.current != null, 'authRequests': authRequests,
        'retired': retired, 'errors': errors.toList(),
      }).toJS;
    }).toJS;
    Future<JSString> readRows() async {
      final rows = await db.getRecentLogs(limit: 1000);
      return jsonEncode({'count': rows.length, 'lastGlucose': rows.isEmpty ? null : rows.first.bloodSugar, 'withMeal': rows.where((r) =>
        r.mealItemsJson != null && r.mealItemsJson!.isNotEmpty && r.mealItemsJson != '[]').length,
        'withPortions': rows.where((r) =>
          r.mealPortionsJson != null && r.mealPortionsJson!.isNotEmpty && r.mealPortionsJson != '[]').length,
      }).toJS;
    }
    _rows = (() => readRows().toJS).toJS;
  }
  _bootMark('run-app'.toJS);
  final binding = WidgetsBinding.instance;
  final firstPostFrame = Completer<void>();
  void observeRasterTiming(List<FrameTiming> timings) {
    if (timings.isNotEmpty) {
      _bootTiming((timings.first.timestampInMicroseconds(FramePhase.rasterFinish) / 1000).toJS);
    }
  }
  binding.addPostFrameCallback((_) {
    _bootMark('post-frame'.toJS);
    binding.addTimingsCallback(observeRasterTiming);
    firstPostFrame.complete();
  });
  runApp(MultiProvider(
    key: root,
    providers: [
      Provider<AppDatabase>.value(value: db),
      ChangeNotifierProvider<AuthService>.value(value: auth),
      ChangeNotifierProvider<AppLockService>.value(value: lock),
      Provider<ApiClient>.value(value: api),
      Provider<SyncService>.value(value: sync),
      ChangeNotifierProvider<PatientMealSession>.value(value: meals),
      Provider<ConsentEvidenceStore>.value(value: evidence),
      ChangeNotifierProvider<ConsentService>.value(value: consent),
      ChangeNotifierProvider<LocalePreferenceService>.value(value: locale),
      ChangeNotifierProvider<ModulesProvider>(create: (_) => ModulesProvider(api)),
      StreamProvider<PatientProfileData?>(create: (_) => db.watchProfileForLocalUserId(db.activeProfileRowId), initialData: null),
      ChangeNotifierProvider<TweaksNotifier>(create: (_) => TweaksNotifier()),
    ],
    child: Consumer2<LocalePreferenceService, TweaksNotifier>(
      builder: (context, l, tweaks, _) => MaterialApp.router(
        title: 'IAMINA — RECETTE SYNTHETIQUE',
        theme: _timedBootTheme(dark: false),
        darkTheme: _timedBootTheme(dark: true),
        themeMode: tweaks.isDark ? ThemeMode.dark : ThemeMode.light,
        routerConfig: router, locale: l.locale,
        localizationsDelegates: const [AppLocalizations.delegate,
          GlobalMaterialLocalizations.delegate, GlobalWidgetsLocalizations.delegate,
          GlobalCupertinoLocalizations.delegate],
        supportedLocales: AppLocalizations.supportedLocales,
        debugShowCheckedModeBanner: false,
        builder: (context, child) => Column(children: [
          Material(color: const Color(0xFFFFE4A1), child: SafeArea(bottom: false,
            child: SizedBox(width: double.infinity, child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 5, horizontal: 8),
              child: Text(l.locale.languageCode == 'ar'
                ? 'نسخة تجريبية — بيانات وهمية فقط'
                : 'RECETTE — DONNEES FICTIVES UNIQUEMENT',
                textAlign: TextAlign.center, style: const TextStyle(color: Colors.black, fontSize: 11),
              ),
            )),
          )),
          Expanded(child: child!),
        ]),
      ),
    ),
  ));
  // The web engine reports buffered raster timings only on subsequent
  // raster submissions. A quiet first screen can otherwise wait indefinitely.
  // Keep the actual engine witness; request at most five additional frames.
  await firstPostFrame.future;
  try {
    await awaitHostedFirstFrame(
      rasterized: binding.waitUntilFirstFrameRasterized,
      requestFrame: (attempt) {
        if (!binding.firstFrameRasterized && binding.framesEnabled) {
          _bootMark('raster-kick-$attempt'.toJS);
          binding.scheduleFrame();
        }
      },
    );
  } finally {
    binding.removeTimingsCallback(observeRasterTiming);
  }
  _bootMark('first-frame'.toJS);
  // The global handle keeps semantics enabled for the isolated page.
}
