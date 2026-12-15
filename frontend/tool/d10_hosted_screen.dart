// Protected hosted recipe only. No patient credentials, persistent storage,
// actual journal, sync, clinical API, or production application route.
import 'dart:async';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'd10_hosted_capture.dart';
import 'd10_hosted_store.dart';
import 'd10_hosted_projection.dart' as ref;

class D10HostedScreen extends StatefulWidget {
  const D10HostedScreen({required this.eligible,super.key});
  final bool Function() eligible;
  @override
  State<D10HostedScreen> createState()=>_D10HostedScreenState();
}

class _D10HostedScreenState extends State<D10HostedScreen> with WidgetsBindingObserver {
  D10SyntheticV13? _db;
  D10CaptureStore? _store;
  D10ConsentFixtureSession? _session;
  final _ids=<String>[];
  List<ref.Pattern> _patterns=const [];
  D10ConsentTicket? _ticket;
  late final DateTime _now;
  String _phase='loading';
  bool _checked=false,_foreground=true,_corrected=false,_deleted=false;
  int _epoch=0;
  String _tr(String fr,String ar,String en)=>switch(Localizations.localeOf(context).languageCode){
    'ar'=>ar,'en'=>en,_=>fr,
  };

  @override
  void initState(){
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _now=DateTime.now().toUtc();
    unawaited(_open());
  }
  DateTime _day(int day,int hour)=>DateTime.utc(_now.year,_now.month,_now.day-day,hour);
  D10CaptureCandidate _capture(String id,D10CaptureKind kind,DateTime at,
      {D10SleepQuality? sleep})=>D10CaptureCandidate.confirm(
    kind:kind,source:D10CaptureSource.manual,recordId:id,
    eventId:kind==D10CaptureKind.measurement?id:'${kind.name}-$id',
    confirmed:true,year:at.year,month:at.month,day:at.day,hour:at.hour,
    minute:at.minute,offsetMinutes:0,nowUtc:_now,
    authoritativeLoggedAt:kind==D10CaptureKind.measurement?at:null,
    sleepQuality:sleep)!;
  List<D10CaptureCandidate> _captures(String id,int day,{int meal=12})=>[
    _capture(id,D10CaptureKind.measurement,_day(day,8)),
    _capture(id,D10CaptureKind.meal,_day(day,meal)),
    _capture(id,D10CaptureKind.sleepDeclaration,_day(day,9),sleep:D10SleepQuality.good),
  ];
  bool _valid(int epoch)=>mounted&&_foreground&&widget.eligible()&&epoch==_epoch;
  Future<void> _open() async {
    D10SyntheticV13? db;
    final epoch=_epoch;
    try{
      if(!widget.eligible())throw StateError('Fixture refused');
      db=await D10SyntheticV13.openHostedMemory();
      final store=D10CaptureStore(db);
      for(var day=1;day<=3;day++){
        final id='d10-fixture-$day';
        await store.insert(operation:'seed-$day',id:id,expected:day-1,
          measuredAt:_day(day,8),glucose:100,captures:_captures(id,day));
        _ids.add(id);
      }
      if(!_valid(epoch)){await db.close();return;}
      setState(() { _db=db; _store=store; _session=D10ConsentFixtureSession(store); _phase='off'; });
    }catch(_){
      await db?.close();
      if(_valid(epoch))setState(()=>_phase='unavailable');
    }
  }

