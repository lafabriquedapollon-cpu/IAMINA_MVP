// Synthetic D9-B Web laboratory. No patient route, API, persistence or Save.
import 'dart:convert';
import 'dart:js_interop';
import 'package:amina/core/data/meal_food_catalog.dart';
import 'package:amina/core/data/nutrition_catalog.dart';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import '../d9_a/portion_observation.dart';
import '../d9_b/meal_draft.dart' show QuantityKind;
import 'catalogue_contract.dart';
import 'catalogue_meal.dart';

@JS('d9bRead')
external set read(JSFunction callback);
SemanticsHandle? semantics;
int errors = 0;

class MealPreview extends StatefulWidget {
  const MealPreview({super.key, required this.ar, required this.large,
    required this.scenario});
  final bool ar;
  final bool large;
  final String scenario;
  @override
  State<MealPreview> createState() => _MealPreviewState();
}

class _MealPreviewState extends State<MealPreview> {
  final lab = MealLab();
  MealSession? session;
  final scroll = ScrollController();
  final field = TextEditingController();
  final firstFocus = FocusNode(debugLabel: 'add-food');
  String screen = 'home';
  int revision = 0;
  int? activeLine;
  QuantityKind mode = QuantityKind.unset;
  bool invalid = false;

  bool get ar => widget.ar;
  Locale get locale => Locale(ar ? 'ar' : 'fr');
  String tr(String fr, String arabic) => ar ? arabic : fr;
  List<MealLine> get rows => session == null ? [] : lab.rows(session!);
  Set<String> get favorites => session == null ? {} : lab.favorites(session!);
  String food(String id) => mealFoodById(id)!.plainLabelFor(locale);
  String name(MealLine r) => r.foodId != null ? food(r.foodId!) :
    r.unknownName ?? tr('Nom à corriger','صحح الاسم');
  MealNutritionProfile? profile(MealLine r) => r.foodId == null ? null :
    catalogueProfile(r.foodId!);
  String decimal(MealLine row) => exactMeasureText(
    row.thousandths!,row.kind,arabic:ar)!;
  String quantity(MealLine r) => switch(r.kind) {
    QuantityKind.unset => tr('Quantité à préciser','حدد الكمية'),
    QuantityKind.unknown => tr('Quantité inconnue','الكمية غير معروفة'),
    QuantityKind.natural => profile(r)!.portions.firstWhere(
      (p)=>p.id == r.portionId).label.forLocale(locale),
    QuantityKind.grams => '${decimal(r)} g',
    QuantityKind.millilitres => '${decimal(r)} mL',
  };

  @override
  void initState() {
    super.initState();
    final s = lab.open(FixtureOwner.a);
    session = s;
    if (widget.scenario == 'selected') {
      lab.addKnown(s,'fries');
      lab.addKnown(s,'rice');
    } else if (widget.scenario == 'favorite') {
      lab.setFavorite(s,'rice',true);
    }
  }
  @override
  void dispose() {
    lab.lock();
    field.dispose();
    firstFocus.dispose();
    scroll.dispose();
    super.dispose();
  }
  void go(String next, {int? line, String initial = ''}) {
    FocusManager.instance.primaryFocus?.unfocus();
    revision++;
    screen = next;
    activeLine = line;
    mode = QuantityKind.unset;
    invalid = false;
    field.text = initial;
    if (scroll.hasClients) scroll.jumpTo(0);
  }
  void open(FixtureOwner owner) {
    session = lab.open(owner);
    go('home');
  }
  void lock() {
    lab.lock();
    session = null;
    go('locked');
  }
  void edit(MealLine row) {
    go('quantity',line:row.id,initial:row.thousandths == null ? '' :
      decimal(row));
    mode = row.kind;
  }
  void choose(MealLine row, QuantityKind next) {
    if (mode == next) return;
    field.clear();
    invalid = false;
    mode = next;
    lab.setQuantity(session!,row.id,next == QuantityKind.unknown ?
      QuantityKind.unknown : QuantityKind.unset);
    // Bring the active numeric editor into the initial viewport, without autofocus.
    if ((next == QuantityKind.grams || next == QuantityKind.millilitres) &&
        scroll.hasClients) {
      scroll.jumpTo(0);
    }
  }

