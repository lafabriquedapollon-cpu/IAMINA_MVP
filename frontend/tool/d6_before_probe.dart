// D6 Reports reference fixture, test-only. No runtime admission or remote service.
import 'dart:convert';
import 'dart:js_interop';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/data/drift/patient_treatment_declaration_store.dart';
import 'package:amina/features/journal/reports_screen.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/api_client.dart';
import 'package:amina/services/auth_service.dart';
import 'package:amina/services/consent_service.dart';
import 'package:amina/services/app_lock_service.dart';
import 'package:drift/drift.dart' as drift;
import 'package:drift/wasm.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:sqlite3/wasm.dart';

@JS('d6Mount')
external set _mount(JSFunction f);
@JS('d6Ui')
external set _ui(JSFunction f);
@JS('d6Read')
external set _read(JSFunction f);

late AppDatabase db;
final errors = <String>[];

Future<void> mount(bool arabic, bool empty) async {
  await initializeDateFormatting(arabic ? 'ar' : 'fr');
  final sqlite = await WasmSqlite3.loadFromUrl(Uri.base.resolve('sqlite3.wasm'));
  sqlite.registerVirtualFileSystem(InMemoryFileSystem(), makeDefault: true);
  db = AppDatabase.testPatientVault(
    WasmDatabase(sqlite3: sqlite, path: '/synthetic-d6.sqlite'),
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
  final now = DateTime.now().toUtc();
  if (!empty) {
    for (final row in [(1,100.0),(10,140.0),(40,180.0)]) {
      final at = now.subtract(Duration(days: row.$1));
      await db.into(db.logEntries).insert(LogEntriesCompanion.insert(
        createdAt: at, bloodSugar: row.$2,
        clientUuid: 'synthetic-d6-${row.$1}',
        loggedAt: drift.Value(at),
      ));
    }
  }
  final auth = AuthService();
  final consent = ConsentService()
    ..seedInitialProfile((await db.getProfileForLocalUserId(900001))!);
  final lock = AppLockService();
  final api = ApiClient(authService: auth,
      baseUrl: Uri.base.resolve('/forbidden-api').toString(),
      canUsePatientSyncTransport: () => false);
  final base = AminaVisualLanguage.harmonize(AminaTheme.light);
  final family = arabic ? 'NotoSansArabic' : 'Inter';
  runApp(MultiProvider(
    providers: [
      Provider<AppDatabase>.value(value: db),
      Provider<ApiClient>.value(value: api),
      ChangeNotifierProvider<AuthService>.value(value: auth),
      ChangeNotifierProvider<ConsentService>.value(value: consent),
      ChangeNotifierProvider<AppLockService>.value(value: lock),
    ],
    child: MaterialApp(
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
      home: const ReportsScreen(),
    ),
  ));
}

Map<String, Object?> inspectUi() {
  final output = <String, Object?>{'errors': List<String>.of(errors),
      'texts': <String>[], 'periods': <String,Object?>{}};
  Map<String, Object?>? rect(Element element) {
    final box = element.findRenderObject();
    if (box is! RenderBox || !box.attached || !box.hasSize) return null;
    final p = box.localToGlobal(Offset.zero);
    if (!p.dx.isFinite || !p.dy.isFinite) return null;
    return {'x':p.dx,'y':p.dy,'w':box.size.width,'h':box.size.height};
  }
  void visit(Element element) {
    final widget = element.widget;
    if (widget is ReportsScreen) output['direction'] = Directionality.of(element).name;
    if (widget is Text && widget.data != null) {
      final text = widget.data!;
      (output['texts'] as List<String>).add(text);
      if (const ['7 j','21 j','90 j'].contains(text)) {
        final bounds = rect(element);
        if (bounds != null) (output['periods'] as Map<String,Object?>)[text] = bounds;
      }
    }
    element.visitChildren(visit);
  }
  final root = WidgetsBinding.instance.rootElement;
  if (root != null) visit(root);
  return output;
}
Future<JSString> readState() async {
  final profiles = await db.select(db.patientProfiles).get();
  final rows = await db.select(db.logEntries).get();
  return jsonEncode({'profiles':profiles.map((r)=>r.toJson()).toList(),
    'logs':rows.map((r)=>r.toJson()).toList()}).toJS;
}
void main() {
  WidgetsFlutterBinding.ensureInitialized();
  FlutterError.onError = (details) {
    errors.add(details.exceptionAsString());
    FlutterError.presentError(details);
  };
  _mount = ((JSBoolean ar, JSBoolean empty) =>
    mount(ar.toDart,empty.toDart).then((_)=>true.toJS).toJS).toJS;
  _ui = (()=>jsonEncode(inspectUi()).toJS).toJS;
  _read = (()=>readState().toJS).toJS;
}
