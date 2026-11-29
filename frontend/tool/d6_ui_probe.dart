// D6-A standalone browser fixture. Not a product route or a patient data source.
// The only data source is PersonalFixtureSession; no download/share APIs.
import 'dart:convert';
import 'dart:js_interop';
import 'dart:typed_data';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:crypto/crypto.dart';
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'd6_personal_export_fixture.dart';

@JS('d6UiMount')
external set _mount(JSFunction f);
@JS('d6UiInspect')
external set _inspect(JSFunction f);

final fixtureKey = GlobalKey<_PersonalFixtureScreenState>();
final errors = <String>[];
SemanticsHandle? _testSemantics;

class PersonalFixtureScreen extends StatefulWidget {
  const PersonalFixtureScreen({super.key, required this.ar, required this.dense});
  final bool ar;
  final bool dense;
  @override
  State<PersonalFixtureScreen> createState() => _PersonalFixtureScreenState();
}

class _PersonalFixtureScreenState extends State<PersonalFixtureScreen> {
  late final _session = PersonalFixtureSession(FixtureOwner.alpha, dense:widget.dense);
  final _confirmFocus = FocusNode(debugLabel:'d6-confirm');
  final _generateFocus = FocusNode(debugLabel:'d6-generate');
  final _cancelFocus = FocusNode(debugLabel:'d6-cancel');
  bool _labControls = false;
  bool _showDetails = false;
  int _detailPage = 0;
  static const _pageSize = 4;
  @override
  void dispose() {
    _confirmFocus.dispose();
    _generateFocus.dispose();
    _cancelFocus.dispose();
    _session.revoke();
    super.dispose();
  }
  String _displayUtc(DateTime at) {
    final l = MaterialLocalizations.of(context);
    return '${l.formatCompactDate(at)} · ${l.formatTimeOfDay(TimeOfDay.fromDateTime(at), alwaysUse24HourFormat:true)} UTC';
  }
  FixtureOwner _owner = FixtureOwner.alpha;
  PersonalFormat _format = PersonalFormat.pdf;
  int _days = 21;
  bool _locked = false;
  bool _agreed = false;
  PersonalPreview? _preview;
  String? _resultDigest;
  String? _resultFormat;
  String? _resultBase64;
  String? _failure;
  int _renders = 0;
  String t(String fr,String ar) => widget.ar ? ar : fr;
  String _formatLabel(PersonalFormat f) => f.name.toUpperCase();
  String _summary(int count,int missing) => t(
    'Lignes : $count · Mesures absentes : $missing',
    'عدد السطور: $count · عدد القياسات غير المتوفرة: $missing');

