// RECETTE-COMPLETE-01: loopback-only visual qualification, NOT a hosted
// product entrypoint. No production bootstrap, patient admission or vault.
import 'dart:convert';
import 'dart:js_interop';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/features/auth/onboarding_chat_screen.dart';
import 'package:amina/features/companion/companion_premium_screen.dart';
import 'package:amina/features/dashboard/dashboard_premium_screen.dart';
import 'package:amina/features/journal/add_log_screen.dart';
import 'package:amina/features/journal/journal_screen.dart';
import 'package:amina/features/journal/reports_screen.dart';
import 'package:amina/features/navigation/main_shell.dart';
import 'package:amina/features/profile/profile_screen.dart';
import 'package:amina/main.dart' show AminaApp;
import 'package:amina/routes/app_router.dart';
import 'package:amina/services/api_client.dart';
import 'package:amina/services/app_lock_authenticator.dart';
import 'package:amina/services/app_lock_service.dart';
import 'package:amina/services/audit_access_policy.dart';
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

@JS('iaminaRecetteRead')
external set _read(JSFunction callback);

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

SemanticsHandle? recetteSemantics;

bool _eligible() =>
    const bool.fromEnvironment('IAMINA_RECETTE_LOCAL_PROBE') &&
    kD1CutoverCandidate &&
    !kD1SyntheticEntryCandidate &&
    kOfflineDemo &&
    !kFirebaseMigrationEnabled &&
    !kRemoteAccountEnrollmentEnabled &&
    Uri.base.scheme == 'http' &&
    Uri.base.host == '127.0.0.1' &&
    AuditAccessPolicy.isAllowed(Uri.base);

// Read-only witness for the refusal widget, never an admission callback.
@JS('iaminaRecetteRefusal')
external set _refusal(JSFunction callback);

void _refused() {
  final label = GlobalKey();
  // A refusal must render without resolving an untrusted browser locale,
  // initializing MaterialApp, or constructing any patient-facing services.
  runApp(Directionality(
    textDirection: TextDirection.ltr,
    child: ColoredBox(
      color: Colors.white,
      child: Center(
        child: Text(
          'RECETTE_REFUSEE',
          key: label,
          locale: const Locale('fr'),
          style: const TextStyle(
            fontFamily: 'Inter',
            fontSize: 16,
            color: Colors.black,
            locale: Locale('fr'),
          ),
        ),
      ),
    ),
  ));
  _refusal = (() {
    final context = label.currentContext;
    final widget = context?.widget;
    final render = context?.findRenderObject();
    if (widget is! Text || render is! RenderBox ||
        !render.attached || !render.hasSize) return '{}'.toJS;
    final offset = render.localToGlobal(Offset.zero);
    return jsonEncode({
      'text': widget.data,
      'x': offset.dx, 'y': offset.dy,
      'width': render.size.width, 'height': render.size.height,
    }).toJS;
  }).toJS;
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  recetteSemantics = SemanticsBinding.instance.ensureSemantics();
  if (!_eligible()) {
    _refused();
    return;
  }

  // No default persistent DB or platform credential store can be opened here.
  final storage = _MemoryStorage();
  var authRequests = 0;
  final auth = AuthService(
    storage: storage,
    httpClient: MockClient((request) async {
      authRequests++;
      return http.Response('{}', 403);
    }),
  );
  await auth.initialize();
  auth.enterAuditSession();
  final scope = PatientVaultScope.auditOnly();
  if (!auth.isAuditSession ||
      auth.hasRemoteApiCredential ||
      (await auth.resolvePatientVaultScope())?.databaseName != scope.databaseName) {
    _refused();
    return;
  }

  final sqlite = await WasmSqlite3.loadFromUrl(Uri.base.resolve('sqlite3.wasm'));
  sqlite.registerVirtualFileSystem(InMemoryFileSystem(), makeDefault: true);
  final db = AppDatabase.testPatientVault(
    WasmDatabase(sqlite3: sqlite, path: '/iamina-recette-memory.sqlite'),
    scope,
  );
  await db.seedDemoData();
  final lock = AppLockService(
    authService: auth,
    storage: storage,
    authenticator: _RefuseAuthenticator(),
    protectedLocalStateProbe: () async => true,
  );
  await lock.initialize();
  final api = ApiClient(
    baseUrl: 'https://iamina-recette-unrouted.invalid',
    authService: auth,
    canUsePatientSyncTransport: () => false,
    allowClinicalTransportForSyntheticTests: () => false,
  );
  final evidence = ConsentEvidenceStore.forPatientVault(scope, storage: storage);
  final consent = ConsentService()
    ..seedInitialProfile(await db.getProfileForLocalUserId(db.activeProfileRowId))
    ..attachStream(db.watchProfileForLocalUserId(db.activeProfileRowId));
  final sync = SyncService(db, api, canUseNetwork: () => false);
  sync.state.value = SyncUiState.localOnly;
  // Deliberately deny D9's admitted-vault meal personalization. A separate
  // synthetic admission/meal qualification is necessary; no fake unlock.
  final meals = PatientMealSession(
    scope: scope, admissionChanges: auth, canUseVault: () => false,
  );
  final locale = LocalePreferenceService(
    api, storage: storage, auditLocale: AuditAccessPolicy.requestedLocale(Uri.base),
  );
  await locale.refresh();
  final router = createAppRouterHolder(
    authService: auth, consentService: consent, appLockService: lock,
  );
  final root = GlobalKey();
  final errors = <String>[];
  FlutterError.onError = (details) {
    errors.add(details.exception.runtimeType.toString());
    FlutterError.presentError(details);
  };
  _read = (() {
    final screens = <String>{};
    final logos = <String>{};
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
      if (w is Image && w.image is AssetImage) {
        final name = (w.image as AssetImage).assetName;
        if (name.contains('iamina_logo')) logos.add(name);
      }
      element.visitChildren(inspect);
    }
    root.currentContext?.visitChildElements(inspect);
    return jsonEncode({
      'screens': screens.toList(),
      'logos': logos.toList(),
      'locale': locale.locale.languageCode,
      'route': router.router.routeInformationProvider.value.uri.path,
      'audit': auth.isAuditSession,
      'remote': auth.hasRemoteApiCredential,
      'clinicalTransport': api.canSyncClinicalData,
      'syntheticDb': db.isSyntheticTestVault,
      'scope': db.patientVaultScope?.databaseName,
      'mealAdmitted': meals.current != null,
      'authRequests': authRequests,
      'errors': errors.toList(),
    }).toJS;
  }).toJS;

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
      StreamProvider<PatientProfileData?>(
        create: (_) => db.watchProfileForLocalUserId(db.activeProfileRowId),
        initialData: null,
      ),
      ChangeNotifierProvider<TweaksNotifier>(create: (_) => TweaksNotifier()),
    ],
    child: AminaApp(router: router.router, appLockService: lock),
  ));
}
