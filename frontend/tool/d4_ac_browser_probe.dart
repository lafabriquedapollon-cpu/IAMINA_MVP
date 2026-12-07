// D4 A+C synthetic full-page Web executable. Never included in the product entrypoint.
// No real auth, patient records, persistent storage, or API calls.
import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';

import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/features/journal/add_log_screen.dart';
import 'package:amina/features/dashboard/widgets/add_log_view.dart';
import 'package:go_router/go_router.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:drift/wasm.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/semantics.dart';
import 'package:provider/provider.dart';
import 'package:sqlite3/wasm.dart';

@JS('d4Mount')
external set _mount(JSFunction f);
@JS('d4Read')
external set _read(JSFunction f);
@JS('d4Release')
external set _release(JSFunction f);
@JS('d4Switch')
external set _switch(JSFunction f);
@JS('d4Ui')
external set _ui(JSFunction f);
@JS('d4FocusTree')
external set _focusTree(JSFunction f);

class ProbeDb extends AppDatabase {
  ProbeDb(super.e);
  final attempts = <LogEntriesCompanion>[];
  Completer<void>? hold;
  bool loseAck = false;

  @override
  Future<void> saveManualLogOnce(LogEntriesCompanion entry) async {
    attempts.add(entry);
    final pending = hold;
    if (pending != null) await pending.future;
    await super.saveManualLogOnce(entry);
    if (loseAck) {
      loseAck = false;
      throw StateError('Synthetic lost acknowledgement after commit');
    }
  }

  Future<Map<String, Object?>> inspect() async {
    final rows = await select(logEntries).get();
    return {
      'calls': attempts.length,
      'sameSnapshot': attempts.isNotEmpty &&
          attempts.every((entry) => identical(entry, attempts.first)),
      'uuids': attempts.map((entry) => entry.clientUuid.value).toList(),
      'rows': rows.map((row) => {
        'uuid': row.clientUuid,
        'value': row.bloodSugar,
      }).toList(),
    };
  }
}

late ProbeDb first;
late ProbeDb second;
late ValueNotifier<bool> switched;
final errors = <String>[];
SemanticsHandle? _probeSemantics;

