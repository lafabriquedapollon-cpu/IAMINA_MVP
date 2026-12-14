// D9-B BEFORE: actual existing components, synthetic providers only.
import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';
import 'package:amina/core/data/nutrition_catalog.dart';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/features/journal/widgets/meal_capture_panel.dart';
import 'package:amina/features/journal/widgets/meal_habits_card.dart';
import 'package:amina/features/journal/widgets/nutrition_portion_editor.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/services/local_meal_personalization_store.dart';
import 'package:amina/services/patient_meal_session.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:provider/provider.dart';

@JS('d9bRead')
external set read(JSFunction callback);
@JS('d9bAdmission')
external set admission(JSFunction callback);
@JS('d9bReleasePreparation')
external set releasePreparation(JSFunction callback);
SemanticsHandle? semantics;
int errors = 0;
int historyReads = 0;
int forbiddenCalls = 0;

class FixtureHistory implements AppDatabase {
  @override
  PatientVaultScope get patientVaultScope => PatientVaultScope.nativeDjango(734);
  @override
  Future<List<LogEntryData>> getRecentLogs({int limit = 100}) async {
    historyReads++;
    return const [];
  }

  @override
  dynamic noSuchMethod(Invocation invocation) {
    forbiddenCalls++;
    throw UnsupportedError('Only fixture history is available');
  }
}

// Memory-only fixture using the current scoped admission contract.
class FixtureFavorites implements LocalMealPreferenceStorage {
  FixtureFavorites(bool seeded, {bool holdPreparation = false})
      : preparation = holdPreparation ? Completer<void>() : null {
    values[favoritesKey] = jsonEncode(seeded ? ['rice'] : <String>[]);
  }
  static const favoritesKey =
      'iamina.meal_food_favorites.v2.amina_vault_v1_native_734';
  final values = <String, String>{};
  final Completer<void>? preparation;
  bool generationReadHeld = false;
  int writes = 0;
  bool get holdingPreparation =>
      generationReadHeld && !(preparation?.isCompleted ?? true);
  bool release() {
    if (!holdingPreparation) return false;
    preparation!.complete();
    return true;
  }
  Set<String> get ids =>
      (jsonDecode(values[favoritesKey] ?? '[]') as List).cast<String>().toSet();

  @override
  Future<String?> read(String key) async {
    final gate = preparation;
    final generationKey = 'iamina.local_meal_habits.revocation.v1.'
        '${PatientVaultScope.nativeDjango(734).databaseName}';
    if (key == generationKey && gate != null && !gate.isCompleted) {
      generationReadHeld = true;
      await gate.future;
    }
    return values[key];
  }

  @override
  Future<void> write(String key, String value) async {
    writes++;
    values[key] = value;
  }
}

class Before extends StatefulWidget {
  const Before({super.key, required this.ar, required this.large,
    required this.scenario, this.holdPreparation = false});
  final bool ar;
  final bool large;
  final String scenario;
  final bool holdPreparation;
  @override
  State<Before> createState() => _BeforeState();
}

class _BeforeState extends State<Before> {
  late List<String> selected;
  late FixtureFavorites favorites;
  final allowed = ValueNotifier<bool>(true);
  late final PatientMealSession meals;
  final history = FixtureHistory();
  Map<String, MealPortionSelection> portions = {};
  @override
  void initState() {
    super.initState();
    admission = ((JSBoolean value) { allowed.value = value.toDart; return true.toJS; }).toJS;
    selected = widget.scenario == 'selected' ? ['fries','rice'] : [];
    favorites = FixtureFavorites(widget.scenario == 'favorite',
      holdPreparation: widget.holdPreparation);
    releasePreparation = (() => favorites.release().toJS).toJS;
    meals = PatientMealSession(
      scope: PatientVaultScope.nativeDjango(734),
      admissionChanges: allowed,
      canUseVault: () => allowed.value,
      storage: favorites,
    );
  }

