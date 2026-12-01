// D9-A isolated Web proof; not a patient route or a journal writer.
import 'dart:convert';
import 'dart:js_interop';
import 'package:amina/core/data/meal_food_catalog.dart';
import 'package:amina/core/data/nutrition_catalog.dart';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/features/journal/widgets/nutrition_portion_editor.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'portion_observation.dart';

@JS('d9aRead')
external set _read(JSFunction f);
@JS('d9aSwitch')
external set _switch(JSFunction f);
SemanticsHandle? semantics;
int errors = 0;

String decimal(int thousandths, bool ar) {
  final fraction = (thousandths % 1000).toString().padLeft(3, '0')
    .replaceFirst(RegExp(r'0+$'), '');
  return '${thousandths ~/ 1000}${fraction.isEmpty ? '' : '${ar ? '٫' : ','}$fraction'}';
}

class MeasureField extends StatefulWidget {
  const MeasureField({super.key, required this.initial, required this.label,
    required this.onChanged});
  final String initial;
  final String label;
  final ValueChanged<String> onChanged;

  @override
  State<MeasureField> createState() => _MeasureFieldState();
}

class _MeasureFieldState extends State<MeasureField> {
  late final TextEditingController controller;
  final focus = FocusNode(debugLabel: 'portion-measured');
  @override
  void initState() {
    super.initState();
    controller = TextEditingController(text: widget.initial);
  }
  @override
  void dispose() {
    focus.dispose();
    controller.dispose();
    super.dispose();
  }
  @override
  Widget build(BuildContext context) => Semantics(
    label: widget.label,
    child: TextField(
      key: const ValueKey('quantity'), controller: controller, focusNode: focus,
      keyboardType: TextInputType.text,
      autocorrect: false, enableSuggestions: false,
      enableIMEPersonalizedLearning: false,
      decoration: const InputDecoration(border: OutlineInputBorder()),
      onChanged: widget.onChanged,
    ),
  );
}

class Preview extends StatefulWidget {
  const Preview({super.key, required this.ar, required this.large,
    required this.before, required this.initialFood});
  final bool ar;
  final bool large;
  final bool before;
  final String initialFood;
  @override
  State<Preview> createState() => _PreviewState();
}

class _PreviewState extends State<Preview> {
  late PortionContext scope;
  late PortionFlow flow;
  final scroll = ScrollController();
  final firstFoodFocus = FocusNode(debugLabel: 'food-fries');
  Map<String, MealPortionSelection> beforeSelection = {};
  bool measured = false;
  bool invalid = false;
  int revision = 0;
  bool get ar => widget.ar;
  Locale get locale => Locale(ar ? 'ar' : 'fr');
  String copy(String fr, String arabic) => ar ? arabic : fr;
  String foodLabel(String id) => mealFoodById(id)!.labelFor(locale);
  ObservedUnit get unit => flow.foodId == 'mint_tea'
      ? ObservedUnit.millilitres : ObservedUnit.grams;
  String get unitLabel => unit == ObservedUnit.millilitres ? 'mL' : 'g';

