// Synthetic UI rehearsal only. No product route or patient-vault import.
import 'dart:async';

import 'package:amina/core/domain/d10_capture_candidate.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/data/drift/d10_capture_store.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:drift/native.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

const _scopeId = 900001;
final _at = DateTime.utc(2026,12,15,9,30);
Future<void> _seed(D10CaptureStore store) async {
  final c = D10CaptureCandidate.confirm(
    kind:D10CaptureKind.measurement, source:D10CaptureSource.manual,
    recordId:'fixture',eventId:'fixture',confirmed:true,
    year:2026,month:12,day:15,hour:10,minute:30,offsetMinutes:60,
    nowUtc:_at,authoritativeLoggedAt:_at)!;
  await store.insert(operation:'seed',id:'fixture',expected:0,
    measuredAt:_at,glucose:100,captures:[c]);
}

enum _Phase { off, busy, on, unavailable, stopUnconfirmed }

/// Deliberately lives in test/ and consumes only synthetic SQLite.
/// The read callback is a witness, not an implemented R1–R4 projection.
/// No persisted grant is trusted at mount or after changing admission.
class _ConsentFixturePanel extends StatefulWidget {
  const _ConsentFixturePanel({required this.store,required this.allowed,
    required this.locale,required this.onRead,super.key});
  final D10CaptureStore store;
  final ValueNotifier<bool> allowed;
  final String locale;
  final VoidCallback onRead;
  @override
  State<_ConsentFixturePanel> createState()=>_ConsentFixturePanelState();
}
class _ConsentFixturePanelState extends State<_ConsentFixturePanel> {
  late D10ConsentFixtureSession _session;
  _Phase _phase=_Phase.off;
  bool _checked=false;
  int _epoch=0;
  int? _count;
  bool _admitted=true;

