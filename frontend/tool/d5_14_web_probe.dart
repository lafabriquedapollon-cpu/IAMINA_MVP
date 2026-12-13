// D5-14 isolated browser fixture, never a product entrypoint.
// Only in-memory synthetic debug vault; no auth, API, sync or deployment.
import 'dart:convert';
import 'dart:js_interop';

import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/d5_dev_capture.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/features/dashboard/widgets/dashboard_trend_section.dart';
import 'package:amina/features/dashboard/widgets/dashboard_trend_view.dart';
import 'package:amina/features/dashboard/widgets/dashboard_adaptive_kpi_section.dart';
import 'package:amina/features/journal/add_log_screen.dart';
import 'package:amina/features/journal/edit_log_screen.dart';
import 'package:amina/features/journal/journal_screen.dart';
import 'package:amina/features/journal/reports_screen.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:drift/wasm.dart';
import 'package:drift/drift.dart' show Value;
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/semantics.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';
import 'package:sqlite3/wasm.dart';

@JS('d5Mount')
external set _mount(JSFunction f);
@JS('d5Ui')
external set _ui(JSFunction f);
@JS('d5Read')
external set _read(JSFunction f);

late AppDatabase db;
late D5DevCapture port;
final errors = <String>[];
SemanticsHandle? semanticsHandle;
const watched = {
  'glucose-input', 'glucose-half-dial-unit-toggle', 'save-log-button',
  'post-save-receipt','post-save-view-journal','post-save-add-another',
  'post-save-done','d5-correction-input','d5-correction-save',
  'd5-correction-delete','d5-trend-exact-average','fixture-add',
  'fixture-journal','fixture-reports','fixture-unit',
  'journal-range-7','journal-range-30','journal-range-0',
  'level1-low-dialog','level2-low-dialog',
};

