// Loopback-only diagnostic entrypoint. Run the unmodified actual app boot.
// Read-only observation; no route, admission, store or data mutation.
import 'dart:convert';
import 'dart:js_interop';
import 'dart:ui' show PlatformDispatcher;

import 'package:amina/main.dart' as app;
import 'package:amina/core/data/meal_food_catalog.dart';
import 'package:amina/core/widgets/first_use_panel.dart';
import 'package:amina/features/journal/widgets/meal_capture_panel.dart';
import 'package:amina/features/journal/widgets/meal_habits_card.dart';
import 'package:amina/services/patient_meal_session.dart';
import 'package:amina/services/patient_vault_app_host.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

@JS('d10ActualRead')
external set read(JSFunction value);
@JS('d10ActualRecords')
external set records(JSFunction value);
@JS('d10ActualLifecycle')
external set lifecycle(JSFunction value);

int errors = 0;

Element? hostElement() {
  Element? result;
  void walk(Element e) {
    if (e.widget is PatientVaultAppHost) result = e;
    if (result == null) e.visitChildren(walk);
  }
  final root = WidgetsBinding.instance.rootElement;
  if (root != null) walk(root);
  return result;
}

bool localAdmitted(PatientVaultAppHost host) =>
    !host.auditAllowed && host.auth.isInitialized &&
    host.auth.isAuthenticated && !host.auth.isAnonymous &&
    !host.auth.isAuditSession && !host.auth.hasRemoteApiCredential &&
    host.appLock.isInitialized && host.appLock.isConfigured &&
    host.appLock.isUnlocked && !host.appLock.isExplicitlySkipped &&
    host.controller.activeScope != null &&
    host.controller.activeScope!.nativeDjangoUserId == null &&
    host.controller.activeDatabase != null;