  void _clear() {
    _session.revoke();
    _showDetails = false; _detailPage = 0;
    _preview = null; _agreed = false; _resultDigest = null;
    _resultFormat = null; _resultBase64 = null; _failure = null;
  }
  void _change(VoidCallback action) => setState(() {
    _clear(); action();
  });
  void _createPreview() => setState(() {
    _clear();
    _preview = _session.preview(format:_format,
      locale:widget.ar?'ar':'fr',days:_days);
  });
  void _generate() {
    final p = _preview;
    if (p == null || !_agreed || _locked) return;
    setState(() {
      try {
        final now = DateTime.now().toUtc();
        final grant = _session.confirm(p, explicitlyConfirmed:_agreed,nowUtc:now);
        final Uint8List bytes = _session.render(grant,preview:p,nowUtc:now);
        _resultDigest = sha256.convert(bytes).toString();
        _resultFormat = p.format.name;
        // Test-only bridge for independent byte oracle; no browser download.
        _resultBase64 = base64Encode(bytes);
        bytes.fillRange(0,bytes.length,0);
        _renders++;
        _preview = null; _agreed = false;
      } catch (_) {
        _clear();
        _failure = t('Génération refusée.','تم رفض الإنشاء.');
      }
    });
  }
  Map<String,Object?> snapshot() => {
    'owner':_owner.name,'locked':_locked,'days':_days,'format':_format.name,
    'agreed':_agreed,'renders':_renders,
    'details':_showDetails,'detailPage':_detailPage,'dense':widget.dense,
    'focusConfirm':_confirmFocus.hasFocus,'focusGenerate':_generateFocus.hasFocus,
    'focusCancel':_cancelFocus.hasFocus,
    'primaryFocus':FocusManager.instance.primaryFocus?.debugLabel,
    'generateCanRequestFocus':_generateFocus.canRequestFocus,
    'preview':_preview == null ? null : {
      'digest':_preview!.digest,'owner':_preview!.owner.name,
      'format':_preview!.format.name,'start':_preview!.report.periodStartUtc.toIso8601String(),
      'end':_preview!.report.periodEndUtc.toIso8601String(),
      'rows':[for(final r in _preview!.report.observations)
        [r.recordedAtUtc.toIso8601String(),r.mgDl]],
    },
    'result':_resultDigest == null ? null : {
      'digest':_resultDigest,'format':_resultFormat,'base64':_resultBase64,
    },
    'failure':_failure,
  };
  Widget card(List<Widget> children) => Card(
    margin: const EdgeInsets.only(bottom:12),
    child: Padding(padding:const EdgeInsets.all(16),
      child:Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:children)));
  Widget heading(String s) => Padding(padding:const EdgeInsets.only(bottom:10),
    child:Semantics(header:true,child:Text(s,style:Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight:FontWeight.w700))));
  @override
  Widget build(BuildContext context) {
    final p = _preview;
    final count = p?.report.observations.length ?? 0;
    final missing = p?.report.observations.where((r)=>r.mgDl==null).length ?? 0;
    final pages = (count + _pageSize - 1) ~/ _pageSize;
    return Scaffold(
      appBar:AppBar(title:Text(t('Export personnel','تصدير شخصي'))),
      body:SafeArea(
        child:SingleChildScrollView(
          key:const ValueKey('d6-scroll'),
          padding:const EdgeInsets.fromLTRB(16,8,16,24),
          child:Center(child:ConstrainedBox(constraints:const BoxConstraints(maxWidth:720),
            child:Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[
              card([
                Text(t('DÉMONSTRATION — données fictives uniquement','عرض تجريبي — بيانات افتراضية فقط'),
                  style:TextStyle(color:AminaTheme.dangerFg,fontWeight:FontWeight.w800)),
                const SizedBox(height:8),
                Text(t('Aucun dossier patient, téléchargement ou partage.','لا يوجد ملف مريض أو تنزيل أو مشاركة.')),
                const SizedBox(height:12),
                TextButton(key:const ValueKey('d6-lab-controls'),
                  onPressed:()=>setState(()=>_labControls=!_labControls),
                  child:Text(_labControls?t('Masquer les commandes de test','إخفاء أدوات الاختبار'):
                    t('Commandes de test (laboratoire)','أدوات الاختبار (المختبر)'))),
                if(_labControls) Wrap(spacing:8,runSpacing:8,children:[
                  for(final owner in FixtureOwner.values)
                    ChoiceChip(key:ValueKey('d6-owner-${owner.name}'),label:Text(
                      t('Session fictive ${owner.name.toUpperCase()}','جلسة افتراضية ${owner.name.toUpperCase()}')),
                      selected:owner==_owner,
                      onSelected:(_)=>_change((){_owner=owner;_session.switchOwner(owner);})),
                  OutlinedButton(key:const ValueKey('d6-lock'),
                    onPressed:()=>_change((){_locked=!_locked;if(_locked){_session.lock();}else{_session.unlock();}}),
                    child:Text(_locked?t('Déverrouiller','فتح القفل'):t('Verrouiller','قفل'))),
                ]),
              ]),
              if(_locked) card([heading(t('Session verrouillée','الجلسة مقفلة')),
                Text(t('Aucun aperçu disponible.','لا توجد معاينة متاحة.'))])
              else ...[
                card([
                  heading(t('1. Choisir la période et le format','١. اختيار الفترة والصيغة')),
                  Wrap(spacing:8,runSpacing:8,children:[
                    for(final days in [7,21,90])
                      ChoiceChip(key:ValueKey('d6-days-$days'),selected:_days==days,
                        label:Text(t('$days jours','$days يوماً')),
                        onSelected:(_)=>_change(()=>_days=days)),
                  ]),
                  const SizedBox(height:12),
                  Wrap(spacing:8,runSpacing:8,children:[
                    for(final format in PersonalFormat.values)
                      ChoiceChip(key:ValueKey('d6-format-${format.name}'),
                        selected:_format==format,label:Text(_formatLabel(format)),
                        onSelected:(_)=>_change(()=>_format=format)),
                  ]),
                  const SizedBox(height:10),
                  if(_format==PersonalFormat.pdf) Text(t(
                    'PDF : maquette HTML imprimable ; PDF réel produit en CI uniquement.',
                    'PDF: نموذج HTML قابل للطباعة؛ ملف PDF الفعلي ينتج في الاختبارات فقط.')),
                  const SizedBox(height:12),
                  FilledButton(key:const ValueKey('d6-preview'),
                    onPressed:_createPreview,child:Text(t('Prévisualiser','معاينة'))),
                ]),
                if(p!=null) card([
                  heading(t('2. Vérifier les mesures fictives','٢. مراجعة القياسات الافتراضية')),
                  Text(t('Période UTC · ${_formatLabel(p.format)}','الفترة UTC · ${_formatLabel(p.format)}')),
                  Text(t('Du','من')),
                  Text(_displayUtc(p.report.periodStartUtc),textDirection:TextDirection.ltr),
                  Text(t('Au','إلى')),
                  Text(_displayUtc(p.report.periodEndUtc),textDirection:TextDirection.ltr),
                  const SizedBox(height:12),
                  Semantics(liveRegion:true,child:Text(
                    _summary(count,missing),
                    key:const ValueKey('d6-summary'))),
                  TextButton(key:const ValueKey('d6-detail'),
                    onPressed:()=>setState(()=>_showDetails=!_showDetails),
                    child:Text(_showDetails?t('Masquer les lignes','إخفاء السطور'):
                      t('Voir toutes les lignes ($count)','عرض جميع السطور ($count)'))),
                  if(_showDetails) ...[
                    for(final row in p.report.observations.skip(_detailPage*_pageSize).take(_pageSize))
                      Padding(padding:const EdgeInsets.symmetric(vertical:6),
                        child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
                          Text(_displayUtc(row.recordedAtUtc),textDirection:TextDirection.ltr,
                            style:Theme.of(context).textTheme.bodySmall),
                          Text(row.mgDl==null?t('Mesure absente','قياس غير متوفر'):'${row.mgDl} mg/dL',
                            textDirection:row.mgDl==null?null:TextDirection.ltr,
                            key:ValueKey('d6-value-${row.recordedAtUtc.millisecondsSinceEpoch}'),
                            style:Theme.of(context).textTheme.titleMedium),
                        ])),
                    if(pages>1) ...[
                      Semantics(liveRegion:true,child:Text(t('Page ${_detailPage+1} sur $pages','صفحة ${_detailPage+1} من $pages'))),
                      Wrap(spacing:8,runSpacing:8,children:[
                        OutlinedButton(key:const ValueKey('d6-page-prev'),
                          onPressed:_detailPage==0?null:()=>setState(()=>_detailPage--),
                          child:Text(t('Précédente','السابقة'))),
                        OutlinedButton(key:const ValueKey('d6-page-next'),
                          onPressed:_detailPage+1>=pages?null:()=>setState(()=>_detailPage++),
                          child:Text(t('Suivante','التالية'))),
                      ]),
                    ],
                  ],
                  const Divider(),
                  heading(t('3. Confirmation spécifique','٣. تأكيد خاص')),
                  FocusTraversalGroup(policy:OrderedTraversalPolicy(),
                    child:Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[
                    FocusTraversalOrder(order:const NumericFocusOrder(1),
                      child:CheckboxListTile(key:const ValueKey('d6-confirm'),
                    value:_agreed,focusNode:_confirmFocus,contentPadding:EdgeInsets.zero,
                    controlAffinity:ListTileControlAffinity.leading,
                    title:Text(t('Je confirme toutes les lignes de cet aperçu fictif, cette période et ce format.',
                      'أؤكد جميع سطور هذه المعاينة الافتراضية وهذه الفترة وهذه الصيغة.')),
                    subtitle:Text(t('Indépendant du consentement IA. Aucun envoi.',
                      'مستقل عن موافقة الذكاء الاصطناعي. لا إرسال.')),
                    onChanged:(v){
                      final retainFocus=_confirmFocus.hasFocus;
                      setState(()=>_agreed=v==true);
                      // Preserve the initiating keyboard focus across the enabled
                      // state change; do not jump to the generation action.
                      if(retainFocus) WidgetsBinding.instance.addPostFrameCallback((_){
                        if(mounted && _preview==p && !_locked) _confirmFocus.requestFocus();
                      });
                    })),
                    const SizedBox(height:8),
                    FocusTraversalOrder(order:const NumericFocusOrder(2),
                      child:FilledButton(key:const ValueKey('d6-generate'),focusNode:_generateFocus,
                        onPressed:_agreed?_generate:null,child:Text(t('Générer le prototype','إنشاء النموذج')))),
                    FocusTraversalOrder(order:const NumericFocusOrder(3),
                      child:TextButton(key:const ValueKey('d6-cancel'),focusNode:_cancelFocus,
                        onPressed:()=>setState(_clear),child:Text(t('Annuler','إلغاء')))),
                  ])),
                ]),
                if(_resultDigest!=null) card([
                  Semantics(key:const ValueKey('d6-result'),container:true,header:true,liveRegion:true,
                    child:Padding(padding:const EdgeInsets.only(bottom:10),
                      child:Text(t('Prototype généré en mémoire','تم إنشاء النموذج في الذاكرة'),
                        style:Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight:FontWeight.w700)))),
                  Text(_resultFormat=='pdf'?t('HTML imprimable, pas un PDF téléchargé','HTML قابل للطباعة، وليس ملف PDF منزلاً')
                    :t('${_resultFormat!.toUpperCase()} synthétique','${_resultFormat!.toUpperCase()} تجريبي')),
                  Text(t('Aucun fichier enregistré ni transmis.','لم يتم حفظ أو إرسال أي ملف.')),
                ]),
                if(_failure!=null) Semantics(liveRegion:true,child:Text(_failure!,style:TextStyle(color:AminaTheme.dangerFg))),
              ],
            ]),
          )),
        ),
      ),
    );
  }
}

