// D7 candidate fixture, test-only. No runtime admission or remote service.
import 'dart:convert';
import 'dart:js_interop';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/data/drift/patient_treatment_declaration_store.dart';
import 'package:amina/features/profile/profile_screen.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/api_client.dart';
import 'package:amina/services/auth_service.dart';
import 'package:amina/services/modules_provider.dart';
import 'package:amina/routes/app_router.dart';
import 'package:go_router/go_router.dart';
import 'package:amina/services/consent_service.dart';
import 'package:amina/services/app_lock_service.dart';
import 'package:drift/drift.dart' as drift;
import 'package:drift/wasm.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:provider/provider.dart';
import 'package:sqlite3/wasm.dart';

@JS('d7Mount')
external set _mount(JSFunction f);
@JS('d7Ui')
external set _ui(JSFunction f);
@JS('d7Read')
external set _read(JSFunction f);

// Synthetic state is confined to this executable, never the product entrypoint.
class FixtureAuth extends AuthService {
  @override bool get isInitialized => true;
  @override bool get isAuthenticated => true;
  @override bool get isAnonymous => false;
  @override bool get isAuditSession => false;
  @override bool get hasRemoteApiCredential => false;
}
class FixtureLock extends AppLockService {
  @override bool get isInitialized => true;
  @override bool get isConfigured => true;
  @override bool get isUnlocked => true;
  @override bool get isExplicitlySkipped => false;
  @override bool get recoveryRequired => false;
}
late AppDatabase db;
late GoRouter router;
final errors = <String>[];

Future<void> mount(bool arabic, bool large) async {
  final sqlite = await WasmSqlite3.loadFromUrl(Uri.base.resolve('sqlite3.wasm'));
  sqlite.registerVirtualFileSystem(InMemoryFileSystem(), makeDefault: true);
  db = AppDatabase.testPatientVault(
    WasmDatabase(sqlite3: sqlite, path: '/synthetic-d7.sqlite'),
    PatientVaultScope.nativeDjango(900001),
  );
  await db.into(db.patientProfiles).insert(PatientProfilesCompanion.insert(
    userId: const drift.Value(900001),
    preferredLanguage: drift.Value(arabic ? 'ar' : 'fr'),
    updatedAt: DateTime.utc(2026, 11, 1),
    diabetesType: const drift.Value('type2'),
    treatment: const drift.Value('tablets'),
    unitPreference: const drift.Value('mg/dL'),
  ));
  await PatientTreatmentDeclarationStore(db).write(
    state: 'declared', codes: ['oral_meds'],
  );
  final auth = FixtureAuth();
  final consent = ConsentService()
    ..seedInitialProfile((await db.getProfileForLocalUserId(900001))!);
  final lock = FixtureLock();
  final api = ApiClient(authService: auth,
      baseUrl: Uri.base.resolve('/forbidden-api').toString(),
      canUsePatientSyncTransport: () => false);
  router = createAppRouterHolder(authService: auth, consentService: consent,
      appLockService: lock).router;
  router.go('/profile?probe=alias');
  final base = AminaVisualLanguage.harmonize(AminaTheme.light);
  final family = arabic ? 'NotoSansArabic' : 'Inter';
  runApp(MultiProvider(
    providers: [
      Provider<AppDatabase>.value(value: db),
      Provider<ApiClient>.value(value: api),
      ChangeNotifierProvider<AuthService>.value(value: auth),
      ChangeNotifierProvider<ConsentService>.value(value: consent),
      ChangeNotifierProvider<AppLockService>.value(value: lock),
      ChangeNotifierProvider<ModulesProvider>.value(value: ModulesProvider(api)),
      Provider<PatientProfileData?>.value(value: null),
    ],
    child: MaterialApp.router(
      routerConfig: router,
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(large ? 2 : 1)),
        child: child!,
      ),
      debugShowCheckedModeBanner: false,
      theme: base.copyWith(
        textTheme: base.textTheme.apply(fontFamily: family,
            fontFamilyFallback: kOfflineFontFallbacks),
        primaryTextTheme: base.primaryTextTheme.apply(fontFamily: family,
            fontFamilyFallback: kOfflineFontFallbacks),
      ),
      locale: Locale(arabic ? 'ar' : 'fr'),
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
    ),
  ));
}