Map<String,Object?> uiState() {
  final result = <String,Object?>{'errors': List<String>.of(errors)};
  final focus = FocusManager.instance.primaryFocus?.context;
  if (focus != null && focus.mounted) {
    final keys = <String>[];
    void addKey(Widget w) {
      final k = w.key;
      if (k is ValueKey<String>) keys.add(k.value);
    }
    addKey(focus.widget);
    focus.visitAncestorElements((ancestor) {
      addKey(ancestor.widget);
      return true;
    });
    result['focusedKeys'] = keys;
  }
  final texts = <String>[];
  result['texts'] = texts;
  final kpiTexts = <String>[];
  final selectionTexts = <String>[];
  final reportTexts = <String>[];
  result['kpiTexts'] = kpiTexts;
  result['selectionTexts'] = selectionTexts;
  result['reportTexts'] = reportTexts;
  void visit(Element element) {
    final widget = element.widget;
    final key = widget.key;
    String? name;
    if (key is ValueKey<String> && watched.contains(key.value)) name = key.value;
    if (widget is DashboardTrendPlot) {
      name = 'trend-plot';
      final exact = widget.exact;
      result['plotData'] = {
        'ids':widget.logs.map((r)=>r.id).toList(),
        'unit':widget.unit,'daily':widget.dailySummary,
        'low':widget.low,'high':widget.high,
        'exact':exact != null,
        if (exact != null)
          'canonical':exact.canonicalPlotValues().values.toList(),
      };
    }
    if (widget is DashboardTrendRangeSelector) {
      result['rangeIndex'] = widget.selectedIndex;
    }
    if (widget is DashboardTrendSelectionCard) {
      name = 'trend-selection';
      result['selectedId'] = widget.log.id;
      result['selectedUnit'] = widget.unit;
    }
    // Observe only; the browser must wait for the intended current route.
    if (widget is JournalScreen || widget is EditLogScreen || widget is AlertDialog ||
        widget is AddLogScreen || widget is ReportsScreen ||
        widget is DashboardAdaptiveKpiSection) {
      final route = ModalRoute.of(element);
      final routeKey = widget is JournalScreen ? 'journalRoute' :
        widget is EditLogScreen ? 'editRoute' :
        widget is AddLogScreen ? 'addRoute' :
        widget is ReportsScreen ? 'reportRoute' :
        widget is DashboardAdaptiveKpiSection ? 'dashboardRoute' : 'dialogRoute';
      result[routeKey] = {
        'current':route?.isCurrent ?? false,
        'settled':route?.animation?.status == AnimationStatus.completed &&
          (route?.secondaryAnimation?.status ?? AnimationStatus.dismissed) == AnimationStatus.dismissed,
        if (widget is EditLogScreen) 'id':widget.logId,
      };
    }
    if (widget is AlertDialog && name == null) name = 'dialog';
    if (widget is FilledButton && element.findAncestorWidgetOfExactType<AlertDialog>() != null) {
      name = 'dialog-confirm';
    }
    if (widget is TextButton && element.findAncestorWidgetOfExactType<AlertDialog>() != null) {
      name = 'dialog-cancel';
    }
    if (widget is Dismissible && key is ValueKey<int>) name = 'journal-row-${key.value}';
    if (widget is EditableText) {
      String? field;
      element.visitAncestorElements((ancestor) {
        final k = ancestor.widget.key;
        if (k == const Key('d5-correction-input')) field = 'correction-editable';
        if (k == const Key('glucose-input')) field = 'capture-editable';
        return field == null;
      });
      if (field != null) {
        result[field!] = {
          'focused':widget.focusNode.hasFocus,
          'text':widget.controller.text,
          'selection':[widget.controller.selection.baseOffset,
            widget.controller.selection.extentOffset],
        };
      }
    }
    if (widget is Text && widget.data != null) {
      final value = widget.data!;
      texts.add(value);
      if (element.findAncestorWidgetOfExactType<DashboardAdaptiveKpiSection>() != null) {
        kpiTexts.add(value);
      }
      if (element.findAncestorWidgetOfExactType<DashboardTrendSelectionCard>() != null) {
        selectionTexts.add(value);
      }
      if (element.findAncestorWidgetOfExactType<ReportsScreen>() != null) {
        reportTexts.add(value);
        if (value == '100' || value == '5.6' || value == '141') {
          name = 'report-latest';
        }
        if (const ['7 j','21 j','90 j'].contains(value)) {
          name = 'report-period-${value.split(' ').first}';
          if (widget.style?.color == Colors.white) {
            result['reportPeriod'] = int.parse(value.split(' ').first);
          }
        }
      }
      final selector = element.findAncestorWidgetOfExactType<DashboardTrendRangeSelector>();
      if (selector != null) {
        final index = selector.labels.indexOf(value);
        if (index >= 0) name = 'trend-range-$index';
      }
    }
    if (widget is AddLogScreen || widget is JournalScreen || widget is ReportsScreen) {
      result['direction'] = Directionality.of(element).name;
    }
    if (name != null) {
      final box = element.findRenderObject();
      if (box is RenderBox && box.attached && box.hasSize) {
        final p = box.localToGlobal(Offset.zero);
        if (p.dx.isFinite && p.dy.isFinite) {
          result[name] = {
            'x':p.dx,'y':p.dy,'w':box.size.width,'h':box.size.height,
            if(widget is FilledButton) 'enabled':widget.onPressed != null,
            if(widget is ChoiceChip) 'selected':widget.selected,
            if(widget is TextField) 'text':widget.controller?.text,
            if(widget is TextField) 'label':widget.decoration?.labelText,
            if(widget is FilledButton && widget.child is Text)
              'label':(widget.child as Text).data,
            if(widget is TextButton && widget.child is Text)
              'label':(widget.child as Text).data,
            if(widget is Text) 'text':widget.data,
          };
        }
      }
    }
    element.visitChildren(visit);
  }
  final root = WidgetsBinding.instance.rootElement;
  if (root != null) visit(root);
  return result;
}

Future<JSString> readState() => db.transaction(() async {
  final rows = await db.select(db.logEntries).get();
  final observed = <Map<String,Object?>>[];
  for (final row in rows) {
    observed.add({
      'id':row.id,'uuid':row.clientUuid,'status':row.syncStatus,
      if (row.syncStatus == 'd5_candidate_local')
        'envelope':(await port.payload(db,row.clientUuid))['envelope'],
    });
  }
  return jsonEncode({'rows':observed,'pending':(await db.getPendingLogs()).length}).toJS;
});