Map<String, Object?> uiState() {
  final output = <String, Object?>{'errors': List<String>.of(errors)};
  final paragraphs = <Map<String, Object?>>[];
  final liveRegions = <String>[];
  output['paragraphs'] = paragraphs;
  output['liveRegions'] = liveRegions;
  final keys = {
    'glucose-input', 'save-log-button', 'save-log-notice',
    'post-save-receipt', 'post-save-add-another', 'amina-page-exit',
    'd4-dashboard', 'save-log-glass-bar',
    'glucose-half-dial-arc', 'glucose-half-dial-plus', 'glucose-half-dial-minus',
    'glucose-half-dial-edit-center', 'glucose-half-dial-low-guide',
    'glucose-half-dial-high-guide', 'glucose-half-dial-unit-toggle',
  };
  void visit(Element element) {
    final widget = element.widget;
    final key = widget.key;
    String? name;
    if (key is ValueKey<String> && keys.contains(key.value)) name = key.value;
    if (widget is AddLogGlucoseCard) output['glucoseControllerText'] = widget.controller.text;
    if (widget is AddLogScreen) {
      output['direction'] = Directionality.of(element).name;
      output['textScale'] = MediaQuery.textScalerOf(element).scale(16) / 16;
    }
    if (widget is SingleChildScrollView && !output.containsKey('scrollViewport')) {
      name = 'scrollViewport';
    }
    if (widget is Semantics && widget.properties.liveRegion == true) {
      liveRegions.add(widget.properties.label ?? '');
    }
    if (widget is EditableText) {
      var glucose = false;
      element.visitAncestorElements((parent) {
        if (parent.widget.key == const Key('glucose-input')) glucose = true;
        return !glucose;
      });
      if (glucose) {
        output['glucoseFocus'] = widget.focusNode.hasFocus;
        output['glucoseSelection'] = [widget.controller.selection.baseOffset,
          widget.controller.selection.extentOffset];
      }
    }
    if (widget is Text) {
      final paragraph = element.findRenderObject();
      if (paragraph is RenderParagraph && paragraph.attached && paragraph.hasSize) {
        final pos = paragraph.localToGlobal(Offset.zero);
        if (pos.dx.isFinite && pos.dy.isFinite) {
          paragraphs.add({'text': widget.data ?? '', 'exceeded': paragraph.didExceedMaxLines,
            'maxLines': widget.maxLines, 'x': pos.dx, 'y': pos.dy,
            'w': paragraph.size.width, 'h': paragraph.size.height});
        }
      }
    }
    if (widget is TextButton && widget.child is Text) {
      final label = (widget.child as Text).data;
      if (label == 'Continuer' || label == 'متابعة الإدخال') {
        name = 'continue-editing';
      }
    }
    if (widget is SnackBar) name = 'snackbar';
    if (widget is AlertDialog) name = 'dialog';
    if (name != null) {
      final box = element.findRenderObject();
      if (box is RenderBox && box.attached && box.hasSize) {
        final pos = box.localToGlobal(Offset.zero);
        if (pos.dx.isFinite && pos.dy.isFinite) {
          output[name] = {
            'x': pos.dx, 'y': pos.dy, 'w': box.size.width, 'h': box.size.height,
            if (widget is FilledButton) 'enabled': widget.onPressed != null,
            if (widget is IconButton) 'enabled': widget.onPressed != null,
            if (widget is TextField) 'text': widget.controller?.text,
            if (widget is Text) 'text': widget.data,
          };
        }
      }
    }
    element.visitChildren(visit);
  }
  final root = WidgetsBinding.instance.rootElement;
  if (root != null) visit(root);
  var focusInSave = false;
  FocusManager.instance.primaryFocus?.context?.visitAncestorElements((element) {
    if (element.widget.key == const Key('save-log-button')) focusInSave = true;
    return !focusInSave;
  });
  output['focusInSave'] = focusInSave;
  final focusPath = <String>[];
  final focusContext = FocusManager.instance.primaryFocus?.context;
  if (focusContext != null) {
    void capture(Widget w) { focusPath.add('${w.runtimeType}:${w.key ?? ""}'); }
    capture(focusContext.widget);
    focusContext.visitAncestorElements((e) { capture(e.widget); return focusPath.length < 40; });
  }
  output['focusPath'] = focusPath;
  return output;
}

// Read-only snapshot of real focus attachment and grouping. No focus request,
// policy invocation, sorting, listeners or changes to the application.
Map<String, Object?> focusTopology() {
  final current = FocusManager.instance.primaryFocus;
  final scope = current?.nearestScope;
  if (current == null || scope == null) return {'available': false};
  int id(FocusNode node) => identityHashCode(node);
  Map<String, Object?> describe(FocusNode node) {
    final path = <Map<String, Object?>>[];
    final ctx = node.context;
    void add(Widget w, int elementId) {
      final group = w is FocusTraversalGroup ? w : null;
      final marker = w is FocusTraversalOrder ? w.order : null;
      final policy = group?.policy;
      path.add({
        'type': w.runtimeType.toString(),
        'key': w.key?.toString(),
        'element': elementId,
        if (group != null) 'group': policy is ReadingOrderTraversalPolicy
            ? 'reading' : policy is WidgetOrderTraversalPolicy
                ? 'widget' : policy is OrderedTraversalPolicy
                    ? 'ordered' : policy.runtimeType.toString(),
        if (marker is NumericFocusOrder) 'numericOrder': marker.order,
      });
    }
    if (ctx != null) {
      add(ctx.widget, identityHashCode(ctx));
      ctx.visitAncestorElements((e) {
        add(e.widget, identityHashCode(e));
        return path.length < 90;
      });
    }
    List<double>? geometry;
    try {
      final rect = node.rect;
      final coords = [rect.left, rect.top, rect.width, rect.height];
      if (coords.every((v) => v.isFinite)) geometry = coords;
    } catch (_) {
      // A detached or non-rendering focus node has no usable rectangle.
    }
    return {
      'id': id(node), 'parent': node.parent == null ? null : id(node.parent!),
      'scope': node is FocusScopeNode,
      'skip': node.skipTraversal, 'canRequest': node.canRequestFocus,
      'descendantsFocusable': node.descendantsAreFocusable,
      'descendantsTraversable': node.descendantsAreTraversable,
      'primary': node.hasPrimaryFocus, 'rect': geometry, 'path': path,
    };
  }
  final descendants = scope.descendants.toList();
  final traversal = scope.traversalDescendants.toList();
  return {
    'available': true, 'primary': id(current), 'scope': id(scope),
    'scopeNode': describe(scope),
    'totalNodes': descendants.length, 'truncated': descendants.length > 300,
    'attachmentOrder': descendants.take(300).map(describe).toList(),
    'traversalCandidates': traversal.map(id).toList(),
  };
}

