import 'reference.dart';
int passed=0;
void check(String name,bool ok){
  if(!ok) throw StateError('FAIL: '+name);
  ++passed;
  print('PASS: '+name);
}
final now=DateTime.utc(2026,12,8,20);
Observation row(int day,{String? id,String owner='fixture-A',
    Signal signal=Signal.measurement,Basis basis=Basis.measurementTime,
    Source source=Source.manual,String? stamp,Sleep? sleep})=>
    Observation(owner,id??'synthetic-'+day.toString(),signal,basis,source,
      stamp??'2026-12-'+day.toString().padLeft(2,'0')+'T08:30:00+01:00',sleep:sleep);
List<Observation> get measures=>[row(1),row(2),row(3)];
List<Observation> get meals=>[for(var i=1;i<=3;i++)
  row(i,signal:Signal.meal,basis:Basis.mealTime,
      stamp:'2026-12-0'+i.toString()+'T13:00:00+01:00')];
List<Observation> get sleeps=>[for(var i=1;i<=3;i++)
  row(i,signal:Signal.sleep,basis:Basis.sleepDeclaration,sleep:Sleep.bad)];
List<Pattern> run(Iterable<Observation> rows,{DateTime? at})=>
    project('fixture-A',at??now,rows);
void main(){
  check('R1 empty unknown',run([]).isEmpty);
  check('R1 insufficient',run(measures.take(2)).isEmpty);
  final m=run(measures).single;
  check('R1 hour bucket',m.key=='measurement:08');
  check('R1 provenance',m.count==3 && m.distinctDays.length==3);
  check('R1 duplicates',run([row(1),row(1),row(2)]).isEmpty);
  check('R1 one day insufficient',run([row(1),row(1,id:'b'),row(1,id:'c')]).isEmpty);
  check('R1 multiple days',run([row(1),row(1,id:'b'),row(2)]).single.count==3);
  check('R1 conflict',run([...measures,row(1,stamp:'2026-12-01T09:00:00+01:00')]).isEmpty);
  check('R1 forbidden sources',run([row(1,source:Source.demo),row(2,source:Source.cgm),row(3,source:Source.imported)]).isEmpty);
  check('R1 voice allowed',run([row(1,source:Source.voice),row(2),row(3)]).length==1);
  check('R1 mixed owner',run([...measures,row(4,owner:'fixture-B')]).isEmpty);
  check('R1 future',run([...measures,row(4,stamp:'2026-12-09T08:00:00Z')]).single.count==3);
  check('R1 expired',run([...measures,row(4,stamp:'2026-08-01T08:00:00Z')]).single.count==3);
  check('R1 missing offset',civilTime('2026-12-01T08:00:00')==null);
  check('R1 overflow date',civilTime('2026-02-30T08:00:00Z')==null);
  check('R1 invalid offset',civilTime('2026-12-01T08:00:00+14:01')==null);
  check('R1 unknown offset',civilTime('2026-12-01T08:00:00-00:00')==null);
  check('R1 local date retained',civilTime('2026-12-01T00:15:00+01:00')!.utc.day==30 &&
      civilTime('2026-12-01T00:15:00+01:00')!.day=='2026-12-01');
  check('R1 original wall clock',run([row(1,stamp:'2026-12-01T08:00:00Z'),row(2),row(3)]).single.bucket=='08');
  check('R1 now must UTC',run(measures,at:DateTime(2026,12,8)).isEmpty);
  check('R2 explicit meal only',run(meals).single.key=='meal:13');
  check('R2 no measurement fallback',run([for(var i=1;i<=3;i++)row(i,signal:Signal.meal)]).isEmpty);
  check('R2 independent signals',run([...measures,...meals]).length==2);
  check('R2 wrong basis rejected',run([for(var i=1;i<=3;i++)row(i,basis:Basis.mealTime)]).isEmpty);
  check('R3 explicit bad',run(sleeps).single.key=='sleep:bad');
  check('R3 missing not good',run([for(var i=1;i<=3;i++)row(i,signal:Signal.sleep,basis:Basis.sleepDeclaration)]).isEmpty);
  check('R3 explicit good',run([for(var i=1;i<=3;i++)row(i,signal:Signal.sleep,basis:Basis.sleepDeclaration,sleep:Sleep.good)]).single.key=='sleep:good');
  check('R3 same day not multiple declarations',run([...sleeps.take(2),row(1,id:'extra',signal:Signal.sleep,basis:Basis.sleepDeclaration,sleep:Sleep.bad)]).isEmpty);
  check('R3 conflicting day unknown',run([...sleeps,row(1,id:'conflict',signal:Signal.sleep,basis:Basis.sleepDeclaration,sleep:Sleep.good)]).isEmpty);
  final all=[...measures,...meals,...sleeps];
  check('all signals independent',run(all).length==3);
  check('deterministic order',run(all.reversed).map((p)=>p.key).join(',')==run(all).map((p)=>p.key).join(','));
  final guest=FixtureSession('fixture-A',admitted:false);
  check('R4 guest denied',guest.enable()==null && guest.visible.isEmpty);
  final a=FixtureSession('fixture-A',admitted:true);
  check('R4 default OFF',a.visible.isEmpty);
  final t=a.enable()!;
  check('R4 explicit grant',a.publish(t,now,all) && a.visible.length==3);
  check('R4 no repeat grant',a.enable()==null);
  final b=FixtureSession('fixture-B',admitted:true),bt=b.enable()!;
  check('R4 foreign ticket rejected',!b.publish(t,now,all));
  check('R4 mixed owner denied',!b.publish(bt,now,all) && b.visible.isEmpty);
  final t2=a.sourceChanged()!;
  check('R4 correction clears',a.visible.isEmpty);
  check('R4 stale work denied',!a.publish(t,now,all));
  check('R4 recompute corrected primary',a.publish(t2,now,[...measures.take(2),...meals,...sleeps]) &&
      a.visible.every((p)=>p.signal!=Signal.measurement));
  final t3=a.dismiss(t2,'meal:13')!;
  check('R4 dismiss only motif',a.visible.length==1 && all.length==9);
  check('R4 stale dismissal denied',!a.publish(t2,now,all));
  check('R4 suppression retained within grant',a.publish(t3,now,all) && a.visible.every((p)=>p.key!='meal:13'));
  a.revoke();
  check('R4 revoke derived state only',a.visible.isEmpty && all.length==9);
  check('R4 stale grant denied',!a.publish(t3,now,all));
  final t4=a.enable()!;
  check('R4 fresh grant',a.publish(t4,now,all) && a.visible.length==3);
  Iterable<Observation> duringRead() sync*{
    yield all.first;
    a.revoke();
    yield* all.skip(1);
  }
  check('R4 withdrawal during read',!a.publish(t4,now,duringRead()) && a.visible.isEmpty);
  final t5=a.enable()!;
  a.retire();
  check('R4 retire permanent',a.enable()==null && !a.publish(t5,now,all));
  final a2=FixtureSession('fixture-A',admitted:true);
  check('R4 A-B-A new OFF',a2.visible.isEmpty && !a2.publish(t5,now,all));
  print('D10_R1_R4_SYNTHETIC_PASS '+passed.toString());
}
