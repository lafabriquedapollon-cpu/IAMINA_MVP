// Synthetic D8-C Web fixture. Never a production route or a feedback sink.
import 'dart:convert';
import 'dart:js_interop';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'feedback_flow.dart';

@JS('d8cRead')
external set _read(JSFunction f);
@JS('d8cSwitch')
external set _switch(JSFunction f);
SemanticsHandle? semantics;
int errors = 0;
const fixtureText = 'Navigation simple — اقتراح';

class CommentEditor extends StatefulWidget {
  const CommentEditor({super.key, required this.initial, required this.label,
    required this.onChanged});
  final String initial;
  final String label;
  final ValueChanged<String> onChanged;
  @override
  State<CommentEditor> createState() => _CommentEditorState();
}

class _CommentEditorState extends State<CommentEditor> {
  late final TextEditingController controller;
  final focus = FocusNode(debugLabel: 'feedback-comment');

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
      key: const ValueKey('comment'), controller: controller, focusNode: focus,
      textInputAction: TextInputAction.newline,
      autocorrect: false, enableSuggestions: false,
      enableIMEPersonalizedLearning: false,
      minLines: 2, maxLines: 4,
      decoration: const InputDecoration(border: OutlineInputBorder()),
      onChanged: widget.onChanged,
    ),
  );
}

class Preview extends StatefulWidget {
  const Preview({super.key, required this.before, required this.large,
    required this.initialLanguage});
  final bool before;
  final bool large;
  final FixtureLanguage initialLanguage;

  @override
  State<Preview> createState() => _PreviewState();
}

class _PreviewState extends State<Preview> {
  late FeedbackContext scope;
  late FeedbackFlow flow;
  int editorRevision = 0;
  final openFocus = FocusNode(debugLabel: 'feedback-open');
  final scroll = ScrollController();
  bool opened = false;
  bool invalid = false;
  bool get ar => scope.language == FixtureLanguage.ar;
  String copy(String fr, String arabic) => ar ? arabic : fr;

  @override
  void initState() {
    super.initState();
    scope = FeedbackContext(FixtureOwner.a, widget.initialLanguage, 1);
    flow = FeedbackFlow(scope);
    _switch = ((JSBoolean language) {
      if (!mounted) return;
      setState(() {
        final localeChange = language.toDart;
        scope = FeedbackContext(
          localeChange ? scope.owner :
            (scope.owner == FixtureOwner.a ? FixtureOwner.b : FixtureOwner.a),
          localeChange ?
            (ar ? FixtureLanguage.fr : FixtureLanguage.ar) : scope.language,
          scope.epoch + 1,
        );
        flow.changeContext(scope);
        editorRevision++;
        invalid = false;
        top();
      });
    }).toJS;
  }

  @override
  void dispose() {
    flow.retire();
    openFocus.dispose();
    scroll.dispose();
    super.dispose();
  }

  void top() {
    FocusManager.instance.primaryFocus?.unfocus();
    if (scroll.hasClients) scroll.jumpTo(0);
  }

  void leave() {
    flow.discard();
    editorRevision++;
    invalid = false;
    opened = false;
    top();
  }

  void update(FeedbackCategory? category, String comment) {
    invalid = !flow.edit(category: category, comment: comment);
    if (invalid) {
      editorRevision++;
      top();
    }
  }

  String label(FeedbackCategory category) => switch (category) {
    FeedbackCategory.usability => copy('Facilité d’utilisation', 'سهولة الاستخدام'),
    FeedbackCategory.bug => copy('Problème technique', 'مشكلة تقنية'),
    FeedbackCategory.suggestion => copy('Suggestion', 'اقتراح'),
    FeedbackCategory.other => copy('Autre', 'أخرى'),
  };

  Widget heading(String key, String value) => Text(value, key: ValueKey(key),
      style: const TextStyle(fontWeight: FontWeight.w600));