  void _clear(){_patterns=const [];_ticket=null;_checked=false;}
  @override
  void didChangeAppLifecycleState(AppLifecycleState state){
    if(state==AppLifecycleState.resumed){_foreground=true;return;}
    if(state==AppLifecycleState.inactive)return;
    _foreground=false;
    ++_epoch;
    if(mounted)setState((){
      _clear();
      // Conservative: no grant on resume. A pending/error state is not repaired.
      _phase='unavailable';
    });
  }
  Future<void> _activate() async {
    if(_phase!='off'||!_checked||!widget.eligible()||!_foreground)return;
    final store=_store!,session=_session!;
    final locale=Localizations.localeOf(context).languageCode;
    final hash=D10ConsentFixtureSession.noticeHash(locale);
    if(hash==null)return;
    final epoch=++_epoch;
    setState(() { _clear(); _phase='busy'; });
    try{
      final generation=await store.generation();
      if(!_valid(epoch))return;
      await session.activateFixture(purpose:D10HabitsNoticeCandidate.purpose,
        version:D10HabitsNoticeCandidate.version,locale:locale,hash:hash,
        explicitGesture:true,expectedGeneration:generation);
      await _refresh(epoch);
    }catch(_){if(_valid(epoch))setState(() { _clear(); _phase='unavailable'; });}
  }
  Future<void> _refresh(int epoch) async {
    final store=_store!,session=_session!;
    if(!_valid(epoch))return;
    // All synthetic reads and the revision/consent recheck are inside one
    // SQLite transaction. This is not a patient admission or multi-tab lock.
    final result=await store.db.transaction<({D10ConsentTicket ticket,List<ref.Pattern> patterns})?>(()async{
      final ticket=await session.ticketFixture();
      if(ticket==null||!_valid(epoch))return null;
      final rows=<ref.Observation>[];
      for(final id in _ids){
        for(final a in await store.anchors(id)){
          final kind=a['kind'] as String;
          final signal=switch(kind){
            'measurement'=>ref.Signal.measurement,'meal'=>ref.Signal.meal,
            'sleepDeclaration'=>ref.Signal.sleep,_=>throw StateError('Invalid fixture kind'),
          };
          final basis=switch(signal){
            ref.Signal.measurement=>ref.Basis.measurementTime,
            ref.Signal.meal=>ref.Basis.mealTime,ref.Signal.sleep=>ref.Basis.sleepDeclaration,
          };
          final sleep=switch(a['sleep_quality']){
            'good'=>ref.Sleep.good,'bad'=>ref.Sleep.bad,null=>null,_=>throw StateError('Invalid fixture sleep'),
          };
          final stamp=a['civil_stamp'] as String;
          final parsed=ref.civilTime(stamp);
          if(parsed==null||parsed.utc!=DateTime.tryParse(a['instant_utc'] as String))throw StateError('Fixture capture mismatch');
          rows.add(ref.Observation('fixture-900001',a['event_id'] as String,signal,basis,
            ref.Source.manual,stamp,sleep:sleep));
        }
      }
      final suppression=await store.db.customSelect(
        'SELECT motif,generation FROM d10_suppression_v1').get();
      final hidden=suppression.where((r)=>r.read<int>('generation')==ticket.generation)
        .map((r)=>r.read<String>('motif')).toSet();
      final patterns=ref.project('fixture-900001',_now,rows)
        .where((p)=>!hidden.contains(p.key)).toList(growable:false);
      if(!await session.validateFixture(ticket)||!_valid(epoch))return null;
      return (ticket:ticket,patterns:patterns);
    });
    if(!_valid(epoch))return;
    setState((){
      _ticket=result?.ticket;_patterns=result?.patterns??const [];
      _phase=result==null?'unavailable':'on';
    });
  }
  Future<void> _stop() async {
    if(!{'on','stop-unconfirmed'}.contains(_phase))return;
    final epoch=++_epoch;
    setState(() { _clear(); _phase='busy'; });
    try{
      await _session!.withdrawFixture();
      if(_valid(epoch))setState(()=>_phase='off');
    }catch(_){if(_valid(epoch))setState(()=>_phase='stop-unconfirmed');}
  }
  Future<void> _mutate(String action,{String? motif}) async {
    final ticket=_ticket;
    if(_phase!='on'||ticket==null||!widget.eligible()||!_foreground)return;
    final epoch=++_epoch,store=_store!,session=_session!;
    setState(() { _clear(); _phase='busy'; });
    try{
      await store.db.transaction(()async{
        if(!_valid(epoch)||!await session.validateFixture(ticket))throw StateError('Stale fixture ticket');
        if(action=='hide'){
          await store.hideFixture(motif!,ticket.generation);
        }else if(action=='correct'&&!_corrected&&!_deleted){
          await store.correctFixture(operation:'correct-fixture-1',id:'d10-fixture-1',
            expected:ticket.revision,expectedRowRevision:1,measuredAt:_day(1,8),
            glucose:100,captures:_captures('d10-fixture-1',1,meal:13));
        }else if(action=='delete'&&!_deleted){
          await store.db.customStatement("DELETE FROM log_entries WHERE client_uuid = ?",['d10-fixture-1']);
        }else{throw StateError('Unknown fixture operation');}
      });
      if(!_valid(epoch))return;
      if(action=='correct')_corrected=true;
      if(action=='delete')_deleted=true;
      await _refresh(epoch);
    }catch(_){if(_valid(epoch))setState(() { _clear(); _phase='unavailable'; });}
  }
  @override
  void dispose(){
    ++_epoch;WidgetsBinding.instance.removeObserver(this);
    final db=_db;if(db!=null)unawaited(db.close());
    super.dispose();
  }
  String _label(ref.Pattern p)=>switch(p.signal){
    ref.Signal.measurement=>_tr('Mesures à ${p.bucket} h','القياسات عند ${p.bucket}','Measurements at ${p.bucket}:00'),
    ref.Signal.meal=>_tr('Repas à ${p.bucket} h','الوجبات عند ${p.bucket}','Meals at ${p.bucket}:00'),
    ref.Signal.sleep=>p.bucket=='good'?_tr('Sommeil déclaré bon','نوم مُصرّح بجودته','Reported good sleep'):_tr('Sommeil déclaré mauvais','نوم مُصرّح بسوء جودته','Reported poor sleep'),
  };
  @override
  Widget build(BuildContext context){
    final locale=Localizations.localeOf(context).languageCode;
    final notice=D10HabitsNoticeCandidate.textFor(locale);
    final status=switch(_phase){
      'off'=>_tr('Désactivées','متوقفة','Off'),
      'on'=>_tr('Activées','مفعّلة','On'),
      'stop-unconfirmed'=>_tr('Retrait non confirmé','السحب غير مؤكد','Withdrawal unconfirmed'),
      'unavailable'=>_tr('Indisponible — rouvrir la recette','غير متاح — أعد فتح الاختبار','Unavailable — reopen recipe'),
      _=>_tr('Vérification…','جارٍ التحقق…','Checking…'),
    };
    final style=OutlinedButton.styleFrom(minimumSize:const Size(48,48),
      foregroundColor:AminaTheme.textPrimary(context),
      side:const BorderSide(color:AminaTheme.teal700));
    if(!widget.eligible()||notice==null)return const Scaffold(body:Center(child:Text('RECETTE_REFUSEE')));
    return Scaffold(
      appBar:AppBar(title:Text(_tr('Habitudes locales D10','العادات المحلية D10','D10 local habits')),
        leading:BackButton(onPressed:()=>context.go('/settings'))),
      body:SafeArea(child:Center(child:ConstrainedBox(constraints:const BoxConstraints(maxWidth:600),
        child:ListView(padding:const EdgeInsets.all(16),children:[
          Text(_tr('Recette fictive • 3 jours • heure UTC','اختبار وهمي • ٣ أيام • UTC','Synthetic recipe • 3 days • UTC'),
            style:Theme.of(context).textTheme.titleSmall),
          const SizedBox(height:12),
          Semantics(liveRegion:true,child:Text(status,key:const Key('d10-hosted-status'))),
          const SizedBox(height:8),
          Text(notice,key:const Key('d10-hosted-notice')),
          if(_phase=='off')...[
            CheckboxListTile(key:const Key('d10-hosted-accept'),value:_checked,
              controlAffinity:ListTileControlAffinity.leading,
              title:Text(_tr('Je donne mon accord pour cette session','أوافق لهذه الجلسة','I agree for this session')),
              onChanged:(v)=>setState(()=>_checked=v??false)),
            OutlinedButton(key:const Key('d10-hosted-enable'),style:style,
              onPressed:_checked?()=>unawaited(_activate()):null,
              child:Text(_tr('Activer','تفعيل','Enable'))),
            OutlinedButton(key:const Key('d10-hosted-decline'),style:style,
              onPressed:()=>setState(()=>_checked=false),child:Text(_tr('Refuser','رفض','Decline'))),
          ],
          if(_phase=='on')...[
            const SizedBox(height:16),
            Text(_tr('Habitudes observées (données fictives)','عادات ملحوظة (بيانات وهمية)','Observed habits (synthetic data)'),
              key:const Key('d10-hosted-results'),style:Theme.of(context).textTheme.titleMedium),
            if(_patterns.isEmpty)Text(_tr('Pas assez de confirmations','تأكيدات غير كافية','Not enough confirmations'),
              key:const Key('d10-hosted-empty')),
            for(final p in _patterns)Card(key:Key('d10-hosted-pattern-${p.key}'),child:Padding(
              padding:const EdgeInsets.all(12),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
                Text(_label(p)),
                Text(_tr('${p.count} confirmations · ${p.distinctDays.length} jours','${p.count} تأكيدات · ${p.distinctDays.length} أيام','${p.count} confirmations · ${p.distinctDays.length} days')),
                OutlinedButton(key:Key('d10-hosted-hide-${p.key}'),style:style,
                  onPressed:()=>unawaited(_mutate('hide',motif:p.key)),child:Text(_tr('Masquer','إخفاء','Hide'))),
              ]))),
            OutlinedButton(key:const Key('d10-hosted-correct'),style:style,
              onPressed:_corrected||_deleted?null:()=>unawaited(_mutate('correct')),
              child:Text(_tr('Corriger le repas fictif à 13 h','تصحيح الوجبة الوهمية إلى 13:00','Correct fixture meal to 13:00'))),
            OutlinedButton(key:const Key('d10-hosted-delete'),style:style,
              onPressed:_deleted?null:()=>unawaited(_mutate('delete')),
              child:Text(_tr('Supprimer un enregistrement fictif','حذف تسجيل وهمي','Delete one fixture record'))),
          ],
          if(_phase=='on'||_phase=='stop-unconfirmed')
            OutlinedButton(key:const Key('d10-hosted-stop'),style:style,
              onPressed:()=>unawaited(_stop()),child:Text(_phase=='stop-unconfirmed'?
                _tr('Réessayer le retrait','إعادة محاولة السحب','Retry withdrawal'):
                _tr('Retirer mon accord','سحب الموافقة','Withdraw consent'))),
        ]),
      ))),
    );
  }
}
