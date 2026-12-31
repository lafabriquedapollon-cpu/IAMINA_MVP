// Normal local journal surface for a genuinely admitted D1 product session.
// No Drift/legacy provider, fixed fixture, hidden test API or generic mutation.
import 'package:flutter/material.dart';
import 'package:uuid/uuid.dart';

import '../../core/domain/glucose_quantity_evidence.dart';
import '../../services/d1_journal_runtime_contract.dart';
import '../../services/d1_runtime_admission.dart';
import 'd1_journal_measure_read_port.dart';
import 'journal_screen.dart';
import 'journal_read_contract_v1.dart';

class D1ProductJournalSurface extends StatefulWidget {
  final D1RuntimeSession session;
  final Future<void> Function() onLock;
  final Future<void> Function(bool retirementUnconfirmed,String? uncertainUuid) onFailure;
  final VoidCallback? onReturnToDashboard;
  const D1ProductJournalSurface({super.key,required this.session,
    required this.onLock,required this.onFailure,this.onReturnToDashboard});

  @override
  State<D1ProductJournalSurface> createState()=>_ProductJournalState();
}

class _ProductJournalState extends State<D1ProductJournalSurface> {
  bool _historyOpen = false;
  late final D1RuntimeSession _presentationSession;
  late final D1SessionJournalMeasureReadPort _measureReadPort;

  @override
  void initState() {
    super.initState();
    _presentationSession = widget.session;
    _measureReadPort = D1SessionJournalMeasureReadPort(_presentationSession);
  }

  final _value=TextEditingController(),_insulin=TextEditingController(),
    _glycemic=TextEditingController(),_meal=TextEditingController(),
    _description=TextEditingController(),_fatigue=TextEditingController(),
    _sleep=TextEditingController(),_lookup=TextEditingController();
  GlucoseSourceUnit? _unit;
  bool _sick=false,_stressed=false,_tired=false,_active=false,_ramadan=false,_busy=false;
  String? _message;
  D1JournalReadResult? _result;
  static final _uuid=RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$');

  String _t(String fr,String ar,String en)=>
      switch(Localizations.localeOf(context).languageCode){'ar'=>ar,'en'=>en,_=>fr};
  double? _decimal(TextEditingController c)=>double.tryParse(c.text.trim().replaceAll(',','.'));
  String? _optional(TextEditingController c)=>c.text.trim().isEmpty?null:c.text.trim();
  bool get _available=>widget.session.isActive&&!_busy;

  void _invalid(){
    if(mounted) {
      setState(()=>_message=_t('Vérifiez les données saisies.',
        'تحقق من البيانات المدخلة.','Check the entered information.'));
    }
  }

  Future<void> _create() async {
    if(!_available)return;
    final raw=_decimal(_value),unit=_unit,insulin=_decimal(_insulin);
    final fatigue=int.tryParse(_fatigue.text.trim());
    if(raw==null||!raw.isFinite||raw<=0||unit==null||
        (raw%1==0&&raw.abs()>9007199254740991)||
        (_optional(_insulin)!=null&&(insulin==null||!insulin.isFinite||
          (insulin==0&&insulin.isNegative)||(insulin%1==0&&insulin.abs()>9007199254740991)))||
        (_optional(_fatigue)!=null&&(fatigue==null||fatigue.abs()>9007199254740991))){
      _invalid();return;
    }
    // Preserve declared unit and original quantity. A second independently
    // generated op ID is stable for this single explicit submission.
    final uuid=const Uuid().v4(),operationId=const Uuid().v4();
    late final JournalCompleteReadV1 entry;
    try{
      entry=JournalCompleteReadV1(
        metadata:JournalReadMetadataV1(clientUuid:uuid,createdAt:DateTime.now().toUtc(),
          loggedAt:null,source:'manual',syncStatus:'d5_candidate_local'),
        evidence:GlucoseQuantityEvidence.userEntry(originalValue:raw,declaredUnit:unit),
        context:JournalClinicalContextV1(insulinUnits:insulin,
          glycemicContext:_optional(_glycemic),mealType:_optional(_meal),
          mealDescription:_optional(_description),mealItemsJson:null,mealPortionsJson:null,
          fatigueLevel:fatigue,isSick:_sick,isStressed:_stressed,isTired:_tired,
          isActive:_active,ramadanMode:_ramadan,sleepQuality:_optional(_sleep)),
      );
    }catch(_){_invalid();return;}
    setState((){_busy=true;_message=null;_result=null;});
    try{
      final receipt=await widget.session.createJournalEntry(entry,operationId:operationId);
      if(!mounted||!widget.session.isActive)return;
      setState((){
        _lookup.text=receipt.clientUuid;
        _message=switch(receipt.status){
          D1JournalCreateStatus.created=>_t(
            'Mesure enregistrée localement. Reçu de mesure : ',
            'تم حفظ القياس محليًا. إيصال القياس: ',
            'Reading saved locally. Reading receipt: ')+receipt.clientUuid,
          D1JournalCreateStatus.duplicateEquivalent=>_t('Déjà présente, aucune nouvelle écriture.',
            'القياس موجود مسبقًا، لم تتم كتابة جديدة.','Already present; no new write.'),
          D1JournalCreateStatus.duplicateConflict=>_t('Conflit : la mesure existante est conservée.',
            'تعارض: تم الاحتفاظ بالقياس الموجود.','Conflict: existing reading preserved.'),
        };
      });
    }catch(error){
      await widget.onFailure(error is D1JournalRetirementUnconfirmed||
        widget.session.durableRetirementFailed,uuid);
    }finally{
      if(mounted)setState(()=>_busy=false);
    }
  }