Future<void> mount(bool arabic, bool legacy, bool mmolReport, bool gaps) async {
  if (!kDebugMode) throw StateError('D5 synthetic debug fixture only');
  semanticsHandle ??= SemanticsBinding.instance.ensureSemantics();
  final sqlite = await WasmSqlite3.loadFromUrl(Uri.base.resolve('sqlite3.wasm'));
  sqlite.registerVirtualFileSystem(InMemoryFileSystem(), makeDefault:true);
  db = AppDatabase.testPatientVault(
    WasmDatabase(sqlite3:sqlite,path:'/d5-14-synthetic.sqlite'),
    PatientVaultScope.nativeDjango(900001));
  port = await D5DevCapture.open(db,initialize:true);
  // Fixed synthetic setup only; no mutation API is exposed to the runner.
  if (gaps) {
    for (final days in [12,40]) {
      final at = DateTime.now().subtract(Duration(days:days));
      final evidence = D5DevCapture.capture(days == 12 ? '110' : '120','mg/dL')!;
      await port.save(db,LogEntriesCompanion.insert(
        clientUuid:days == 12 ? '12345678-1234-4234-9234-123456789abc' :
          '12345678-1234-4234-9234-123456789abd',
        createdAt:at,loggedAt:Value(at),bloodSugar:evidence.canonicalMgDl!),evidence);
    }
  }
  if (legacy) {
    final at = DateTime.now().subtract(const Duration(minutes: 2));
    await db.into(db.logEntries).insert(LogEntriesCompanion.insert(
      clientUuid:'12345678-1234-4234-9234-123456789abe',createdAt:at,
      loggedAt:Value(at),bloodSugar:103.25,syncStatus:const Value('synced')));
  }
  if (mmolReport) {
    await db.into(db.patientProfiles).insert(PatientProfilesCompanion.insert(
      userId:const Value(900001),updatedAt:DateTime.now(),
      unitPreference:const Value('mmol/L')));
  }
  final unit = ValueNotifier('mg/dL');
  final router = GoRouter(initialLocation:legacy?'/dashboard':'/ajouter',routes:[
    GoRoute(path:'/ajouter',builder:(_,_)=>AddLogScreen(devCapture:port)),
    GoRoute(path:'/journal',builder:(_,_)=>const JournalScreen()),
    GoRoute(path:'/journal/:id/edit',builder:(_,state)=>EditLogScreen(
      logId:int.parse(state.pathParameters['id']!))),
    GoRoute(path:'/reports',builder:(_,_)=>const ReportsScreen()),
    GoRoute(path:'/dashboard',builder:(context,_)=>Scaffold(body:SafeArea(
      child:ValueListenableBuilder<String>(valueListenable:unit,builder:(context,value,_)=>SingleChildScrollView(
        padding:const EdgeInsets.all(12),child:Column(children:[
          Wrap(children:[
            TextButton(key:const Key('fixture-add'),onPressed:()=>context.go('/ajouter'),child:const Text('DEV Add')),
            TextButton(key:const Key('fixture-journal'),onPressed:()=>context.go('/journal'),child:const Text('DEV Journal')),
            TextButton(key:const Key('fixture-reports'),onPressed:()=>context.go('/reports'),child:const Text('DEV Reports')),
            TextButton(key:const Key('fixture-unit'),onPressed:()=>unit.value=value=='mg/dL'?'mmol/L':'mg/dL',child:Text(value)),
          ]),
          DashboardAdaptiveKpiSection(unit:value,low:70,high:180),
          DashboardTrendSection(unit:value,low:70,high:180),
        ]),
      )),
    ))),
  ]);
  final base = AminaVisualLanguage.harmonize(AminaTheme.light);
  final family = arabic ? 'NotoSansArabic' : 'Inter';
  runApp(MultiProvider(providers:[
    Provider<AppDatabase>.value(value:db),
    Provider<PatientProfileData?>.value(value:null),
  ],child:MaterialApp.router(routerConfig:router,debugShowCheckedModeBanner:false,
    theme:base.copyWith(textTheme:base.textTheme.apply(fontFamily:family,
      fontFamilyFallback:kOfflineFontFallbacks)),
    locale:Locale(arabic?'ar':'fr'),
    localizationsDelegates:AppLocalizations.localizationsDelegates,
    supportedLocales:AppLocalizations.supportedLocales)));
}

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  FlutterError.onError = (details) {
    errors.add(details.exceptionAsString());
    FlutterError.presentError(details);
  };
  _mount = ((JSBoolean ar, JSBoolean legacy, JSBoolean mmolReport, JSBoolean gaps)=>
    mount(ar.toDart,legacy.toDart,mmolReport.toDart,gaps.toDart).then((_)=>true.toJS).toJS).toJS;
  _read = (()=>readState().toJS).toJS;
  _ui = (()=>jsonEncode(uiState()).toJS).toJS;
}