  @override
  void initState() {
    super.initState();
    scope = PortionContext(FixtureOwner.a, 1);
    flow = PortionFlow(scope)..selectFood(widget.initialFood);
    _switch = (() {
      if (!mounted || widget.before) return;
      setState(() {
        scope = PortionContext(
          scope.owner == FixtureOwner.a ? FixtureOwner.b : FixtureOwner.a,
          scope.epoch + 1);
        flow.changeContext(scope);
        measured = false;
        invalid = false;
        revision++;
        top();
      });
    }).toJS;
  }
  @override
  void dispose() {
    flow.retire();
    scroll.dispose();
    firstFoodFocus.dispose();
    super.dispose();
  }
  void top() {
    FocusManager.instance.primaryFocus?.unfocus();
    if (scroll.hasClients) scroll.jumpTo(0);
  }
  void reset() {
    flow.discard();
    measured = false;
    invalid = false;
    revision++;
    top();
  }
  void chooseFood(String id) {
    flow.selectFood(id);
    measured = false;
    invalid = false;
    revision++;
  }
  void chooseMode(bool next) {
    if (next == measured) return;
    // Clear the former choice; no quantity is carried between units.
    flow.selectFood(flow.foodId!);
    measured = next;
    invalid = false;
    revision++;
  }
  static final outlined = OutlinedButton.styleFrom(
    minimumSize: const Size(48, 48), visualDensity: VisualDensity.standard,
    tapTargetSize: MaterialTapTargetSize.padded,
    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10));
  static final filled = FilledButton.styleFrom(
    minimumSize: const Size(48, 48), visualDensity: VisualDensity.standard,
    tapTargetSize: MaterialTapTargetSize.padded,
    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10));

  Widget button(String key, String label, VoidCallback? action,
      {bool primary = false, bool selected = false, FocusNode? focus}) =>
    Padding(padding: const EdgeInsets.only(bottom: 8),
      child: primary
        ? FilledButton(key: ValueKey(key), style: filled, onPressed: action,
            child: Text(label))
        : OutlinedButton(key: ValueKey(key), style: outlined, focusNode: focus,
            onPressed: action, child: Text(selected ? '✓ $label' : label)));

  Widget heading(String key, String value) => Text(value, key: ValueKey(key),
    style: Theme.of(context).textTheme.titleMedium ??
      const TextStyle(fontWeight: FontWeight.w600));

  String observedLabel(ObservedPortion p) {
    if (p.unit == ObservedUnit.natural) {
      return candidateFor(p.foodId)!.portions.firstWhere(
        (option) => option.id == p.portionId).label.forLocale(locale);
    }
    return '${decimal(p.thousandths!, ar)} ${p.unit == ObservedUnit.grams ? 'g' : 'mL'}';
  }

  List<Widget> editing() {
    final boundScope = scope;
    final boundRevision = revision;
    final food = flow.foodId;
    final value = flow.draft;
    return [
      heading('edit', copy('Quantité réellement consommée', 'الكمية التي تناولتها فعلاً')),
      const SizedBox(height: 8),
      Text(copy('Choisissez vous-même. Aucune quantité n’est recommandée.',
        'اختر بنفسك. لا نوصي بأي كمية.'), key: const ValueKey('no-recommendation')),
      const SizedBox(height: 12),
      for (final p in candidateProfiles)
        button('food-${p.foodId}', foodLabel(p.foodId),
          () => setState(() => chooseFood(p.foodId)),
          selected: food == p.foodId,
          focus: p.foodId == 'fries' ? firstFoodFocus : null),
      if (food != null) ...[
        const SizedBox(height: 8),
        heading('unit-label', copy('Comment décrire la quantité ?', 'كيف تصف الكمية؟')),
        const SizedBox(height: 8),
        button('mode-natural', copy('Unité domestique', 'وحدة منزلية'),
          () => setState(() => chooseMode(false)), selected: !measured),
        button('mode-measured', copy('Quantité mesurée ($unitLabel)', 'كمية مقاسة ($unitLabel)'),
          () => setState(() => chooseMode(true)), selected: measured),
        const SizedBox(height: 8),
        if (!measured) ...[
          heading('options', copy('Portions observées', 'الحصص المتناولة')),
          const SizedBox(height: 8),
          for (final p in candidateFor(food)!.portions)
            button('portion-${p.id}', p.label.forLocale(locale),
              () => setState(() {
                flow.selectNatural(p.id);
                invalid = false;
              }), selected: value?.portionId == p.id),
        ] else ...[
          heading('measured-label', copy('Votre mesure ($unitLabel)', 'قياسك ($unitLabel)')),
          const SizedBox(height: 8),
          MeasureField(key: ValueKey<int>(revision),
            initial: value?.thousandths == null ? '' : decimal(value!.thousandths!, ar),
            label: copy('Quantité mesurée ($unitLabel)', 'كمية مقاسة ($unitLabel)'),
            onChanged: (text) {
              if (!mounted || !identical(scope, boundScope) ||
                  revision != boundRevision || flow.stage != PortionStage.editing ||
                  !measured) {
                return;
              }
              setState(() {
                final accepted = flow.enterMeasured(text, unit);
                invalid = text.trim().isNotEmpty && !accepted;
              });
            }),
          if (invalid) Text(copy('Quantité invalide. Corrigez la saisie.',
            'كمية غير صالحة. صحح الإدخال.'), key: const ValueKey('invalid')),
        ],
      ],
      const SizedBox(height: 12),
      Text(copy('Aucune équivalence ou valeur de glucides établie pour ces options.',
        'لا توجد معادلة كمية أو قيمة كربوهيدرات مثبتة لهذه الخيارات.'),
        key: const ValueKey('uncertainty')),
      const SizedBox(height: 12),
      button('review', copy('Vérifier mon choix', 'راجع اختيارك'),
        value == null ? null : () => setState(() {
          flow.beginReview();
          revision++;
          top();
        }), primary: true),
      button('exit', copy('Abandonner le brouillon', 'التخلي عن المسودة'),
        () => setState(reset)),
    ];
  }

  List<Widget> reviewing() {
    final snapshot = flow.review!;
    return [
      heading('reviewing', copy('Vérifiez la quantité déclarée', 'تحقق من الكمية المصرح بها')),
      const SizedBox(height: 12),
      Card(child: Padding(padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(foodLabel(snapshot.foodId), key: const ValueKey('review-food')),
          const SizedBox(height: 8),
          Directionality(
            textDirection: snapshot.unit == ObservedUnit.natural && ar
              ? TextDirection.rtl : TextDirection.ltr,
            child: Text(observedLabel(snapshot), key: const ValueKey('review-value'),
              style: const TextStyle(fontWeight: FontWeight.w600))),
        ]))),
      const SizedBox(height: 12),
      Text(copy('Aucun calcul de glucides. Simulation uniquement, aucune écriture dans le journal.',
        'لا يوجد حساب للكربوهيدرات. محاكاة فقط، دون حفظ في السجل.'),
        key: const ValueKey('review-warning')),
      const SizedBox(height: 12),
      button('confirm', copy('Confirmer la simulation', 'تأكيد المحاكاة'),
        () => setState(() {
          flow.confirm(snapshot, currentContext: scope, explicitlyConfirmed: true);
          revision++;
          top();
        }), primary: true),
      button('modify', copy('Modifier', 'تعديل'),
        () => setState(() {
          flow.cancelReview();
          revision++;
          top();
        })),
      button('exit', copy('Abandonner', 'إلغاء'), () => setState(reset)),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final theme = AminaVisualLanguage.harmonize(AminaTheme.light);
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      locale: locale,
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      theme: theme.copyWith(textTheme: theme.textTheme.apply(
        fontFamily: ar ? 'NotoSansArabic' : 'Inter',
        fontFamilyFallback: kOfflineFontFallbacks)),
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(
          textScaler: TextScaler.linear(widget.large ? 2 : 1)),
        child: child!),
      home: Scaffold(
        appBar: AppBar(title: Text(copy('Journal — repas', 'السجل — وجبة'))),
        body: SafeArea(child: Align(alignment: Alignment.topCenter,
          child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 640),
            child: SingleChildScrollView(
              key: const ValueKey('scroll'), controller: scroll,
              padding: const EdgeInsets.all(20),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Text(copy('Aperçu de test — données fictives uniquement',
                  'معاينة اختبار — بيانات وهمية فقط'), key: const ValueKey('fixture')),
                const SizedBox(height: 16),
                if (widget.before) ...[
                  heading('before', copy('Portions — interface existante', 'الحصص — الواجهة الحالية')),
                  NutritionPortionEditor(
                    selectedFoodIds: [widget.initialFood], selections: beforeSelection,
                    onChanged: (value) => setState(() => beforeSelection = value)),
                ] else if (flow.stage == PortionStage.editing) ...editing()
                else if (flow.stage == PortionStage.reviewing) ...reviewing()
                else if (flow.stage == PortionStage.simulated) ...[
                  heading('done', copy('Simulation terminée — rien enregistré',
                    'اكتملت المحاكاة — لم يتم حفظ شيء')),
                  const SizedBox(height: 16),
                  button('back', copy('Recommencer', 'البدء من جديد'), () => setState(reset)),
                ] else ...[
                  heading('retired', copy('Aperçu indisponible', 'المعاينة غير متاحة')),
                ],
              ]),
            ),
          ),
        )),
      ),
    );
  }
}