Map<String,Object?> inspectUi() {
  final output=<String,Object?>{'errors':List<String>.of(errors),
    'controls':<String,Object?>{},'texts':<String>[],
    'state':fixtureKey.currentState?.snapshot()};
  void visit(Element element) {
    final w=element.widget;
    if(w is PersonalFixtureScreen) output['direction']=Directionality.of(element).name;
    if(w is Text && w.data!=null) (output['texts'] as List<String>).add(w.data!);
    final key=w.key;
    if(key is ValueKey<String> && key.value.startsWith('d6-')) {
      final box=element.findRenderObject();
      if(box is RenderBox && box.attached && box.hasSize) {
        final p=box.localToGlobal(Offset.zero);
        if(p.dx.isFinite&&p.dy.isFinite) {
          (output['controls'] as Map<String,Object?>)[key.value]={
            'x':p.dx,'y':p.dy,'w':box.size.width,'h':box.size.height,
            if(w is FilledButton) 'enabled':w.onPressed!=null,
          };
        }
      }
    }
    element.visitChildren(visit);
  }
  final root=WidgetsBinding.instance.rootElement;
  if(root!=null) visit(root);
  return output;
}
void main() {
  WidgetsFlutterBinding.ensureInitialized();
  FlutterError.onError=(details){errors.add(details.exceptionAsString());FlutterError.presentError(details);};
  _mount=((JSBoolean ar, JSBoolean dense, JSBoolean semantics){
    _testSemantics?.dispose();
    _testSemantics = semantics.toDart ? SemanticsBinding.instance.ensureSemantics() : null;
    final arabic=ar.toDart;
    final denseFixture=dense.toDart;
    final base=AminaVisualLanguage.harmonize(AminaTheme.light);
    final family=arabic?'NotoSansArabic':'Inter';
    runApp(MaterialApp(debugShowCheckedModeBanner:false,
      theme:base.copyWith(textTheme:base.textTheme.apply(fontFamily:family,fontFamilyFallback:kOfflineFontFallbacks),
        primaryTextTheme:base.primaryTextTheme.apply(fontFamily:family,fontFamilyFallback:kOfflineFontFallbacks)),
      locale:Locale(arabic?'ar':'fr'),
      localizationsDelegates:AppLocalizations.localizationsDelegates,
      supportedLocales:AppLocalizations.supportedLocales,
      builder:(context,child)=>denseFixture
         ? MediaQuery(data:MediaQuery.of(context).copyWith(textScaler:TextScaler.linear(2)),child:child!)
         : child!,
       home:PersonalFixtureScreen(key:fixtureKey,ar:arabic,dense:denseFixture)));
    return true.toJS;
  }).toJS;
  _inspect=(()=>jsonEncode(inspectUi()).toJS).toJS;
}