Map<String, Object?> observe() {
  final element = hostElement();
  if (element == null) return {'ready': false, 'errors': errors};
  final host = element.widget as PatientVaultAppHost;
  final keys = <String, List<Map<String, Object?>>>{};
  // Observe the ancestry of actual Flutter focus; never request focus.
  final focusAncestors = <Element>{};
  final focusContext = FocusManager.instance.primaryFocus?.context;
  if (focusContext is Element) {
    focusAncestors.add(focusContext);
    focusContext.visitAncestorElements((ancestor) {
      focusAncestors.add(ancestor);
      return true;
    });
  }
  bool panelAdmitted = false;
  bool scopeMatches = false;
  bool? photoAllowed;
  String? phase;
  List<String> selected = [];
  String? locale;
  String? direction;
  final journalEmptyPanels = <Map<String, Object?>>[];
  bool countryFocused = false;
  bool countryQueryMatches = false;
  void visit(Element e) {
    final w = e.widget;
    if (w is Offstage && w.offstage) return;
    if (w is AminaFirstUsePanel && w.title == 'Votre journal est vide' &&
        localAdmitted(host)) {
      final r = e.findRenderObject();
      if (r is RenderBox && r.hasSize && r.attached) {
        final p = r.localToGlobal(Offset.zero);
        if (p.dx.isFinite && p.dy.isFinite &&
            r.size.width.isFinite && r.size.height.isFinite) {
          journalEmptyPanels.add({
            'x': p.dx, 'y': p.dy, 'w': r.size.width, 'h': r.size.height,
          });
        }
      }
    }
    if (w is MealCapturePanel) {
      final session = e.read<PatientMealSession?>();
      panelAdmitted = session?.current != null;
      scopeMatches = session?.ownsScope(host.controller.activeDatabase?.patientVaultScope) ?? false;
      selected = List.of(w.selectedIds);
      photoAllowed = w.canUsePhotoRecognition;
      locale = Localizations.localeOf(e).languageCode;
      direction = Directionality.of(e).name;
    }
    if (w is MealHabitsCard) phase = w.controller.phase.name;
    // Observe the real EditableText inside the keyed country dropdown.
    // Do not export arbitrary field text or mutate the focus/controller.
    if (w is DropdownMenu && w.key == const Key('onboarding-country-search')) {
      void inspectCountry(Element child) {
        final field = child.widget;
        if (field is EditableText) {
          countryFocused = countryFocused || field.focusNode.hasFocus;
          // Match the exact synthetic query in the field's actual locale.
          // The English and Arabic probes must never be judged against French.
          final expected = const <String, String>{
            'fr': 'Maroc', 'en': 'Morocco', 'ar': 'المغرب',
          }[Localizations.localeOf(e).languageCode];
          countryQueryMatches = countryQueryMatches ||
              (expected != null && field.controller.text == expected);
        }
        child.visitChildren(inspectCountry);
      }
      e.visitChildren(inspectCountry);
    }
    bool editFocused = false;
    if (w is TextField && w.key == const Key('edit-glucose-input')) {
      // Observe actual Flutter focus, never request focus or mutate text.
      void inspectEdit(Element child) {
        final field = child.widget;
        if (field is EditableText) {
          editFocused = editFocused || field.focusNode.hasFocus;
        }
        child.visitChildren(inspectEdit);
      }
      e.visitChildren(inspectEdit);
    }
    final k = w.key;
    if (k is ValueKey<String> && (k.value.startsWith('edit-') ||
        k.value.startsWith('journal-') || k.value == 'save-edit-log-button' ||
        k.value == 'delete-edit-log-button' || k.value.startsWith('meal-') ||
        k.value.startsWith('app-lock-') || k.value.startsWith('onboarding-') ||
        k.value.startsWith('post-save-') || k.value.startsWith('d30-') ||
        const {'glucose-input','add-meal-button','save-log-button',
          'add-log-responsive-column','remove-meal-button'}.contains(k.value))) {
      final r = e.findRenderObject();
      if (r is RenderBox && r.hasSize && r.attached) {
        final p = r.localToGlobal(Offset.zero);
        if (p.dx.isFinite && p.dy.isFinite && r.size.width.isFinite && r.size.height.isFinite) {
          keys.putIfAbsent(k.value, () => []).add({
            'x': p.dx, 'y': p.dy, 'w': r.size.width, 'h': r.size.height,
            'keyboardFocused': focusAncestors.contains(e),
            if (w is ButtonStyleButton) 'enabled': w.onPressed != null,
            if (w is IconButton) 'enabled': w.onPressed != null,
            if (w is TextField && k.value == 'glucose-input') 'text': w.controller?.text,
            if (w is TextField && k.value == 'edit-glucose-input')
              'focused': editFocused,
            if (w is TextField && k.value == 'edit-glucose-input')
              'synthetic112': w.controller?.text == '112',
            if (w is TextField && k.value == 'edit-glucose-input')
              'synthetic118': w.controller?.text == '118',
          });
        }
      }
    }
    e.visitChildren(visit);
  }
  visit(element);
  // Find only the explicit destructive action in the real modal, never
  // the identically labelled button under the modal. Geometry only.
  final deleteActions = <Map<String, Object?>>[];
  void visitDialogs(Element e) {
    final w = e.widget;
    if (w is Offstage && w.offstage) return;
    if (w is AlertDialog && w.title is Text &&
        (w.title as Text).data == 'Supprimer cette mesure ?') {
      void visitActions(Element child) {
        final action = child.widget;
        if (action is TextButton && action.child is Text &&
            (action.child as Text).data == 'Supprimer' &&
            action.onPressed != null) {
          final r = child.findRenderObject();
          if (r is RenderBox && r.hasSize && r.attached) {
            final p = r.localToGlobal(Offset.zero);
            if (p.dx.isFinite && p.dy.isFinite &&
                r.size.width.isFinite && r.size.height.isFinite) {
              deleteActions.add({
                'x': p.dx, 'y': p.dy, 'w': r.size.width, 'h': r.size.height,
              });
            }
          }
        }
        child.visitChildren(visitActions);
      }
      e.visitChildren(visitActions);
      return;
    }
    e.visitChildren(visitDialogs);
  }
  final root = WidgetsBinding.instance.rootElement;
  bool updatedFeedback = false;
  bool deletedFeedback = false;
  void visitFeedback(Element e) {
    final w = e.widget;
    if (w is Offstage && w.offstage) return;
    if (w is SnackBar && w.content is Text) {
      final text = (w.content as Text).data;
      final r = e.findRenderObject();
      if (r is RenderBox && r.hasSize && r.attached) {
        final p = r.localToGlobal(Offset.zero);
        final viewport = MediaQuery.sizeOf(e);
        final visible = p.dx.isFinite && p.dy.isFinite &&
            r.size.width > 0 && r.size.height > 0 &&
            p.dx < viewport.width && p.dy < viewport.height &&
            p.dx + r.size.width > 0 && p.dy + r.size.height > 0;
        if (visible) {
          updatedFeedback = updatedFeedback || text == 'Mesure mise à jour.';
          deletedFeedback = deletedFeedback || text == 'Mesure supprimée';
        }
      }
    }
    e.visitChildren(visitFeedback);
  }
  if (root != null && localAdmitted(host)) {
    visitDialogs(root);
    visitFeedback(root);
  }
  return {
    'ready': true, 'errors': errors,
    'authenticated': host.auth.isAuthenticated,
    'remote': host.auth.hasRemoteApiCredential,
    'audit': host.auditAllowed || host.auth.isAuditSession,
    'configured': host.appLock.isConfigured,
    'unlocked': host.appLock.isUnlocked,
    'localAdmitted': localAdmitted(host),
    'panelAdmitted': panelAdmitted, 'scopeMatches': scopeMatches,
    'photoAllowed': photoAllowed, 'phase': phase,
    'selected': selected, 'locale': locale, 'direction': direction, 'keys': keys,
    'countryFocused': countryFocused, 'countryQueryMatches': countryQueryMatches,
    'deleteDialogActions': deleteActions,
    'journalEmptyPanels': journalEmptyPanels,
    'journalFeedback': {'updated': updatedFeedback, 'deleted': deletedFeedback},
  };
}