// No raw input or demographic data exposed. The amount check is fixture-specific.
Map<String, Object?> inspect() {
  final out = <String, Object?>{'errors': errors};
  final texts = <Map<String, Object?>>[];
  out['texts'] = texts;
  void visit(Element e) {
    final w = e.widget;
    if (e is StatefulElement && e.state is _PreviewState) {
      final state = e.state as _PreviewState;
      final value = state.flow.draft;
      final review = state.flow.review;
      out.addAll({
        'stage': state.flow.stage.name,
        'food': state.flow.foodId,
        'unit': value?.unit.name,
        'portion': value?.portionId,
        'hasDraft': value != null,
        'hasReview': review != null,
        'reviewPortion': review?.portionId,
        'reviewUnit': review?.unit.name,
        'reviewFood': review?.foodId,
        'exact12525': value?.thousandths == 125250,
        'exact1255': value?.thousandths == 125500,
        'review12525': review?.thousandths == 125250,
        'review1255': review?.thousandths == 125500,
        'owner': state.scope.owner.name,
        'epoch': state.scope.epoch,
        'inputLength': 0,
        'inputFocused': false,
      });
    }
    final r = e.findRenderObject();
    if (r is RenderBox && r.attached && r.hasSize) {
      final p = r.localToGlobal(Offset.zero);
      if (p.dx.isFinite && p.dy.isFinite) {
        final bounds = <String, Object?>{'x': p.dx, 'y': p.dy,
          'w': r.size.width, 'h': r.size.height};
        final k = w.key;
        if (k is ValueKey<String>) {
          out[k.value] = {...bounds,
            if (w is Text && k.value == 'review-value')
              'fixtureNumber': const ['125,25 g','125,5 mL','125٫25 g','125٫5 mL'].contains(w.data) ? w.data : null,
            if (w is Text) 'direction': Directionality.of(e).name,
            if (w is OutlinedButton) 'enabled': w.onPressed != null,
            if (w is OutlinedButton) 'focused': w.focusNode?.hasFocus ?? false,
            if (w is FilledButton) 'enabled': w.onPressed != null,
          };
          if (k.value == 'fixture') {
            out['direction'] = Directionality.of(e).name;
            out['scale'] = MediaQuery.textScalerOf(e).scale(16) / 16;
          }
        }
        if (w is EditableText) {
          out['editor'] = {...bounds, 'focused': w.focusNode.hasFocus};
          out['inputLength'] = w.controller.text.runes.length;
          out['inputFocused'] = w.focusNode.hasFocus;
        }
        if (w is Text && r is RenderParagraph) {
          texts.add({...bounds, 'exceeded': r.didExceedMaxLines});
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
  final food = q['food'] ?? 'fries';
  if (candidateFor(food) == null) throw ArgumentError('unknown fixture');
  _read = (() => jsonEncode(inspect()).toJS).toJS;
  runApp(Preview(ar: q['lang'] == 'ar', large: q['large'] == '1',
    before: q['before'] == '1', initialFood: food));
}