  Future<void> _read() async {
    if(!_available)return;
    final uuid=_lookup.text.trim();
    if(uuid.length!=36||!_uuid.hasMatch(uuid)){_invalid();return;}
    setState((){_busy=true;_message=null;_result=null;});
    try{
      final result=await widget.session.readJournalEntry(uuid);
      if(mounted&&widget.session.isActive)setState(()=>_result=result);
    }catch(error){
      await widget.onFailure(error is D1JournalRetirementUnconfirmed||
        widget.session.durableRetirementFailed,null);
    }finally{
      if(mounted)setState(()=>_busy=false);
    }
  }

  Widget _field(TextEditingController c,String label,{bool numeric=false})=>Padding(
    padding:const EdgeInsets.only(bottom:10),
    child:TextField(controller:c,enabled:_available,
      keyboardType:numeric?const TextInputType.numberWithOptions(decimal:true):TextInputType.text,
      decoration:InputDecoration(labelText:label)),
  );
  Widget _flag(String label,bool value,ValueChanged<bool> update)=>SwitchListTile(
    contentPadding:EdgeInsets.zero,title:Text(label),value:value,
    onChanged:_available?(v)=>setState(()=>update(v)):null,
  );
  Widget _detail(){
    final result=_result;
    if(result==null)return const SizedBox.shrink();
    if(result is D1JournalMissing) {
      return Text(_t('Aucune mesure pour cet identifiant.',
        'لا يوجد قياس لهذا المعرّف.','No reading for this identifier.'));
    }
    if(result is D1JournalPartial){
      final r=result.reading;
      return Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
        Text(_t('Historique partiel','سجل جزئي','Partial history')),
        SelectableText('${r.evidence.originalRawValue} ${r.evidence.originalUnit?.ucumCode??''}'),
        SelectableText(r.recordedAt.toIso8601String()),
      ]);
    }
    final row=(result as D1JournalFull).entry,c=row.context;
    String optional(Object? value)=>value?.toString()??_t('Non renseigné','غير محدد','Not entered');
    String yesno(bool value)=>value?_t('Oui','نعم','Yes'):_t('Non','لا','No');
    return Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      SelectableText('${row.evidence.originalRawValue} ${row.evidence.originalUnit?.ucumCode??''}',
        style:Theme.of(context).textTheme.headlineSmall),
      SelectableText(row.metadata.createdAt.toIso8601String()),
      Text(_t('Contexte','السياق','Context'),style:Theme.of(context).textTheme.titleMedium),
      Text('${_t('Insuline','الأنسولين','Insulin')} : ${optional(c.insulinUnits)}'),
      Text('${_t('Contexte glycémique','سياق سكر الدم','Glucose context')} : ${optional(c.glycemicContext)}'),
      Text('${_t('Repas','الوجبة','Meal')} : ${optional(c.mealType)}'),
      Text('${_t('Description','الوصف','Description')} : ${optional(c.mealDescription)}'),
      Text('${_t('Fatigue','التعب','Fatigue')} : ${optional(c.fatigueLevel)}'),
      Text('${_t('Sommeil','النوم','Sleep')} : ${optional(c.sleepQuality)}'),
      Text('${_t('Maladie','المرض','Illness')} : ${yesno(c.isSick)}'),
      Text('${_t('Stress','التوتر','Stress')} : ${yesno(c.isStressed)}'),
      Text('${_t('Fatigué','متعب','Tired')} : ${yesno(c.isTired)}'),
      Text('${_t('Activité','النشاط','Activity')} : ${yesno(c.isActive)}'),
      Text('${_t('Ramadan','رمضان','Ramadan')} : ${yesno(c.ramadanMode)}'),
    ]);
  }

  @override
  Widget build(BuildContext context){
    if (!identical(_presentationSession, widget.session) || !widget.session.isActive) {
      return const SizedBox.shrink();
    }
    if (_historyOpen) {
      final session = widget.session;
      return JournalScreen.measures(
        measurePort: _measureReadPort,
        onBack: () => setState(() => _historyOpen = false),
        onLock: widget.onLock,
        onFailure: (error) async {
          if (!mounted || !identical(widget.session, session)) return;
          await widget.onFailure(
            error is D1JournalRetirementUnconfirmed || session.durableRetirementFailed,
            null,
          );
        },
      );
    }
    return Scaffold(
      appBar:AppBar(title:Text(_t('Coffre local vérifié','الخزنة المحلية الآمنة','Verified local vault'))),
      body:SafeArea(child:Center(child:ConstrainedBox(constraints:const BoxConstraints(maxWidth:540),
        child:ListView(padding:const EdgeInsets.all(20),children:[
          if(widget.onReturnToDashboard!=null)
            OutlinedButton(
              key:const ValueKey('d1-journal-return-dashboard'),
              onPressed:_available?(){
                if(mounted&&_available&&identical(_presentationSession,widget.session)){
                  widget.onReturnToDashboard?.call();
                }
              }:null,
              child:Text(_t('Retour au tableau de bord','العودة إلى لوحة المتابعة','Back to dashboard')),
            ),
          OutlinedButton(onPressed:()=>widget.onLock(),
            child:Text(_t('Verrouiller et se déconnecter','إغلاق وتسجيل الخروج','Lock and sign out'))),
          OutlinedButton(
            key: const Key('d1-open-measure-history'),
            onPressed: _available ? () => setState(() => _historyOpen = true) : null,
            child: Text(_t('Historique des mesures uniquement',
                'سجل القياسات فقط','Measurement history only')),
          ),
          const SizedBox(height:20),
          Text(_t('Journal sécurisé','السجل الآمن','Secure journal'),style:Theme.of(context).textTheme.headlineSmall),
          const SizedBox(height:12),
          _field(_value,_t('Glycémie','سكر الدم','Glucose reading'),numeric:true),
          Wrap(spacing:8,children:GlucoseSourceUnit.values.map((unit)=>ChoiceChip(
            label:Text(unit.ucumCode),selected:_unit==unit,
            onSelected:_available?(selected)=>setState(()=>_unit=selected?unit:null):null,
          )).toList()),
          const SizedBox(height:12),
          ExpansionTile(title:Text(_t('Contexte facultatif','سياق اختياري','Optional context')),children:[
            _field(_insulin,_t('Insuline déclarée','الأنسولين المسجل','Reported insulin'),numeric:true),
            _field(_glycemic,_t('Contexte glycémique','سياق سكر الدم','Glucose context')),
            _field(_meal,_t('Type de repas','نوع الوجبة','Meal type')),
            _field(_description,_t('Description du repas','وصف الوجبة','Meal description')),
            _field(_fatigue,_t('Niveau de fatigue','مستوى التعب','Fatigue level'),numeric:true),
            _field(_sleep,_t('Qualité du sommeil','جودة النوم','Sleep quality')),
            _flag(_t('Malade','مريض','Sick'),_sick,(v)=>_sick=v),
            _flag(_t('Stressé','متوتر','Stressed'),_stressed,(v)=>_stressed=v),
            _flag(_t('Fatigué','متعب','Tired'),_tired,(v)=>_tired=v),
            _flag(_t('Activité','نشاط','Active'),_active,(v)=>_active=v),
            _flag(_t('Ramadan','رمضان','Ramadan'),_ramadan,(v)=>_ramadan=v),
          ]),
          FilledButton(onPressed:_available?_create:null,
            child:Text(_t('Enregistrer la mesure','حفظ القياس','Save reading'))),
          if(_message!=null)Text(_message!),
          const Divider(height:36),
          Text(_t('Consulter une mesure','عرض قياس','Look up reading'),style:Theme.of(context).textTheme.titleLarge),
          const SizedBox(height:10),
          _field(_lookup,_t('Identifiant de mesure','معرّف القياس','Reading ID')),
          OutlinedButton(onPressed:_available?_read:null,
            child:Text(_t('Lire','قراءة','Read'))),
          _detail(),
        ]),
      ))),
    );
  }

  @override
  void dispose(){
    for(final c in [_value,_insulin,_glycemic,_meal,_description,_fatigue,_sleep,_lookup]){c.dispose();}
    super.dispose();
  }
}