  @override
  void initState(){
    super.initState();
    _session=D10ConsentFixtureSession(widget.store);
    _admitted=widget.allowed.value;
    widget.allowed.addListener(_admissionChanged);
  }
  void _admissionChanged(){
    if(!mounted)return;
    setState((){
      ++_epoch;
      _admitted=widget.allowed.value;
      _checked=false;
      _count=null;
      // A failed withdrawal must not become a fresh grant on lock/unlock.
      if (_session.withdrawalUnconfirmed || _phase==_Phase.stopUnconfirmed) {
        _phase=_Phase.stopUnconfirmed;
      } else if (_phase==_Phase.busy) {
        // This rehearsal cannot certify late durable operations across lock.
        // Remain unavailable rather than pretending the old work was retired.
        _phase=_Phase.unavailable;
      } else if (_phase!=_Phase.unavailable) {
        _phase=_Phase.off;
        _session=D10ConsentFixtureSession(widget.store);
      }
    });
  }
  bool _valid(int epoch,D10ConsentFixtureSession session)=>
    mounted&&_admitted&&_epoch==epoch&&identical(_session,session);
  String _tr(String fr,String en,String ar)=>switch(widget.locale){
    'ar'=>ar,'en'=>en,_=>fr,
  };
  Future<void> _enable() async {
    if(!_admitted||!_checked||_phase!=_Phase.off)return;
    final hash=D10ConsentFixtureSession.noticeHash(widget.locale);
    if(hash==null)return;
    final epoch=++_epoch, session=_session;
    setState((){_checked=false;_count=null;_phase=_Phase.busy;});
    try {
      final gen=await widget.store.generation();
      if(!_valid(epoch,session))return;
      await session.activateFixture(
        purpose:D10HabitsNoticeCandidate.purpose,
        version:D10HabitsNoticeCandidate.version,
        locale:widget.locale,hash:hash,explicitGesture:true,
        expectedGeneration:gen);
      if(!_valid(epoch,session))return;
      final result=await widget.store.db.transaction<int?>(() async {
        final ticket=await session.ticketFixture();
        if(ticket==null||!_valid(epoch,session))return null;
        widget.onRead();
        final anchors=await widget.store.anchors('fixture');
        if(!await session.validateFixture(ticket)||!_valid(epoch,session))return null;
        return anchors.length;
      });
      if(!_valid(epoch,session))return;
      setState((){_count=result;_phase=result==null?_Phase.unavailable:_Phase.on;});
    }catch(_){
      if(_valid(epoch,session))setState((){_count=null;_phase=_Phase.unavailable;});
    }
  }
  Future<void> _stop() async {
    if(!_admitted||!{_Phase.on,_Phase.stopUnconfirmed}.contains(_phase))return;
    final epoch=++_epoch,session=_session;
    setState((){_count=null;_checked=false;_phase=_Phase.busy;});
    try{
      await session.withdrawFixture();
      if(_valid(epoch,session))setState(()=>_phase=_Phase.off);
    }catch(_){
      if(_valid(epoch,session))setState(()=>_phase=_Phase.stopUnconfirmed);
    }
  }
  @override
  void dispose(){
    ++_epoch;
    widget.allowed.removeListener(_admissionChanged);
    super.dispose();
  }
  @override
  Widget build(BuildContext context){
    if(!_admitted)return const SizedBox.shrink();
    final notice=D10HabitsNoticeCandidate.textFor(widget.locale);
    if(notice==null)return const SizedBox.shrink();
    final off=_phase==_Phase.off;
    final status=switch(_phase){
      _Phase.off=>_tr('Désactivées','Off','متوقفة'),
      _Phase.busy=>_tr('Vérification…','Checking…','جارٍ التحقق…'),
      _Phase.on=>_tr('Activées','On','مفعّلة'),
      _Phase.stopUnconfirmed=>_tr('Arrêt non confirmé','Stop not confirmed','الإيقاف غير مؤكد'),
      _Phase.unavailable=>_tr('Indisponible','Unavailable','غير متاح'),
    };
    final style=OutlinedButton.styleFrom(
      minimumSize:const Size(48,48),
      foregroundColor:AminaTheme.textPrimary(context),
      side:BorderSide(color:AminaTheme.teal700),
      tapTargetSize:MaterialTapTargetSize.padded,
    );
    return Card(
      key:const Key('d10-fixture-panel'),
      child:Padding(
        padding:const EdgeInsets.all(16),
        child:Column(
          crossAxisAlignment:CrossAxisAlignment.stretch,
          children:[
            Text(_tr('Prototype synthétique — habitudes locales',
              'Synthetic prototype — local habits','نموذج اختباري — العادات المحلية')),
            const SizedBox(height:8),
            Semantics(liveRegion:true,child:Text(status,key:const Key('d10-status'))),
            const SizedBox(height:12),
            Text(notice,key:const Key('d10-notice')),
            if(off)...[
              CheckboxListTile(
                key:const Key('d10-accept'),value:_checked,
                contentPadding:EdgeInsets.zero,
                title:Text(_tr('Je donne mon accord pour cette session',
                  'I agree for this session','أوافق لهذه الجلسة')),
                controlAffinity:ListTileControlAffinity.leading,
                onChanged:(v)=>setState(()=>_checked=v??false),
              ),
              OutlinedButton(
                key:const Key('d10-enable'),style:style,
                onPressed:_checked?()=>unawaited(_enable()):null,
                child:Text(_tr('Activer','Enable','تفعيل')),
              ),
              OutlinedButton(
                key:const Key('d10-decline'),style:style,
                onPressed:()=>setState(()=>_checked=false),
                child:Text(_tr('Refuser','Decline','رفض')),
              ),
            ],
            if(_phase==_Phase.on&&_count!=null)
              Text(_tr('Preuve synthétique : $_count capture',
                'Synthetic witness: $_count capture','دليل اختباري: $_count تسجيل'),
                key:const Key('d10-fixture-witness')),
            if(_phase==_Phase.on||_phase==_Phase.stopUnconfirmed)
              OutlinedButton(
                key:const Key('d10-stop'),style:style,
                onPressed:()=>unawaited(_stop()),
                child:Text(_phase==_Phase.stopUnconfirmed
                  ?_tr('Réessayer le retrait','Retry withdrawal','إعادة محاولة السحب')
                  :_tr('Retirer mon accord','Withdraw consent','سحب الموافقة')),
              ),
          ],
        ),
      ),
    );
  }
}

