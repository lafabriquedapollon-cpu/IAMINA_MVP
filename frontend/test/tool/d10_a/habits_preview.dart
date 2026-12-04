// Standalone Flutter Web QA. No application routes, DB, external AI, or storage.
import 'dart:convert';
import 'dart:js_interop';
import 'package:flutter/rendering.dart';
import 'package:amina/core/data/meal_food_catalog.dart';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:flutter/material.dart';
import 'habits_fixture.dart';

@JS('d10Read')
external set readFixture(JSFunction callback);
SemanticsHandle? semantics;
int errors = 0;

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  semantics = SemanticsBinding.instance.ensureSemantics();
  FlutterError.onError = (details) {
    errors++;
    FlutterError.presentError(details);
  };
  readFixture = (() => jsonEncode(inspectFixture()).toJS).toJS;
  final q = Uri.base.queryParameters;
  runApp(
    HabitsPreview(
      ar: q['lang'] == 'ar',
      large: q['large'] == '1',
      before: q['variant'] == 'before',
    ),
  );
}

class HabitsPreview extends StatefulWidget {
  const HabitsPreview({
    super.key,
    required this.ar,
    required this.large,
    required this.before,
  });
  final bool ar, large, before;
  @override
  State<HabitsPreview> createState() => _HabitsPreviewState();
}

class _HabitsPreviewState extends State<HabitsPreview> {
  late final model = HabitsFixture(before: widget.before);
  final favoriteFocus = {
    for (final id in HabitsFixture.catalogue)
      id: FocusNode(debugLabel: 'favorite-$id'),
  };
  final historyFocus = FocusNode(debugLabel: 'history');
  final habitFocus = FocusNode(debugLabel: 'habits');
  final resetFocus = FocusNode(debugLabel: 'reset');
  @override
  void dispose() {
    for (final node in favoriteFocus.values) {
      node.dispose();
    }
    historyFocus.dispose();
    habitFocus.dispose();
    resetFocus.dispose();
    super.dispose();
  }