  static final outlinedStyle = OutlinedButton.styleFrom(
    minimumSize: const Size(48, 48), visualDensity: VisualDensity.standard,
    tapTargetSize: MaterialTapTargetSize.padded,
    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10));
  static final filledStyle = FilledButton.styleFrom(
    minimumSize: const Size(48, 48), visualDensity: VisualDensity.standard,
    tapTargetSize: MaterialTapTargetSize.padded,
    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10));

  Widget action(String key, String value, VoidCallback? onPressed,
      {bool primary = false}) => Padding(
    padding: const EdgeInsets.only(bottom: 8),
    child: primary
      ? FilledButton(key: ValueKey(key), style: filledStyle,
          onPressed: onPressed, child: Text(value))
      : OutlinedButton(key: ValueKey(key), style: outlinedStyle,
          onPressed: onPressed, child: Text(value)));

  List<Widget> rejectionView() => [
    heading('invalid', copy('Commentaire refusé', 'تم رفض التعليق')),
    const SizedBox(height: 12),
    Text(copy('Le texte et la catégorie ont été effacés. Vous pouvez recommencer sans conserver le texte refusé.',
      'تم مسح النص والفئة. يمكنك البدء من جديد دون حفظ النص المرفوض.')),
    const SizedBox(height: 16),
    action('retry', copy('Réessayer', 'إعادة المحاولة'), () {
      setState(() {
        flow.discard();
        editorRevision++;
        invalid = false;
        top();
      });
    }, primary: true),
    action('exit', copy('Quitter sans conserver', 'الخروج دون حفظ'),
      () => setState(leave)),
  ];

  List<Widget> editView() {
    final boundScope = scope;
    final revision = editorRevision;
    return [
    heading('edit', copy('Votre avis sur l’application', 'رأيك في التطبيق')),
    const SizedBox(height: 12),
    Text(copy('Facultatif. Ne saisissez ni données de santé ni informations personnelles.',
      'اختياري. لا تدخل بيانات صحية أو معلومات شخصية.'), key: const ValueKey('warning')),
    const SizedBox(height: 12),
    heading('category-label', copy('Catégorie', 'الفئة')),
    for (final category in FeedbackCategory.values)
      Padding(padding: const EdgeInsets.only(top: 6),
        child: OutlinedButton(
          key: ValueKey('cat-${category.name}'), style: outlinedStyle,
          onPressed: () => setState(() => update(category, flow.comment)),
          child: Text(flow.category == category
            ? '✓ ${label(category)}' : label(category)))),
    const SizedBox(height: 16),
    heading('comment-label', copy('Commentaire (facultatif)', 'تعليق (اختياري)')),
    const SizedBox(height: 6),
    CommentEditor(
      key: ValueKey<int>(revision), initial: flow.comment,
      label: copy('Commentaire (facultatif)', 'تعليق (اختياري)'),
      onChanged: (value) {
        if (!mounted || !opened || flow.stage != FeedbackStage.editing ||
            !identical(scope, boundScope) || editorRevision != revision) {
          return;
        }
        setState(() => update(flow.category, value));
      },
    ),
    const SizedBox(height: 6),
    Text(copy('500 caractères Unicode maximum', '500 حرف Unicode كحد أقصى'),
      key: const ValueKey('comment-limit')),
    const SizedBox(height: 16),
    action('review', copy('Relire mon avis', 'مراجعة رأيي'),
      flow.canReview ? () => setState(() {
        flow.review();
        editorRevision++;
        top();
      }) : null,
      primary: true),
    action('exit', copy('Quitter sans conserver', 'الخروج دون حفظ'),
      () => setState(leave)),
    ];
  }

  List<Widget> reviewView() {
    final snapshot = flow.pending!;
    return [
      heading('reviewing', copy('Vérifiez votre avis', 'تحقق من رأيك')),
      const SizedBox(height: 12),
      Text(copy('Ceci est un aperçu de simulation. Aucun message ne sera envoyé.',
        'هذه معاينة للمحاكاة. لن يتم إرسال أي رسالة.'), key: const ValueKey('no-send')),
      const SizedBox(height: 12),
      Card(child: Padding(padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          heading('review-category', label(snapshot.category)),
          const SizedBox(height: 8),
          if (snapshot.comment.isEmpty)
            Text(copy('Aucun commentaire', 'لا يوجد تعليق'), key: const ValueKey('empty-comment'))
          else
            Text(snapshot.comment, key: const ValueKey('review-comment')),
        ]))),
      const SizedBox(height: 12),
      Text(copy('Ne confirmez pas si le texte contient des informations personnelles ou médicales.',
        'لا تؤكد إذا كان النص يحتوي على معلومات شخصية أو طبية.'),
        key: const ValueKey('review-warning')),
      const SizedBox(height: 12),
      action('confirm', copy('Confirmer la simulation', 'تأكيد المحاكاة'), () {
        setState(() {
          flow.confirm(snapshot, currentContext: scope, explicitlyConfirmed: true);
          top();
        });
      }, primary: true),
      action('modify', copy('Modifier', 'تعديل'),
        () => setState(() { flow.cancelReview(); top(); })),
      action('exit', copy('Annuler et quitter', 'إلغاء وخروج'),
        () => setState(leave)),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final theme = AminaVisualLanguage.harmonize(AminaTheme.light);
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      locale: Locale(ar ? 'ar' : 'fr'),
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      theme: theme.copyWith(textTheme: theme.textTheme.apply(
        fontFamily: ar ? 'NotoSansArabic' : 'Inter',
        fontFamilyFallback: kOfflineFontFallbacks)),
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(
          textScaler: TextScaler.linear(widget.large ? 2 : 1)),
        child: child!,
      ),
      home: Scaffold(
        appBar: AppBar(title: Text(copy('Paramètres', 'الإعدادات'))),
        body: SafeArea(child: Align(alignment: Alignment.topCenter,
          child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 640),
            child: SingleChildScrollView(
              key: const ValueKey('scroll'), controller: scroll,
              padding: const EdgeInsets.all(20),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(copy('Aperçu de test — données fictives uniquement',
                    'معاينة اختبار — بيانات وهمية فقط'), key: const ValueKey('fixture')),
                  const SizedBox(height: 16),
                  if (!opened) ...[
                    heading('home', copy('À propos de l’application', 'حول التطبيق')),
                    if (!widget.before) ...[
                      const SizedBox(height: 12),
                      OutlinedButton(key: const ValueKey('open'), focusNode: openFocus,
                        style: outlinedStyle,
                        onPressed: () => setState(() { opened = true; top(); }),
                        child: Text(copy('Donner mon avis', 'إبداء رأيي'))),
                    ],
                  ] else if (invalid && flow.stage == FeedbackStage.editing) ...rejectionView()
                  else if (flow.stage == FeedbackStage.editing) ...editView()
                  else if (flow.stage == FeedbackStage.reviewing) ...reviewView()
                  else if (flow.stage == FeedbackStage.simulated) ...[
                    heading('done', copy('Simulation terminée — aucun envoi',
                      'اكتملت المحاكاة — لم يتم إرسال شيء')),
                    const SizedBox(height: 16),
                    action('back', copy('Retour aux paramètres', 'العودة إلى الإعدادات'),
                      () => setState(leave)),
                  ] else ...[
                    heading('retired', copy('Aperçu indisponible', 'المعاينة غير متاحة')),
                    action('exit', copy('Quitter', 'خروج'), () => setState(leave)),
                  ],
                ]),
            ),
          ),
        )),
      ),
    );
  }
}

