import 'dart:async';
import 'reference.dart';
import 'adapter.dart';

int passed=0;
void check(String name,bool ok){
  if(!ok) throw StateError('FAIL: '+name);
  ++passed;
  print('PASS_ADAPTER: '+name);
}
final now=DateTime.utc(2026,12,8,20);
final owner='fixture-A';
CaptureProof proof(int day,Basis basis,{String? id,String? eventId,
    String who='fixture-A',int rev=1,String? stamp,DateTime? instant,Sleep? sleep}){
  final hour=basis==Basis.mealTime?'13':basis==Basis.sleepDeclaration?'10':'08';
  final civil=stamp??'2026-12-'+day.toString().padLeft(2,'0')+'T'+hour+':00:00+01:00';
  return CaptureProof(who,id??'row-'+day.toString(),rev,basis,
      eventId??(basis==Basis.measurementTime?'row-':basis.name+'-')+day.toString(),
      civil,instant??civilTime(civil)!.utc,sleep:sleep);
}
JournalFixture row(int day,{String who='fixture-A',String source='manual',
    int rev=1,bool legacy=false,CaptureProof? measurement,CaptureProof? meal,
    CaptureProof? sleep,String? quality='bad',bool noLogged=false}){
  return JournalFixture(who,'row-'+day.toString(),rev,source,
    loggedAt:noLogged?null:DateTime.utc(2026,12,day,7),
    createdAt:DateTime.utc(2026,12,day,7),sleepQuality:quality,
    measurement:legacy?null:measurement??proof(day,Basis.measurementTime),
    meal:legacy?null:meal??proof(day,Basis.mealTime),
    sleep:legacy?null:sleep??proof(day,Basis.sleepDeclaration,sleep:Sleep.bad));
}
List<JournalFixture> get rows=>[row(1),row(2),row(3)];
List<Observation>? adapt(List<JournalFixture> input)=>adaptSnapshot(Snapshot(owner,1,input),owner,1);
List<Pattern> patterns(List<JournalFixture> input)=>project(owner,now,adapt(input)!);
FixturePermit permit({bool d1=true,bool d3=true,bool admitted=true,
    bool grant=true,String who='fixture-A',int rev=1})=>
    FixturePermit(who,rev,d1:d1,d3:d3,admitted:admitted,explicitGrant:grant);