  @override
  void dispose() {
    allowed.value = false;
    meals.dispose();
    allowed.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = AminaVisualLanguage.harmonize(AminaTheme.light);
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      locale: Locale(widget.ar ? 'ar' : 'fr'),
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      theme: theme.copyWith(textTheme: theme.textTheme.apply(
        fontFamily: widget.ar ? 'NotoSansArabic' : 'Inter',
        fontFamilyFallback: kOfflineFontFallbacks)),
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(
          textScaler: TextScaler.linear(widget.large ? 2 : 1)),
        child: child!),
      home: Scaffold(
        appBar: AppBar(title: Text(widget.ar ? 'السجل — وجبة' : 'Journal — repas')),
        body: SafeArea(child: Align(alignment: Alignment.topCenter,
          child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 640),
            child: Provider<AppDatabase>.value(value: history,
              child: SingleChildScrollView(
                key: const ValueKey('scroll'),
                padding: const EdgeInsets.all(20),
                child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                  Text(widget.ar ? 'معاينة اختبار — بيانات وهمية فقط' :
                    'Aperçu de test — données fictives uniquement',
                    key: const ValueKey('fixture')),
                  const SizedBox(height: 16),
                  ChangeNotifierProvider<PatientMealSession>.value(
                    value: meals,
                    child: MealCapturePanel(selectedIds: selected,
                      onChanged: (value) => setState(() => selected = value),
                      canUsePhotoRecognition: false,
                      photoRecognition: () async {
                        forbiddenCalls++;
                        throw UnsupportedError('Photo forbidden');
                      }),
                  ),
                  if (selected.isNotEmpty) ...[
                    const SizedBox(height: 16),
                    NutritionPortionEditor(selectedFoodIds: selected,
                      selections: portions,
                      onChanged: (value) => setState(() => portions = value)),
                  ],
                ]),
              ),
            ),
          ),
        )),
      ),
    );
  }
}

Map<String, Object?> inspect() {
  final out = <String, Object?>{
    'errors': errors, 'historyReads': historyReads, 'forbiddenCalls': forbiddenCalls,
  };
  final texts = <Map<String, Object?>>[];
  final habitsTexts = <Map<String, Object?>>[];
  out['texts'] = texts;
  out['habitsTexts'] = habitsTexts;
  void visit(Element e, [bool inHabits = false]) {
    final w = e.widget;
    if (w is MealHabitsCard) out['habitsPhase'] = w.controller.phase.name;
    if (w is SnackBar) out['snackbar'] = true;
    if (e is StatefulElement && e.state is _BeforeState) {
      final s = e.state as _BeforeState;
      out['selected'] = List<String>.of(s.selected);
      out['favorites'] = s.favorites.ids.toList()..sort();
      out['portionCount'] = s.portions.length;
      out['admitted'] = s.allowed.value;
      out['habitsOptIn'] = s.meals.current?.hasLocalOptIn ?? false;
      out['generationHeld'] = s.favorites.holdingPreparation;
      out['preferenceWrites'] = s.favorites.writes;
    }
    final r = e.findRenderObject();
    if (r is RenderBox && r.attached && r.hasSize) {
      final p = r.localToGlobal(Offset.zero);
      if (p.dx.isFinite && p.dy.isFinite) {
        final rect = <String, Object?>{'x':p.dx,'y':p.dy,
          'w':r.size.width,'h':r.size.height};
        final k = w.key;
        if (k is ValueKey<String>) {
          out[k.value] = rect;
          if (w is OutlinedButton) rect['enabled'] = w.onPressed != null;
          if (k.value == 'fixture') {
            out['direction'] = Directionality.of(e).name;
            out['scale'] = MediaQuery.textScalerOf(e).scale(16) / 16;
          }
        }
        if (w is Text && r is RenderParagraph) {
          texts.add({...rect,'exceeded':r.didExceedMaxLines});
          if (inHabits && w.data != null) {
            habitsTexts.add({...rect, 'text': w.data});
          }
        }
      }
    }
    e.visitChildren((child) => visit(child, inHabits || w is MealHabitsCard));
  }
  final root = WidgetsBinding.instance.rootElement;
  if (root != null) visit(root);
  return out;
}

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  semantics = SemanticsBinding.instance.ensureSemantics();
  FlutterError.onError = (_) { errors++; };
  final q = Uri.base.queryParameters;
  final scenario = q['scenario'] ?? 'empty';
  if (!const ['empty','selected','favorite'].contains(scenario)) {
    throw ArgumentError('Unknown fixture');
  }
  read = (() => jsonEncode(inspect()).toJS).toJS;
  runApp(Before(ar: q['lang'] == 'ar', large: q['large'] == '1',
    scenario: scenario, holdPreparation: q['holdPreparation'] == '1'));
}