Map<String, Object?> inspectUi() {
  final output = <String, Object?>{'errors': List<String>.of(errors),
    'uri': router.routeInformationProvider.value.uri.toString(),
    'navSettings': 0, 'navProfile': 0, 'settingsSelected': false,
    'readableLabels': <String, Object?>{}, 'subtitles': <String, Object?>{}};
  final keys = {
    'profile-first-use', 'profile-medical-section', 'profile-iamina-section',
    'profile-data-section', 'profile-account-section',
    'profile-ramadan-section', 'profile-privacy-section',
    'profile-notifications-section', 'profile-data-cgm',
    'profile-notifications-inbox', 'mobile-nav-/settings',
    'cgm-wizard-source-dexcom', 'amina-page-exit',
  };
  Map<String, Object?>? rect(Element element) {
    final box = element.findRenderObject();
    if (box is! RenderBox || !box.attached || !box.hasSize) return null;
    final p = box.localToGlobal(Offset.zero);
    if (!p.dx.isFinite || !p.dy.isFinite) return null;
    return {'x': p.dx, 'y': p.dy, 'w': box.size.width, 'h': box.size.height};
  }
  void visit(Element element, String? section) {
    final widget = element.widget;
    if (widget is ProfileScreen) {
      output['direction'] = Directionality.of(element).name;
      output['textScale'] = MediaQuery.textScalerOf(element).scale(10)/10;
    }
    if (widget is Semantics && widget.properties.button == true) {
      final label = widget.properties.label;
      if (const ['Paramètres','Settings','الإعدادات'].contains(label)) {
        output['navSettings'] = (output['navSettings'] as int) + 1;
        output['settingsSelected'] = widget.properties.selected == true;
        final bounds = rect(element);
        if (bounds != null) output['settingsNav'] = bounds;
      }
      if (const ['Profil','Profile','الملف الشخصي'].contains(label)) {
        output['navProfile'] = (output['navProfile'] as int) + 1;
      }
    }
    // The actual profile scroll viewport, not a guessed header height.
    if (widget is SingleChildScrollView && !output.containsKey('scrollViewport')) {
      final bounds = rect(element);
      if (bounds != null) output['scrollViewport'] = bounds;
    }
    final key = widget.key;
    if (key is ValueKey<String> && key.value == 'd7-readable-bottom-nav') {
      output['readableNav'] = rect(element);
    }
    if (key is ValueKey<String> && key.value.startsWith('mobile-nav-')) {
      final bounds = rect(element);
      if (bounds != null) output[key.value] = bounds;
    }
    if (widget is Text && key is ValueKey<String>) {
      final paragraph = element.findRenderObject();
      if (paragraph is RenderParagraph && paragraph.attached && paragraph.hasSize) {
        final text = widget.data ?? '';
        final wordLines = <int>[];
        for (final word in RegExp(r'\S+').allMatches(text)) {
          final boxes = paragraph.getBoxesForSelection(
            TextSelection(baseOffset: word.start, extentOffset: word.end));
          final tops = <double>[];
          for (final box in boxes) {
            if (!tops.any((top) => (top-box.top).abs() < 2)) tops.add(box.top);
          }
          wordLines.add(tops.length);
        }
        final info = {'text': widget.data, 'exceeded': paragraph.didExceedMaxLines,
          'maxLines': widget.maxLines, 'bounds': rect(element), 'wordLines': wordLines};
        if (key.value.startsWith('d7-readable-label-')) {
          (output['readableLabels'] as Map<String, Object?>)[key.value.substring(18)] = info;
        }
        if (key.value == 'd7-section-subtitle' && section != null) {
          (output['subtitles'] as Map<String, Object?>)[section] = info;
        }
      }
    }
    if (key is ValueKey<String> && keys.contains(key.value)) {
      section = key.value;
      final bounds = rect(element);
      if (bounds != null) output[section] = bounds;
    }
    if (section != null && widget is ListTile && !output.containsKey('$section-header')) {
      final bounds = rect(element);
      if (bounds != null) output['$section-header'] = bounds;
    }
    element.visitChildren((child) => visit(child, section));
  }
  final root = WidgetsBinding.instance.rootElement;
  if (root != null) visit(root, null);
  // Observe focus without invoking handlers or mutating the widget tree.
  bool inTile = false;
  FocusManager.instance.primaryFocus?.context?.visitAncestorElements((element) {
    if (element.widget is ListTile) inTile = true;
    final key = element.widget.key;
    if (inTile && key is ValueKey<String> &&
        const {'profile-medical-section','profile-iamina-section',
          'profile-data-section','profile-privacy-section',
          'profile-notifications-section','profile-account-section'}.contains(key.value)) {
      output['focusedHeader'] = key.value;
      return false;
    }
    return true;
  });
  return output;
}

Future<JSString> readState() async {
  final rows = await db.select(db.patientProfiles).get();
  final treatment = await PatientTreatmentDeclarationStore(db).read();
  return jsonEncode({
    'rows': rows.map((r) => r.toJson()).toList(),
    'treatment': treatment == null ? null : {
      'state': treatment.state, 'codes': treatment.codes,
      'generation': treatment.localGeneration, 'sync': treatment.syncStatus,
    },
    'logs': await db.countLogs(),
  }).toJS;
}
void main() {
  WidgetsFlutterBinding.ensureInitialized();
  FlutterError.onError = (details) {
    errors.add(details.exceptionAsString());
    FlutterError.presentError(details);
  };
  _mount = ((JSBoolean ar, JSBoolean large) =>
      mount(ar.toDart, large.toDart).then((_) => true.toJS).toJS).toJS;
  _ui = (() => jsonEncode(inspectUi()).toJS).toJS;
  _read = (() => readState().toJS).toJS;
}
