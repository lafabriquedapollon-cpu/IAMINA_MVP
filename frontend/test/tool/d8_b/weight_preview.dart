// Isolated synthetic UI harness only. Not a product route or patient feature.
import 'dart:convert';
import 'dart:js_interop';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'weight_change.dart';

@JS('d8bRead')
external set _read(JSFunction f);
SemanticsHandle? semantics;
final errors = <String>[];

WeightObservation sample(String id, String date, int grams,
        {String owner = 'fixture-a'}) =>
    WeightObservation(owner: owner, id: id, date: date, grams: grams,
        source: WeightSource.syntheticFixture);

List<WeightObservation> fixture(String scenario) {
  final a = sample('a', '2026-11-01', 80500);
  final b = sample('b', '2026-12-01', 79125);
  return switch (scenario) {
    'down' => [b, a, a],
    'up' => [a, sample('b', '2026-12-01', 81375)],
    'equal' => [a, sample('b', '2026-12-01', 80500)],
    'empty' => [],
    'single' => [a, a],
    'conflict' => [a, b, sample('a', '2026-11-01', 80000)],
    'invalid' => [a, b, sample('c', '2026-02-30', 79000)],
    'scope' => [a, b, sample('c', '2026-11-15', 79000, owner: 'fixture-b')],
    _ => throw ArgumentError('unknown synthetic fixture'),
  };
}

// Integer formatting, no rounding and no locale-dependent numeric direction.
String kg(int grams) {
  final magnitude = grams.abs();
  final whole = magnitude ~/ 1000;
  final fraction = (magnitude % 1000).toString().padLeft(3, '0');
  return '${grams < 0 ? '−' : ''}$whole.$fraction kg';
}

class Preview extends StatefulWidget {
  const Preview({super.key, required this.ar, required this.before,
    required this.result});
  final bool ar;
  final bool before;
  final WeightChange result;
  @override
  State<Preview> createState() => _PreviewState();
}

class _PreviewState extends State<Preview> {
  bool detail = false;
  final openFocus = FocusNode(debugLabel: 'weight-open');
  final backFocus = FocusNode(debugLabel: 'weight-back');
  String copy(String fr, String ar) => widget.ar ? ar : fr;

  @override
  void dispose() {
    openFocus.dispose();
    backFocus.dispose();
    super.dispose();
  }

  Widget number(String key, String value) => Directionality(
    textDirection: TextDirection.ltr,
    child: Text(value, key: ValueKey(key),
      style: Theme.of(context).textTheme.titleLarge),
  );