  Widget btn(String key,String label,VoidCallback? action,
      {bool primary=false,bool selected=false,FocusNode? focus}) {
    final bound=session;
    final stamp=revision;
    final callback=action==null ? null : () {
      if (!mounted || stamp!=revision || !identical(bound,session)) return;
      setState(action);
    };
    return Padding(padding:const EdgeInsets.only(bottom:8),
      child:Semantics(selected:selected,child:primary ?
        FilledButton(key:ValueKey(key),onPressed:callback,focusNode:focus,
          style:FilledButton.styleFrom(minimumSize:const Size(48,48),
            visualDensity:VisualDensity.standard,
            tapTargetSize:MaterialTapTargetSize.padded,
            padding:const EdgeInsets.all(12)),
          child:Text(label,textAlign:TextAlign.center)) :
        OutlinedButton(key:ValueKey(key),onPressed:callback,focusNode:focus,
          style:OutlinedButton.styleFrom(minimumSize:const Size(48,48),
            visualDensity:VisualDensity.standard,
            tapTargetSize:MaterialTapTargetSize.padded,
            padding:const EdgeInsets.all(12)),
          child:Text(selected ? '✓ $label' : label,textAlign:TextAlign.center))));
  }
  Widget title(String key,String label) => Text(label,key:ValueKey(key),
    style:const TextStyle(fontSize:17,fontWeight:FontWeight.w700));
  Widget note(String label) => Padding(padding:const EdgeInsets.only(bottom:12),
    child:Text(label,style:const TextStyle(fontSize:13)));
  Widget group(List<Widget> children) => Card(child:Padding(
    padding:const EdgeInsets.all(12),child:Column(
      crossAxisAlignment:CrossAxisAlignment.stretch,children:children)));
  Widget value(MealLine row) => Directionality(
    textDirection:row.thousandths!=null ? TextDirection.ltr :
      (ar ? TextDirection.rtl : TextDirection.ltr),child:Text(quantity(row),key:ValueKey('observed-value-${row.id}')));
  Widget input(String key,String label,ValueChanged<String> changed) {
    final bound=session;
    final stamp=revision;
    return Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[
      Text(label),const SizedBox(height:8),
      Semantics(label:label,child:TextField(key:ValueKey(key),controller:field,
        // Numeric measures are LTR even within an RTL meal workflow.
        textDirection:key=='measure' ? TextDirection.ltr : null,
        autocorrect:false,enableSuggestions:false,enableIMEPersonalizedLearning:false,
        decoration:const InputDecoration(border:OutlineInputBorder()),
        onChanged:(v) {
          if (!mounted || stamp!=revision || !identical(bound,session)) return;
          setState(()=>changed(v));
        })),
      const SizedBox(height:12),
    ]);
  }
  Widget get back => btn('back-home',tr('Retour au repas','العودة إلى الوجبة'),
    ()=>go('home'),primary:true);

  List<Widget> home() {
    final s=session!;
    final items=rows;
    final fav=favorites.toList()..sort();
    return [
      title('home',tr('Mon repas','وجبتي')),
      note(tr('Ajoutez ce que vous avez consommé. Aucune quantité automatique.',
        'أضف ما تناولته. لا نقترح كمية تلقائيا.')),
      if (items.isEmpty) note(tr('Aucun aliment ajouté.','لم تضف أي طعام.')),
      for (final row in items) group([
        title('line-${row.id}',name(row)),value(row),
        const SizedBox(height:8),
        btn('edit-${row.id}',tr('Modifier la quantité','تعديل الكمية'),
          row.foodId==null && row.unknownName==null ? null : ()=>edit(row)),
        if (row.foodId==null) btn('rename-${row.id}',
          tr('Modifier le nom','تعديل الاسم'),
          ()=>go('unknown',line:row.id,initial:row.unknownName??'')),
        btn('remove-${row.id}',tr('Retirer cet aliment','إزالة هذا الطعام'),
          () {lab.remove(s,row.id);}),
      ]),
      btn('add-food',tr('Ajouter un aliment','إضافة طعام'),()=>go('browse'),
        primary:true,focus:firstFocus),
      btn('add-unknown',tr('Ajouter un aliment inconnu','إضافة طعام غير موجود'),
        ()=>go('unknown')),
      if (fav.isNotEmpty) ...[
        title('favorites-heading',tr('Mes favoris','المفضلة')),
        for (final id in fav) group([
          Text(food(id)),
          btn('favorite-add-$id',tr('Ajouter au repas','إضافة إلى الوجبة'),
            items.any((r)=>r.foodId==id) ? null : () {lab.addKnown(s,id);}),
          btn('favorite-remove-$id',tr('Retirer des favoris','إزالة من المفضلة'),
            () {lab.setFavorite(s,id,false);}),
        ]),
      ],
      note(tr('Brouillon de test. Aucun calcul de glucides.',
        'مسودة اختبار. لا نحسب الكربوهيدرات.')),
      btn('review',tr('Vérifier mon repas','راجع وجبتي'),
        items.isNotEmpty && items.every((r)=>r.ready) ? () {
          if (lab.beginReview(s)!=null) go('review');
        } : null,primary:true),
      btn('discard',tr('Abandonner le brouillon','التخلي عن المسودة'),
        items.isEmpty ? null : () {lab.discard(s);go('home');}),
    ];
  }
  List<Widget> browse() {
    final s=session!;
    final items=field.text.trim().isEmpty ?
      ['fries','rice','mint_tea'].map((id)=>mealFoodById(id)!).toList() :
      searchMealFoods(field.text,limit:8);
    return [
      title('browse',tr('Choisir un aliment','اختر طعاما')),
      const SizedBox(height:8),
      input('search',tr('Rechercher dans le catalogue','ابحث في قائمة الأطعمة'),(_) {}),
      if (items.isEmpty) note(tr('Aucun résultat. Ajoutez un aliment inconnu.',
        'لا توجد نتائج. أضف طعاما غير موجود.')),
      for (final item in items) group([
        title('result-${item.id}',food(item.id)),
        btn('add-${item.id}',tr('Ajouter au repas','إضافة إلى الوجبة'),
          rows.any((r)=>r.foodId==item.id) ? null : () {
            if (lab.addKnown(s,item.id)!=null) go('home');
          },primary:true),
        btn('fav-${item.id}',favorites.contains(item.id) ?
          tr('Retirer des favoris','إزالة من المفضلة') :
          tr('Ajouter aux favoris','إضافة إلى المفضلة'),
          () {lab.setFavorite(s,item.id,!favorites.contains(item.id));},
          selected:favorites.contains(item.id)),
      ]),
      btn('browse-unknown',tr('Ajouter un aliment inconnu','إضافة طعام غير موجود'),
        ()=>go('unknown')),back,
    ];
  }
  List<Widget> unknown() {
    final s=session!;
    return [
      title('unknown',tr('Aliment absent du catalogue','طعام غير موجود في القائمة')),
      note(tr('Nom déclaré, sans identification ni équivalence automatique.',
        'اسم تصرح به، دون تحديد أو معادلة تلقائية.')),
      input('unknown-name',tr('Nom de l’aliment','اسم الطعام'),(_) {invalid=false;}),
      if (invalid) Text(tr('Nom invalide ou déjà ajouté. Corrigez la saisie.',
        'الاسم غير صالح أو مضاف من قبل. صحح الإدخال.'),key:const ValueKey('invalid')),
      btn('unknown-apply',activeLine==null ? tr('Ajouter au repas','إضافة إلى الوجبة') :
        tr('Appliquer le nom','تطبيق الاسم'),() {
          final ok=activeLine==null ? lab.addUnknown(s,field.text)!=null :
            lab.renameUnknown(s,activeLine!,field.text);
          if (ok) {go('home');} else {invalid=true;}
        },primary:true),back,
    ];
  }
  List<Widget> quantities() {
    final s=session!;
    final row=rows.firstWhere((r)=>r.id==activeLine);
    final options=profile(row)?.portions??const <NutritionPortion>[];
    return [
      title('quantity',name(row)),
      note(tr('Décrivez la quantité réellement consommée.','صف الكمية التي تناولتها فعلا.')),
      if(mode==QuantityKind.grams || mode==QuantityKind.millilitres) ...[
        input('measure',mode==QuantityKind.grams ? tr('Votre mesure (g)','قياسك (g)') :
          tr('Votre mesure (mL)','قياسك (mL)'),(v) {
          final ok=lab.setQuantity(s,row.id,mode,raw:v);
          invalid=v.trim().isNotEmpty && !ok;
        }),
        if(invalid) Text(tr('Mesure invalide ou ambiguë. Corrigez la saisie.',
          'قياس غير صالح أو ملتبس. صحح الإدخال.'),key:const ValueKey('invalid')),
        note(tr('Pour trois décimales, utilisez le bouton séparateur décimal (٫). Aucun séparateur de milliers. Écrivez 1000.',
          'لثلاث خانات عشرية استخدم زر الفاصل العشري (٫). دون فاصل الآلاف. اكتب 1000.')),
        btn('decimal-separator',tr('Ajouter le séparateur décimal (٫)','أضف الفاصل العشري (٫)'),
          RegExp(r'^[0-9\u0660-\u0669\u06F0-\u06F9]{1,6}$').hasMatch(field.text) ? () {
            final next = '${field.text}٫';
            field.value = TextEditingValue(text:next,selection:TextSelection.collapsed(offset:next.length));
            lab.setQuantity(s,row.id,QuantityKind.unset);
            invalid = true;
          } : null),
      ],
      btn('mode-unknown',tr('Je ne connais pas la quantité','لا أعرف الكمية'),
        ()=>choose(row,QuantityKind.unknown),selected:mode==QuantityKind.unknown),
      if(options.isNotEmpty)
        btn('mode-natural',tr('Unité domestique','وحدة منزلية'),
          ()=>choose(row,QuantityKind.natural),selected:mode==QuantityKind.natural),
      if(row.foodId!='mint_tea')
        btn('mode-grams',tr('Quantité en grammes','الكمية بالغرام'),
          ()=>choose(row,QuantityKind.grams),selected:mode==QuantityKind.grams),
      if(row.foodId!='rice' && row.foodId!='fries')
        btn('mode-ml',tr('Quantité en mL','الكمية بالمليلتر'),
          ()=>choose(row,QuantityKind.millilitres),selected:mode==QuantityKind.millilitres),
      if(mode==QuantityKind.natural)
        for(final p in options)
          btn('portion-${p.id}',p.label.forLocale(locale),
            () {lab.setQuantity(s,row.id,QuantityKind.natural,portionId:p.id);},
            selected:row.portionId==p.id),
      value(row),
      note(tr('Aucune équivalence ni valeur nutritionnelle calculée ici.',
        'لا نحسب هنا أي معادلة أو قيمة غذائية.')),back,
    ];
  }
  List<Widget> review() {
    final s=session!;
    final snapshot=lab.review(s)!;
    return [
      title('reviewing',tr('Vérifiez votre repas','تحقق من وجبتك')),
      for(final row in snapshot.rows) group([Text(name(row)),value(row)]),
      note(tr('Simulation uniquement. Rien ne sera enregistré. Aucun calcul de glucides.',
        'محاكاة فقط. لن يحفظ شيء. لا نحسب الكربوهيدرات.')),
      btn('confirm',tr('Confirmer la simulation','تأكيد المحاكاة'),() {
        if(lab.confirm(s,snapshot,explicitlyConfirmed:true)!=null) go('done');
      },primary:true),
      btn('modify',tr('Modifier mon repas','تعديل وجبتي'),() {
        lab.cancelReview(s);go('home');
      }),
      btn('discard',tr('Abandonner le brouillon','التخلي عن المسودة'),() {
        lab.discard(s);go('home');
      }),
    ];
  }
  List<Widget> content() => switch(screen) {
    'home'=>home(),'browse'=>browse(),'unknown'=>unknown(),'quantity'=>quantities(),
    'review'=>review(),
    'done'=>[title('done',tr('Simulation terminée — rien enregistré',
      'اكتملت المحاكاة — لم يحفظ شيء')),back],
    _=>[title('locked',tr('Session fictive verrouillée','جلسة اختبار مقفلة'))],
  };
  @override
  Widget build(BuildContext context) {
    final theme=AminaVisualLanguage.harmonize(AminaTheme.light);
    return MaterialApp(debugShowCheckedModeBanner:false,locale:locale,
      localizationsDelegates:AppLocalizations.localizationsDelegates,
      supportedLocales:AppLocalizations.supportedLocales,
      theme:theme.copyWith(textTheme:theme.textTheme.apply(
        fontFamily:ar?'NotoSansArabic':'Inter',fontFamilyFallback:kOfflineFontFallbacks)),
      builder:(context,child)=>MediaQuery(data:MediaQuery.of(context).copyWith(
        textScaler:TextScaler.linear(widget.large?2:1)),child:child!),
      home:Scaffold(appBar:AppBar(title:Text(tr('Journal — repas','السجل — وجبة'))),
        body:SafeArea(child:Align(alignment:Alignment.topCenter,
          child:ConstrainedBox(constraints:const BoxConstraints(maxWidth:640),
            child:SingleChildScrollView(key:const ValueKey('scroll'),controller:scroll,
              padding:const EdgeInsets.all(20),child:Column(
                crossAxisAlignment:CrossAxisAlignment.stretch,children:[
                  Text(tr('Aperçu de test — données fictives uniquement',
                    'معاينة اختبار — بيانات وهمية فقط'),key:const ValueKey('fixture')),
                  const SizedBox(height:16),...content(),const Divider(),
                  note(tr('Contrôles du laboratoire — comptes fictifs',
                    'أدوات المختبر — حسابات وهمية')),
                  btn('owner-a',tr('Compte fictif A','حساب وهمي A'),()=>open(FixtureOwner.a)),
                  btn('owner-b',tr('Compte fictif B','حساب وهمي B'),()=>open(FixtureOwner.b)),
                  if(session!=null) btn('lock',tr('Verrouiller','إقفال'),lock),
                ])))))));
  }
}