// Only synthetic proof flags and geometry. Never expose raw typed text via JS.
Map<String, Object?> inspect() {
  final out = <String, Object?>{'errors': errors};
  final texts = <Map<String, Object?>>[];
  out['texts'] = texts;
  void visit(Element e) {
    final w = e.widget;
    if (e is StatefulElement && e.state is _PreviewState) {
      final state = e.state as _PreviewState;
      out.addAll({
        'stage': state.flow.stage.name,
        'category': state.flow.category?.name,
        'draftLength': state.flow.comment.runes.length,
        'inputLength': 0,
        'exactDraftFixture': state.flow.comment == fixtureText,
        'exactInputFixture': false,
        'exactExtendedDraftFixture': state.flow.comment == '$fixtureText x',
        'exactExtendedInputFixture': false,
        'commentFocused': false,
        'pending': state.flow.pending != null,
        'exactFixture': state.flow.pending?.comment == fixtureText,
        'owner': state.scope.owner.name,
        'epoch': state.scope.epoch,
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
            if (w is Text) 'matchesFixture': w.data == fixtureText,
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
          out['exactInputFixture'] = w.controller.text == fixtureText;
          out['exactExtendedInputFixture'] = w.controller.text == '$fixtureText x';
          out['commentFocused'] = w.focusNode.hasFocus;
        }
        if (w is Text && r is RenderParagraph) {
          texts.add({...bounds, 'exceeded': r.didExceedMaxLines,
            'key': w.key is ValueKey<String> ? (w.key as ValueKey<String>).value : null});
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
  // Count failures without logging input or exception contents.
  FlutterError.onError = (_) { errors++; };
  final q = Uri.base.queryParameters;
  _read = (() => jsonEncode(inspect()).toJS).toJS;
  runApp(Preview(before: q['before'] == '1', large: q['large'] == '1',
    initialLanguage: q['lang'] == 'ar' ? FixtureLanguage.ar : FixtureLanguage.fr));
}