  Widget resultCard() {
    final r = widget.result;
    final text = switch (r.status) {
      WeightChangeStatus.available => copy(
        'Écart entre la première et la dernière mesure enregistrées.',
        'الفرق بين أول وآخر قياس مسجل.'),
      WeightChangeStatus.insufficient => copy(
        'Pas assez de mesures datées pour afficher un écart.',
        'لا توجد قياسات مؤرخة كافية لعرض الفرق.'),
      WeightChangeStatus.invalid || WeightChangeStatus.conflict ||
      WeightChangeStatus.scopeMismatch => copy(
        'Les mesures ne permettent pas une comparaison fiable.',
        'لا تسمح القياسات بإجراء مقارنة موثوقة.'),
    };
    return Card(child: Padding(
      padding: const EdgeInsets.all(20),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(text, key: const ValueKey('result-message')),
        if (r.status == WeightChangeStatus.available) ...[
          const SizedBox(height: 16),
          Text(copy('Première mesure', 'أول قياس')),
          number('first-date', r.first!.date),
          number('first-value', kg(r.first!.grams)),
          const SizedBox(height: 12),
          Text(copy('Dernière mesure', 'آخر قياس')),
          number('last-date', r.last!.date),
          number('last-value', kg(r.last!.grams)),
          const Divider(height: 32),
          Text(copy('Écart mesuré', 'الفرق المقاس')),
          number('delta', (r.deltaGrams! > 0 ? '+' : '') + kg(r.deltaGrams!)),
        ],
        const SizedBox(height: 16),
        Text(copy('Description uniquement, sans interprétation médicale.',
          'وصف فقط، دون تفسير طبي.'), key: const ValueKey('limitation')),
      ]),
    ));
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(copy('Paramètres', 'الإعدادات'))),
    body: SafeArea(child: Align(alignment: Alignment.topCenter, child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 640),
      child: SingleChildScrollView(key: const ValueKey('scroll'),
        padding: const EdgeInsets.all(20),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(copy('Aperçu de test — données fictives',
            'معاينة اختبار — بيانات وهمية'), key: const ValueKey('fixture-label'),
            style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 16),
          if (!detail) ...[
            Text(copy('Données personnelles', 'البيانات الشخصية'),
              key: const ValueKey('home'), style: Theme.of(context).textTheme.titleLarge),
            if (!widget.before) ...[
              const SizedBox(height: 16),
              OutlinedButton(key: const ValueKey('open'), focusNode: openFocus,
                onPressed: () => setState(() => detail = true),
                child: Text(copy('Évolution du poids', 'تغير الوزن'))),
            ],
          ] else ...[
            Text(copy('Évolution du poids', 'تغير الوزن'),
              key: const ValueKey('detail'), style: Theme.of(context).textTheme.headlineSmall),
            const SizedBox(height: 12),
            resultCard(),
            const SizedBox(height: 12),
            OutlinedButton(key: const ValueKey('back'), focusNode: backFocus,
              onPressed: () => setState(() => detail = false),
              child: Text(copy('Retour aux paramètres', 'العودة إلى الإعدادات'))),
          ],
        ]),
      ),
    ))),
  );
}

Map<String, Object?> inspect() {
  final out = <String, Object?>{'errors': List.of(errors)};
  final texts = <Map<String, Object?>>[];
  out['texts'] = texts;
  void visit(Element e) {
    final w = e.widget;
    if (w is Preview) {
      out['direction'] = Directionality.of(e).name;
      out['scale'] = MediaQuery.textScalerOf(e).scale(16) / 16;
    }
    final r = e.findRenderObject();
    if (r is RenderBox && r.attached && r.hasSize) {
      final p = r.localToGlobal(Offset.zero);
      if (p.dx.isFinite && p.dy.isFinite) {
        final bounds = <String, Object?>{'x': p.dx, 'y': p.dy,
          'w': r.size.width, 'h': r.size.height};
        final k = w.key;
        if (k is ValueKey<String>) {
          out[k.value] = {...bounds, if (w is Text) 'text': w.data,
            if (w is Text) 'direction': Directionality.of(e).name,
            if (w is OutlinedButton) 'focused': w.focusNode?.hasFocus ?? false};
        }
        if (w is Text && r is RenderParagraph) {
          texts.add({...bounds, 'text': w.data, 'exceeded': r.didExceedMaxLines});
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
  FlutterError.onError = (details) {
    errors.add(details.exceptionAsString());
    FlutterError.presentError(details);
  };
  final q = Uri.base.queryParameters;
  final ar = q['lang'] == 'ar';
  final large = q['large'] == '1';
  final before = q['before'] == '1';
  final result = describeWeightChange(expectedOwner: 'fixture-a',
    asOfDate: '2026-12-01', observations: fixture(q['case'] ?? 'down'));
  final theme = AminaVisualLanguage.harmonize(AminaTheme.light);
  final family = ar ? 'NotoSansArabic' : 'Inter';
  _read = (() => jsonEncode(inspect()).toJS).toJS;
  runApp(MaterialApp(
    debugShowCheckedModeBanner: false,
    locale: Locale(ar ? 'ar' : 'fr'),
    localizationsDelegates: AppLocalizations.localizationsDelegates,
    supportedLocales: AppLocalizations.supportedLocales,
    theme: theme.copyWith(textTheme: theme.textTheme.apply(fontFamily: family,
      fontFamilyFallback: kOfflineFontFallbacks)),
    builder: (context, child) => MediaQuery(
      data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(large ? 2 : 1)),
      child: child!,
    ),
    home: Preview(ar: ar, before: before, result: result),
  ));
}