Future<void> mount(bool arabic, bool ack, bool large, bool semantics) async {
  _probeSemantics?.dispose();
  _probeSemantics = semantics ? SemanticsBinding.instance.ensureSemantics() : null;
  final sqlite = await WasmSqlite3.loadFromUrl(Uri.base.resolve('sqlite3.wasm'));
  sqlite.registerVirtualFileSystem(InMemoryFileSystem(), makeDefault: true);
  first = ProbeDb(WasmDatabase(sqlite3: sqlite, path: '/synthetic-a.sqlite'));
  second = ProbeDb(WasmDatabase(sqlite3: sqlite, path: '/synthetic-b.sqlite'));
  // Hold the first attempt until the browser observes the pending UI.
  first.hold = Completer<void>();
  first.loseAck = ack;
  switched = ValueNotifier(false);
  final base = AminaVisualLanguage.harmonize(AminaTheme.light);
  final family = arabic ? 'NotoSansArabic' : 'Inter';
  final router = GoRouter(
    initialLocation: '/add-log',
    routes: [
      GoRoute(path: '/add-log', builder: (_, _) => ValueListenableBuilder<bool>(
        valueListenable: switched,
        builder: (context, value, child) => MultiProvider(
          providers: [
            Provider<AppDatabase>.value(value: value ? second : first),
            Provider<PatientProfileData?>.value(value: null),
          ],
          child: AddLogScreen(key: const Key('d4-screen')),
        ),
      )),
      GoRoute(path: '/dashboard', builder: (_, _) => const Scaffold(
        body: Center(child: Text('Synthetic dashboard', key: Key('d4-dashboard'))),
      )),
    ],
  );
  runApp(MaterialApp.router(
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
  ));
}

Future<JSString> readDatabases() async {
  final a = await first.inspect();
  final b = await second.inspect();
  return jsonEncode({'a': a, 'b': b}).toJS;
}

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  FlutterError.onError = (details) {
    errors.add(details.exceptionAsString());
    FlutterError.presentError(details);
  };
  _mount = ((JSBoolean ar, JSBoolean ack, JSBoolean large, JSBoolean semantics) =>
      mount(ar.toDart, ack.toDart, large.toDart, semantics.toDart).then((_) => true.toJS).toJS).toJS;
  _read = (() => readDatabases().toJS).toJS;
  _release = (() {
    first.hold?.complete();
    first.hold = null;
  }).toJS;
  _switch = ((JSBoolean value) { switched.value = value.toDart; }).toJS;
  _ui = (() => jsonEncode(uiState()).toJS).toJS;
  _focusTree = (() => jsonEncode(focusTopology()).toJS).toJS;
}