// No arbitrary free text exposed to the harness.
Map<String,Object?> inspect() {
  final out=<String,Object?>{'errors':errors,'inputFocused':false};
  final texts=<Map<String,Object?>>[];
  final collisions=<String>[];
  out['texts']=texts;
  out['keyCollisions']=collisions;
  void visit(Element e) {
    final w=e.widget;
    if(e is StatefulElement && e.state is _MealPreviewState) {
      final s=e.state as _MealPreviewState;
      out.addAll({
        'stage':s.screen,'owner':s.session?.owner.name,
        'favorites':s.favorites.toList()..sort(),
        'hasReview':s.session!=null && s.lab.review(s.session!)!=null,
        'rows':s.rows.map((r)=><String,Object?>{
          'id':r.id,'foodId':r.foodId,'kind':r.kind.name,'portionId':r.portionId,
          'thousandths':r.thousandths,'hasName':r.unknownName!=null,
          'fixtureName':const ['Plat maison','طبق مغربي','Plat corrigé','طبق مصحح'].contains(r.unknownName),
        }).toList(),
        'fieldLength':s.field.text.runes.length,
        'fieldExactFixture':const ['1','1٫','1٫125'].indexOf(s.field.text),
        'renderedExact':<String,bool>{for(final row in s.rows)
          if(row.thousandths!=null) row.id.toString():
            s.quantity(row)=='1٫125 ${row.kind==QuantityKind.grams ? 'g' : 'mL'}'},
        'fieldFixture':const ['أرز','riz','1,000','١٢٥٫٢٥','125,25',
          '<invalid>','طبق مغربي','Plat maison','طبق مصحح','Plat corrigé',
          '125,5','١٢٥٫٥','NaN','1٫125','1']
          .indexOf(s.field.text),
      });
    }
    final r=e.findRenderObject();
    if(r is RenderBox && r.attached && r.hasSize) {
      final p=r.localToGlobal(Offset.zero);
      if(p.dx.isFinite && p.dy.isFinite) {
        final rect=<String,Object?>{'x':p.dx,'y':p.dy,'w':r.size.width,'h':r.size.height};
        final k=w.key;
        if(k is ValueKey<String>) {
          if (const {'errors','inputFocused','texts','keyCollisions','stage',
            'owner','favorites','hasReview','rows','fieldLength','fieldFixture',
            'fieldExactFixture','renderedExact',
            'direction','scale','editor'}.contains(k.value)) {
            collisions.add(k.value);
            e.visitChildren(visit);
            return;
          }
          out[k.value]={...rect,
            if(w is OutlinedButton) 'enabled':w.onPressed!=null,
            if(w is FilledButton) 'enabled':w.onPressed!=null,
            if(w is OutlinedButton) 'focused':w.focusNode?.hasFocus??false,
            if(w is FilledButton) 'focused':w.focusNode?.hasFocus??false,
          };
          if(k.value=='fixture') {
            out['direction']=Directionality.of(e).name;
            out['scale']=MediaQuery.textScalerOf(e).scale(16)/16;
          }
        }
        if(w is EditableText) {
          out['editor']={...rect,'focused':w.focusNode.hasFocus};
          out['inputFocused']=w.focusNode.hasFocus;
        }
        if(w is Text && r is RenderParagraph) {
          texts.add({...rect,'exceeded':r.didExceedMaxLines});
        }
      }
    }
    e.visitChildren(visit);
  }
  final root=WidgetsBinding.instance.rootElement;
  if(root!=null) visit(root);
  return out;
}
void main() {
  WidgetsFlutterBinding.ensureInitialized();
  semantics=SemanticsBinding.instance.ensureSemantics();
  FlutterError.onError=(_) {errors++;};
  final q=Uri.base.queryParameters;
  final scenario=q['scenario']??'empty';
  if(!const ['empty','selected','favorite'].contains(scenario)) {
    throw ArgumentError('Unknown fixture');
  }
  read=(()=>jsonEncode(inspect()).toJS).toJS;
  runApp(MealPreview(ar:q['lang']=='ar',large:q['large']=='1',scenario:scenario));
}
