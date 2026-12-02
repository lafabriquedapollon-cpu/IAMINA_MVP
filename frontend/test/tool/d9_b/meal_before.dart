// D9-B BEFORE: actual existing components, synthetic providers only.
import 'dart:convert';
import 'dart:js_interop';
import 'package:amina/core/data/nutrition_catalog.dart';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/features/journal/widgets/meal_capture_panel.dart';
import 'package:amina/features/journal/widgets/nutrition_portion_editor.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/meal_food_favorites_repository.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:provider/provider.dart';

@JS('d9bRead')
external set read(JSFunction callback);
SemanticsHandle? semantics;
int errors = 0;
int historyReads = 0;
int forbiddenCalls = 0;

class FixtureHistory implements AppDatabase {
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

class FixtureFavorites implements MealFoodFavoritesRepository {
  FixtureFavorites(bool seeded) : ids = seeded ? {'rice'} : {};
  Set<String> ids;
  @override
  Future<Set<String>> load() async => Set.of(ids);
  @override
  Future<void> save(Set<String> next) async {
    ids = Set.of(next);
  }
}

class Before extends StatefulWidget {
  const Before({super.key, required this.ar, required this.large,
    required this.scenario});
  final bool ar;
  final bool large;
  final String scenario;
  @override
  State<Before> createState() => _BeforeState();
}

class _BeforeState extends State<Before> {
  late List<String> selected;
  late FixtureFavorites favorites;
  final history = FixtureHistory();
  Map<String, MealPortionSelection> portions = {};
  @override
  void initState() {
    super.initState();
    selected = widget.scenario == 'selected' ? ['fries','rice'] : [];
    favorites = FixtureFavorites(widget.scenario == 'favorite');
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
                  MealCapturePanel(selectedIds: selected,
                    onChanged: (value) => setState(() => selected = value),
                    favoritesRepository: favorites,
                    canUsePhotoRecognition: false,
                    photoRecognition: () async {
                      forbiddenCalls++;
                      throw UnsupportedError('Photo forbidden');
                    }),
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
  out['texts'] = texts;
  void visit(Element e) {
    final w = e.widget;
    if (e is StatefulElement && e.state is _BeforeState) {
      final s = e.state as _BeforeState;
      out['selected'] = List<String>.of(s.selected);
      out['favorites'] = s.favorites.ids.toList()..sort();
      out['portionCount'] = s.portions.length;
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
          if (k.value == 'fixture') {
            out['direction'] = Directionality.of(e).name;
            out['scale'] = MediaQuery.textScalerOf(e).scale(16) / 16;
          }
        }
        if (w is Text && r is RenderParagraph) {
          texts.add({...rect,'exceeded':r.didExceedMaxLines});
        }
      }
    }
    e.visitChildren(visit);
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
    scenario: scenario));
}