Finder _key(String value)=>find.byKey(Key(value));
Widget _host(D10CaptureStore store,ValueNotifier<bool> allowed,String locale,
    VoidCallback read,{Key? panelKey,bool large=false})=>MaterialApp(
  locale:Locale(locale),theme:AminaTheme.light,
  localizationsDelegates:AppLocalizations.localizationsDelegates,
  supportedLocales:AppLocalizations.supportedLocales,
  builder:(context,child)=>MediaQuery(
    data:MediaQuery.of(context).copyWith(textScaler:TextScaler.linear(large?2:1)),
    child:child!),
  home:Scaffold(body:SingleChildScrollView(
    padding:const EdgeInsets.all(16),
    child:_ConsentFixturePanel(key:panelKey,store:store,allowed:allowed,
      locale:locale,onRead:read),
  )),
);
Future<void> _tap(WidgetTester t,String key)async{
  await t.ensureVisible(_key(key));await t.tap(_key(key));await t.pumpAndSettle();
}
void main(){
  for(final lang in ['fr','en','ar']){
    testWidgets('explicit consent, decline, withdrawal and fresh unlock: $lang',(t)async{
      t.view.physicalSize=const Size(390,844);t.view.devicePixelRatio=1;
      addTearDown(t.view.resetPhysicalSize);addTearDown(t.view.resetDevicePixelRatio);
      final db=D10SyntheticV13(NativeDatabase.memory(),PatientVaultScope.nativeDjango(_scopeId));
      final store=D10CaptureStore(db);final allowed=ValueNotifier(true);
      addTearDown(()async{allowed.dispose();await db.close();});
      await _seed(store);
      int reads=0;
      await t.pumpWidget(_host(store,allowed,lang,()=>reads++));await t.pumpAndSettle();
      expect(t.widget<Text>(_key('d10-notice')).data,D10HabitsNoticeCandidate.textFor(lang));
      expect(t.widget<OutlinedButton>(_key('d10-enable')).onPressed,isNull);
      expect(_key('d10-fixture-witness'),findsNothing);expect(reads,0);
      await _tap(t,'d10-accept');
      await _tap(t,'d10-decline');
      expect(t.widget<OutlinedButton>(_key('d10-enable')).onPressed,isNull);expect(reads,0);
      await _tap(t,'d10-accept');await _tap(t,'d10-enable');
      expect(_key('d10-fixture-witness'),findsOneWidget);expect(reads,1);
      expect(t.getSize(_key('d10-stop')).height,greaterThanOrEqualTo(48));
      await _tap(t,'d10-stop');
      expect(_key('d10-fixture-witness'),findsNothing);
      expect(await db.customSelect('SELECT * FROM d10_consent_fixture_v1').get(),isEmpty);
      expect(await db.countLogs(),1);
      await _tap(t,'d10-accept');await _tap(t,'d10-enable');
      expect(_key('d10-fixture-witness'),findsOneWidget);
      allowed.value=false;await t.pumpAndSettle();
      expect(_key('d10-fixture-panel'),findsNothing);
      allowed.value=true;await t.pumpAndSettle();
      expect(_key('d10-fixture-witness'),findsNothing);expect(reads,2);
      expect(t.widget<OutlinedButton>(_key('d10-enable')).onPressed,isNull);
      expect(t.takeException(),isNull);
      await t.pumpWidget(const SizedBox.shrink());
    });
  }
  testWidgets('failed stop hides witness and offers only retry',(t)async{
    final db=D10SyntheticV13(NativeDatabase.memory(),PatientVaultScope.nativeDjango(_scopeId));
    final store=D10CaptureStore(db);final allowed=ValueNotifier(true);
    addTearDown(()async{allowed.dispose();await db.close();});
    await _seed(store);
    await t.pumpWidget(_host(store,allowed,'fr',(){}));await t.pumpAndSettle();
    await _tap(t,'d10-accept');await _tap(t,'d10-enable');
    expect(_key('d10-fixture-witness'),findsOneWidget);
    await db.customStatement("CREATE TRIGGER fixture_stop_failure BEFORE UPDATE OF generation ON d10_capture_state_v1 BEGIN SELECT RAISE(ABORT,'fixture'); END");
    await _tap(t,'d10-stop');
    expect(_key('d10-fixture-witness'),findsNothing);
    expect(_key('d10-enable'),findsNothing);
    expect(t.widget<Text>(_key('d10-status')).data,'Arrêt non confirmé');
    allowed.value=false;await t.pumpAndSettle();
    expect(_key('d10-fixture-panel'),findsNothing);
    allowed.value=true;await t.pumpAndSettle();
    expect(_key('d10-enable'),findsNothing);
    expect(t.widget<Text>(_key('d10-status')).data,'Arrêt non confirmé');
    await db.customStatement('DROP TRIGGER fixture_stop_failure');
    await _tap(t,'d10-stop');
    expect(t.widget<OutlinedButton>(_key('d10-enable')).onPressed,isNull);
    expect(await store.generation(),1);
    expect(await db.customSelect('SELECT * FROM d10_consent_fixture_v1').get(),isEmpty);
    await t.pumpWidget(const SizedBox.shrink());
  });
  for(final size in [const Size(390,844),const Size(768,1024),const Size(1280,900)]){
    for(final lang in ['fr','ar']){
      testWidgets('large text consent layout $lang $size',(t)async{
        t.view.physicalSize=size;t.view.devicePixelRatio=1;
        addTearDown(t.view.resetPhysicalSize);addTearDown(t.view.resetDevicePixelRatio);
        final db=D10SyntheticV13(NativeDatabase.memory(),PatientVaultScope.nativeDjango(_scopeId));
        final allowed=ValueNotifier(true);
        addTearDown(()async{allowed.dispose();await db.close();});
        await t.pumpWidget(_host(D10CaptureStore(db),allowed,lang,(){fail('Unexpected read');},large:true));
        await t.pumpAndSettle();
        expect(Directionality.of(t.element(_key('d10-notice'))),lang=='ar'?TextDirection.rtl:TextDirection.ltr);
        await t.ensureVisible(_key('d10-accept'));await t.pumpAndSettle();
        expect(t.getSize(_key('d10-accept')).height,greaterThanOrEqualTo(48));
        await t.ensureVisible(_key('d10-enable'));await t.pumpAndSettle();
        expect(t.getSize(_key('d10-enable')).height,greaterThanOrEqualTo(48));
        expect(t.takeException(),isNull);
        await t.pumpWidget(const SizedBox.shrink());
      });
    }
  }
}