Future<JSString> readRecords() async {
  final element = hostElement();
  if (element == null) return jsonEncode({'denied': true}).toJS;
  final host = element.widget as PatientVaultAppHost;
  if (!localAdmitted(host)) return jsonEncode({'denied': true}).toJS;
  final db = host.controller.activeDatabase!;
  final logs = await db.getRecentLogs(limit: 100);
  if (!localAdmitted(host) || !identical(db, host.controller.activeDatabase)) {
    return jsonEncode({'denied': true}).toJS;
  }
  // This lab starts from an empty disposable browser profile. Never return
  // arbitrary record text, credentials, IDs, notes or non-synthetic data.
  return jsonEncode({
    'denied': false,
    'count': logs.length,
    'allSynthetic112': logs.every((r) => r.bloodSugar == 112),
    'foods': logs.map((r) => decodeMealItemIds(r.mealItemsJson)).toList(),
  }).toJS;
}

Future<JSString> readLifecycle() async {
  final element = hostElement();
  if (element == null) return jsonEncode({'denied': true}).toJS;
  final host = element.widget as PatientVaultAppHost;
  if (!localAdmitted(host)) return jsonEncode({'denied': true}).toJS;
  final db = host.controller.activeDatabase!;
  final logs = await db.getRecentLogs(limit: 100);
  if (!localAdmitted(host) || !identical(db, host.controller.activeDatabase)) {
    return jsonEncode({'denied': true}).toJS;
  }
  return jsonEncode({
    'denied': false,
    'count': logs.length,
    'synthetic118': logs.length == 1 && logs.single.bloodSugar == 118,
    'eggPreserved': logs.length == 1 &&
        decodeMealItemIds(logs.single.mealItemsJson).length == 1 &&
        decodeMealItemIds(logs.single.mealItemsJson).contains('egg'),
  }).toJS;
}

Future<void> main() async {
  if (!const {'localhost','127.0.0.1','::1'}.contains(Uri.base.host)) {
    throw StateError('Local laboratory only');
  }
  WidgetsFlutterBinding.ensureInitialized();
  FlutterError.onError = (details) {
    errors++;
    FlutterError.presentError(details);
  };
  PlatformDispatcher.instance.onError = (error, stack) {
    errors++;
    return false;
  };
  read = (() => jsonEncode(observe()).toJS).toJS;
  records = (() => readRecords().toJS).toJS;
  lifecycle = (() => readLifecycle().toJS).toJS;
  await app.main();
}