  Locale get locale => Locale(widget.ar ? 'ar' : 'fr');
  String tr(String fr, String ar) => widget.ar ? ar : fr;
  String food(String id) => mealFoodById(id)!.plainLabelFor(locale);
  Widget heading(String title, {Key? key, double size = 19}) => Semantics(
    container: true,
    excludeSemantics: true,
    header: true,
    headingLevel: key == null ? 2 : 1,
    label: title,
    child: Text(
      title,
      key: key,
      style: TextStyle(
        fontSize: size,
        height: widget.before ? null : (key == null ? 1.3 : 1.15),
        fontWeight: FontWeight.w700,
        color: widget.before ? null : AminaTheme.ink900,
      ),
    ),
  );
  Widget section(String title, String body, List<Widget> content) => Card(
    semanticContainer: false,
    // Match the reference's content inset without shrinking tap targets.
    margin: widget.before ? null : const EdgeInsets.symmetric(horizontal: 1, vertical: 4),
    shape: widget.before ? null : RoundedRectangleBorder(
      borderRadius: BorderRadius.circular(AminaVisualLanguage.cardRadius),
      side: const BorderSide(color: Color(0xFFF0F3F2)),
    ),
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          heading(title),
          const SizedBox(height: 6),
          Text(body),
          if (content.isNotEmpty) const SizedBox(height: 12),
          ...content,
        ],
      ),
    ),
  );
  Widget foods(String sectionId, Iterable<String> ids, String empty) =>
      ids.isEmpty
      ? Text(empty, key: ValueKey('$sectionId-empty'))
      : Wrap(
          spacing: 8,
          runSpacing: 8,
          children: ids
              .map(
                (id) => Semantics(
                  container: true,
                  excludeSemantics: true,
                  label: food(id),
                  child: Chip(
                    key: ValueKey('$sectionId-$id'),
                    label: Text(food(id)),
                  ),
                ),
              )
              .toList(),
        );
  // Use the reference's base body size, while inheriting the full user text scale.
  TextStyle get habitLabelStyle => TextStyle(
    fontSize: 13,
    height: widget.ar ? 1.65 : 1.45,
    color: AminaVisualLanguage.secondaryText,
  );

  TextStyle get outlineLabelStyle => const TextStyle(
    fontSize: 14,
    height: 1.4,
    fontWeight: FontWeight.w700,
    fontFamilyFallback: kOfflineFontFallbacks,
  );

  @override
  Widget build(BuildContext context) {
    final theme = AminaVisualLanguage.harmonize(AminaTheme.light);
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      locale: locale,
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      theme: theme.copyWith(
        textTheme: theme.textTheme.apply(
          fontFamily: widget.ar ? 'NotoSansArabic' : 'Inter',
          fontFamilyFallback: kOfflineFontFallbacks,
        ),
      ),
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(
          context,
        ).copyWith(textScaler: TextScaler.linear(widget.large ? 2 : 1)),
        child: child!,
      ),
      home: Scaffold(
        body: SafeArea(
          child: Align(
            alignment: Alignment.topCenter,
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 640),
              child: SingleChildScrollView(
                padding: const EdgeInsets.fromLTRB(16, 24, 16, 24),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    LayoutBuilder(
                      builder: (context, constraints) => heading(
                        tr('Personnalisation', 'التخصيص'),
                        key: const ValueKey('page-heading'),
                        // Responsive base typography, independent of text scaling.
                        // Preserve the historical BEFORE model and Arabic typography.
                        size: !widget.before &&
                                !widget.ar &&
                                constraints.maxWidth < 448
                            ? 21
                            : 25,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      tr(
                        'Aperçu QA — données fictives, aucun enregistrement.',
                        'معاينة اختبارية — بيانات افتراضية، دون حفظ.',
                      ),
                    ),
                    const SizedBox(height: 12),
                    section(
                      tr('Favoris manuels', 'المفضلة اليدوية'),
                      tr(
                        'Vos choix, indépendants des habitudes.',
                        'اختياراتك مستقلة عن العادات.',
                      ),
                      [
                        Text(
                          tr('Sélection actuelle', 'الاختيار الحالي'),
                          style: TextStyle(
                            fontWeight: FontWeight.w600,
                            color: widget.before ? null : AminaTheme.ink900,
                          ),
                        ),
                        const SizedBox(height: 6),
                        foods(
                          'manual',
                          model.favorites,
                          tr('Aucun favori', 'لا توجد مفضلات'),
                        ),
                        const SizedBox(height: 12),
                        Text(
                          tr('Modifier les favoris', 'تعديل المفضلة'),
                          style: TextStyle(
                            fontWeight: FontWeight.w600,
                            color: widget.before ? null : AminaTheme.ink900,
                          ),
                        ),
                        const SizedBox(height: 6),
                        Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          children: HabitsFixture.catalogue
                              .map(
                                (id) => ConstrainedBox(
                                  constraints: const BoxConstraints(
                                    minWidth: 48,
                                    minHeight: 48,
                                  ),
                                  child: FilterChip(
                                    key: ValueKey('favorite-$id'),
                                    focusNode: favoriteFocus[id],
                                    materialTapTargetSize:
                                        MaterialTapTargetSize.padded,
                                    visualDensity: VisualDensity.standard,
                                    label: Text(food(id)),
                                    side: widget.before ? null : BorderSide(
                                      color: model.favorites.contains(id)
                                          ? AminaVisualLanguage.actionGreen
                                          : AminaVisualLanguage.fieldBorder,
                                    ),
                                    backgroundColor: widget.before ? null : AminaVisualLanguage.mintSurface,
                                    selectedColor: widget.before ? null : AminaVisualLanguage.mintSurface,
                                    labelStyle: widget.before ? null : TextStyle(
                                      color: AminaVisualLanguage.forest,
                                      fontSize: 12,
                                      fontWeight: model.favorites.contains(id)
                                          ? FontWeight.w700 : FontWeight.w600,
                                    ),
                                    selected: model.favorites.contains(id),
                                    onSelected: (_) => setState(
                                      () => model.toggleFavorite(id),
                                    ),
                                  ),
                                ),
                              )
                              .toList(),
                        ),
                      ],
                    ),
                    section(
                      tr('Historique récent', 'السجل الحديث'),
                      tr(
                        'Les entrées fictives, dans leur ordre de récence.',
                        'السجلات الافتراضية مرتبة من الأحدث.',
                      ),
                      [
                        if (!widget.before)
                          OutlinedButton(
                            key: const ValueKey('history'),
                            focusNode: historyFocus,
                            style: OutlinedButton.styleFrom(
                              minimumSize: const Size(48, 48),
                              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                              textStyle: outlineLabelStyle,
                              visualDensity: VisualDensity.standard,
                              tapTargetSize: MaterialTapTargetSize.padded,
                            ),
                            onPressed: () => setState(
                              () => model.showHistory(!model.historyOpen),
                            ),
                            child: Text(
                              model.historyOpen
                                  ? tr('Masquer l’historique', 'إخفاء السجل')
                                  : tr('Afficher l’historique', 'عرض السجل'),
                            ),
                          ),
                        if (model.historyOpen)
                          foods(
                            'recent',
                            model.recent,
                            tr('Aucune entrée', 'لا توجد سجلات'),
                          ),
                      ],
                    ),
                    section(
                      tr('Habitudes calculées', 'العادات المحسوبة'),
                      widget.before
                          ? tr(
                              'Reconstruction du comportement automatique',
                              'إعادة بناء السلوك التلقائي',
                            )
                          : tr(
                              'Simulation locale et temporaire. Ce choix ne constitue pas un consentement réel.',
                              'محاكاة محلية مؤقتة. هذا الاختيار ليس موافقة فعلية.',
                            ),
                      [
                        if (!widget.before)
                          SwitchListTile(
                            key: const ValueKey('habits'),
                            focusNode: habitFocus,
                            visualDensity: VisualDensity.standard,
                            contentPadding: const EdgeInsets.symmetric(
                              horizontal: 8,
                              vertical: 4,
                            ),
                            minTileHeight: 64,
                            title: Text(
                              tr('Afficher les habitudes', 'عرض العادات'),
                              style: habitLabelStyle,
                            ),
                            subtitle: Text(
                              model.enabled
                                  ? tr('Simulation active', 'المحاكاة مفعلة')
                                  : tr('Désactivé', 'معطّلة'),
                              style: habitLabelStyle,
                            ),
                            value: model.enabled,
                            onChanged: (v) =>
                                setState(() => model.setEnabled(v)),
                          ),
                        if (widget.before || model.enabled)
                          foods(
                            'habitual',
                            model.habitual,
                            tr(
                              'Pas assez d’observations',
                              'لا توجد ملاحظات كافية',
                            ),
                          )
                        else
                          Text(
                            tr(
                              'Aucune habitude affichée.',
                              'لا يتم عرض أي عادات.',
                            ),
                          ),
                      ],
                    ),
                    OutlinedButton(
                      key: const ValueKey('reset'),
                      focusNode: resetFocus,
                      style: OutlinedButton.styleFrom(
                        minimumSize: const Size(48, 48),
                        padding: widget.before ? null : const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                        textStyle: widget.before ? null : outlineLabelStyle,
                        visualDensity: VisualDensity.standard,
                        tapTargetSize: MaterialTapTargetSize.padded,
                      ),
                      onPressed: () => setState(model.reset),
                      child: Text(
                        tr('Réinitialiser la simulation', 'إعادة ضبط المحاكاة'),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

// Read-only QA observer: geometry and fixed synthetic IDs, no mutation hook.
Map<String, Object?> inspectFixture() {
  final out = <String, Object?>{'errors': errors};
  final rects = <String, Object?>{};
  final texts = <Object?>[];
  void visit(Element e) {
    final w = e.widget;
    if (e is StatefulElement && e.state is _HabitsPreviewState) {
      final s = e.state as _HabitsPreviewState;
      out.addAll({
        'enabled': s.model.enabled,
        'historyOpen': s.model.historyOpen,
        'favorites': s.model.favorites.toList()..sort(),
        'recent': s.model.recent,
        'habitual': s.model.habitual,
        'before': s.widget.before,
        'direction': s.widget.ar ? 'rtl' : 'ltr',
        'focus': s.favoriteFocus.entries.any((e) => e.value.hasFocus)
            ? 'favorite-${s.favoriteFocus.entries.firstWhere((e) => e.value.hasFocus).key}'
            : s.historyFocus.hasFocus
            ? 'history'
            : s.habitFocus.hasFocus
            ? 'habits'
            : s.resetFocus.hasFocus
            ? 'reset'
            : '',
      });
    }
    final r = e.findRenderObject();
    if (w is Card && !out.containsKey('cardBorderColor')) {
      final shape = w.shape;
      if (shape is RoundedRectangleBorder) {
        out['cardBorderColor'] = shape.side.color.toARGB32();
      }
    }
    if (w is FilterChip && w.key is ValueKey<String>) {
      final styles = out.putIfAbsent('favoriteStyles', () => <String, Object?>{}) as Map<String, Object?>;
      styles[(w.key as ValueKey<String>).value] = {
        'border': w.side?.color.toARGB32(),
        'background': w.backgroundColor?.toARGB32(),
        'weight': w.labelStyle?.fontWeight?.value,
      };
    }
    if (r is RenderBox && r.attached && r.hasSize) {
      final p = r.localToGlobal(Offset.zero);
      if (p.dx.isFinite && p.dy.isFinite) {
        final b = <String, Object?>{
          'x': p.dx,
          'y': p.dy,
          'w': r.size.width,
          'h': r.size.height,
        };
        final k = w.key;
        if (k is ValueKey<String>) {
          rects[k.value] = b;
          if (k.value == 'reset') {
            out['direction'] = Directionality.of(e).name;
            out['scale'] = MediaQuery.textScalerOf(e).scale(16) / 16;
          }
        }
        if (w is Text && r is RenderParagraph) {
          if (k is ValueKey<String> && k.value == 'page-heading') {
            final plain = r.text.toPlainText();
            final boxes = r.getBoxesForSelection(
              TextSelection(baseOffset: 0, extentOffset: plain.length),
            );
            final fontSize = r.text.style?.fontSize;
            out['headingText'] = plain;
            out['headingColor'] = r.text.style?.color?.toARGB32();
            out['headingLineCount'] =
                boxes.map((box) => (box.top * 100).round()).toSet().length;
            out['headingBaseFontSize'] = fontSize;
            out['headingScaledFontSize'] = fontSize == null
                ? null
                : MediaQuery.textScalerOf(e).scale(fontSize);
          }
          final fg = r.text.style?.color;
          Color bg = Theme.of(e).scaffoldBackgroundColor;
          e.visitAncestorElements((ancestor) {
            final a = ancestor.widget;
            if (a is Material && a.color != null && a.color!.a == 1.0) {
              bg = a.color!;
              return false;
            }
            if (a is Card) {
              bg = a.color ?? Theme.of(e).cardTheme.color ?? Colors.white;
              return false;
            }
            return true;
          });
          texts.add({
            ...b,
            'exceeded': r.didExceedMaxLines,
            'foreground': fg?.toARGB32(),
            'background': bg.toARGB32(),
            'fontSize': r.text.style?.fontSize,
          });
        }
      }
    }
    e.visitChildren(visit);
  }

  final root = WidgetsBinding.instance.rootElement;
  if (root != null) visit(root);
  out['rects'] = rects;
  out['texts'] = texts;
  return out;
}