Future<void> main() async{
  check('all explicit captures',adapt(rows)!.length==9 && patterns(rows).length==3);
  check('legacy fields do not attest',adapt([row(1,legacy:true)] )!.isEmpty);
  check('no measurement createdAt fallback',adapt([row(1,noLogged:true)])!
      .every((o)=>o.signal!=Signal.measurement));
  check('wrong capture owner denied',adapt([row(1,measurement:proof(1,Basis.measurementTime,who:'fixture-B'))])!
      .every((o)=>o.signal!=Signal.measurement));
  check('wrong row id denied',adapt([row(1,measurement:proof(1,Basis.measurementTime,id:'row-2'))])!
      .every((o)=>o.signal!=Signal.measurement));
  check('stale capture after edit',adapt([row(1,rev:2)])!.isEmpty);
  check('measurement event identity pinned',adapt([row(1,measurement:proof(1,Basis.measurementTime,eventId:'other'))])!
      .every((o)=>o.signal!=Signal.measurement));
  check('wrong original instant denied',adapt([row(1,measurement:proof(1,Basis.measurementTime,instant:DateTime.utc(2026,12,1,8)))])!
      .every((o)=>o.signal!=Signal.measurement));
  check('ambiguous civil stamp denied',adapt([row(1,measurement:proof(1,Basis.measurementTime,
      stamp:'2026-12-01T08:00:00',instant:DateTime.utc(2026,12,1,7)))])!
      .every((o)=>o.signal!=Signal.measurement));
  check('measurement proof cannot feed meal',adapt([row(1,meal:proof(1,Basis.measurementTime))])!
      .every((o)=>o.signal!=Signal.meal));
  check('meal identity distinct from measurement',adapt([row(1,meal:proof(1,Basis.mealTime,eventId:'row-1'))])!
      .every((o)=>o.signal!=Signal.meal));
  check('explicit meal hour not measurement',patterns(rows).any((p)=>p.key=='meal:13'));
  check('same meal event deduplicated',patterns([
    row(1,meal:proof(1,Basis.mealTime,eventId:'meal-shared')),
    row(2,meal:proof(2,Basis.mealTime,eventId:'meal-shared',
        stamp:'2026-12-01T13:00:00+01:00')),row(3)
  ]).every((p)=>p.signal!=Signal.meal));
  check('contradictory shared meal excluded',patterns([
    row(1,meal:proof(1,Basis.mealTime,eventId:'meal-shared')),
    row(2,meal:proof(2,Basis.mealTime,eventId:'meal-shared')),row(3)
  ]).every((p)=>p.signal!=Signal.meal));
  check('missing sleep not good',adapt([row(1,quality:null)])!
      .every((o)=>o.signal!=Signal.sleep));
  check('sleep proof must match declaration',adapt([row(1,quality:'good')])!
      .every((o)=>o.signal!=Signal.sleep));
  check('explicit good sleep accepted',adapt([row(1,quality:'good',
      sleep:proof(1,Basis.sleepDeclaration,sleep:Sleep.good))])!
      .any((o)=>o.signal==Signal.sleep && o.sleep==Sleep.good));
  check('sleep timestamp distinct',adapt([row(1)])!.firstWhere((o)=>o.signal==Signal.sleep).stamp.contains('T10:'));
  check('unapproved sources excluded',adapt([row(1,source:'demo'),row(2,source:'cgm'),row(3,source:'import')])!.isEmpty);
  check('voice accepted',adapt([row(1,source:'voice')])!.length==3);
  check('mixed owner invalid snapshot',adapt([row(1),row(2,who:'fixture-B')])==null);
  check('duplicate record invalid snapshot',adapt([row(1),row(1)])==null);
  check('wrong snapshot revision denied',adaptSnapshot(Snapshot(owner,2,rows),owner,1)==null);
  check('snapshot bound fail closed',adapt(List.generate(1001,(_)=>row(1)))==null);
  FixturePermit? p;
  var reads=0;
  Future<Snapshot> reader() async {++reads;return Snapshot(owner,1,rows);}
  final bridge=FixtureBridge(()=>p,reader);
  check('missing permit zero reads',!await bridge.refresh(now) && reads==0);
  p=permit(d1:false);
  check('D1 missing zero reads',!await bridge.refresh(now) && reads==0);
  p=permit(d3:false);
  check('D3 missing zero reads',!await bridge.refresh(now) && reads==0);
  p=permit(admitted:false);
  check('unadmitted zero reads',!await bridge.refresh(now) && reads==0);
  p=permit(grant:false);
  check('OFF zero reads',!await bridge.refresh(now) && reads==0);
  p=permit();
  check('valid synthetic grant reads and publishes',await bridge.refresh(now) &&
      reads==1 && bridge.visible.length==3);
  p=permit(grant:false);
  check('withdrawal hides prior result',bridge.visible.isEmpty);
  p=permit();
  check('new grant does not restore old result',bridge.visible.isEmpty);
  final pending=Completer<Snapshot>();
  final race=FixtureBridge(()=>p,()=>pending.future);
  final work=race.refresh(now);
  p=permit(grant:false);
  pending.complete(Snapshot(owner,1,rows));
  check('withdrawal during read denies publication',!await work && race.visible.isEmpty);
  p=permit();
  final pending2=Completer<Snapshot>();
  final changed=FixtureBridge(()=>p,()=>pending2.future);
  final work2=changed.refresh(now);
  p=permit(rev:2);
  pending2.complete(Snapshot(owner,1,rows));
  check('source revision changed during read denied',!await work2 && changed.visible.isEmpty);
  p=permit(who:'fixture-B');
  check('owner mismatch denied',!await bridge.refresh(now) && bridge.visible.isEmpty);
  p=permit();
  final failed=FixtureBridge(()=>p,() async=>throw StateError('synthetic read failure'));
  check('read failure denied',!await failed.refresh(now) && failed.visible.isEmpty);
  final gateError=FixtureBridge(()=>throw StateError('fixture gate failure'),reader);
  final before=reads;
  check('gate error zero reads',!await gateError.refresh(now) && reads==before);
  final first=Completer<Snapshot>(),second=Completer<Snapshot>();
  var call=0;
  final concurrent=FixtureBridge(()=>p,()=>++call==1?first.future:second.future);
  final a=concurrent.refresh(now),b=concurrent.refresh(now);
  second.complete(Snapshot(owner,1,rows));
  check('newest refresh commits',await b && concurrent.visible.length==3);
  first.complete(Snapshot(owner,1,[row(1)]));
  check('late older refresh cannot replace',!await a && concurrent.visible.length==3);
  concurrent.invalidate();
  check('explicit invalidation clears',concurrent.visible.isEmpty);
  check('primary fixture unchanged',rows.length==3 && rows.every((r)=>r.sleepQuality=='bad'));
  print('D10_ADAPTER_SYNTHETIC_PASS '+passed.toString());
}
