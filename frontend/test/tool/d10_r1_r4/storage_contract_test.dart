import 'adapter.dart';
import 'reference.dart';
import 'storage_contract.dart';

int passed=0;
void check(String label,bool ok){
  if(!ok) throw StateError('FAIL: '+label);
  ++passed;
  print('PASS_STORAGE: '+label);
}
final now=DateTime.utc(2026,12,8,20);
const owner='fixture-A';
JournalFixture capture(String id,int day,{int rev=1,String who=owner,
    bool legacy=false,bool wrongProof=false,String? mealId,
    String quality='bad',int hour=8}){
  CaptureProof proof(Basis basis,int h,String event,{Sleep? sleep}){
    final stamp='2026-12-'+day.toString().padLeft(2,'0')+'T'+
        h.toString().padLeft(2,'0')+':00:00+01:00';
    return CaptureProof(who,id,wrongProof?rev-1:rev,basis,event,stamp,
        civilTime(stamp)!.utc,sleep:sleep);
  }
  return JournalFixture(who,id,rev,'manual',
    loggedAt:DateTime.utc(2026,12,day,hour-1),
    createdAt:DateTime.utc(2026,12,day,7),sleepQuality:quality,
    measurement:legacy?null:proof(Basis.measurementTime,hour,id),
    meal:legacy?null:proof(Basis.mealTime,13,mealId??'meal-'+id),
    sleep:legacy?null:proof(Basis.sleepDeclaration,10,'sleep-'+id,
        sleep:quality=='good'?Sleep.good:Sleep.bad));
}
List<Pattern> result(CaptureLedger ledger){
  final s=ledger.snapshot();
  return project(owner,now,adaptSnapshot(s,owner,s.revision)!);
}
void main(){
  final l=CaptureLedger(owner);
  check('empty revision zero',l.revision==0 && l.snapshot().rows.isEmpty);
  check('first atomic capture',l.save('op1',0,capture('a',1),now)==Mutation.applied);
  check('snapshot binds source and row revision',l.revision==1 &&
      l.snapshot().rows.single.revision==1);
  check('replay rejected without second write',l.save('op1',1,capture('b',2),now)==Mutation.replay &&
      l.revision==1 && l.snapshot().rows.length==1);
  check('stale source CAS',l.save('op2',0,capture('b',2),now)==Mutation.rejected);
  check('wrong owner rejected',l.save('op2',1,capture('b',2,who:'fixture-B'),now)==Mutation.rejected);
  check('skipped row revision rejected',l.save('op2',1,capture('b',2,rev:2),now)==Mutation.rejected);
  check('invalid explicit proof rejected',l.save('op2',1,capture('b',2,wrongProof:true),now)==Mutation.rejected);
  check('future explicit capture rejected',l.save('op2',1,capture('b',9),now)==Mutation.rejected);
  check('duplicate canonical meal event rejected',l.save('op2',1,capture('b',2,mealId:'meal-a'),now)==Mutation.rejected);
  final before=l.snapshot();
  check('interruption no partial write',l.save('op2',1,capture('b',2),now,interrupt:true)==Mutation.interrupted &&
      l.revision==1 && l.snapshot().rows.length==1);
  check('retry after interruption allowed',l.save('op2',1,capture('b',2),now)==Mutation.applied);
  check('old snapshot immutable',before.rows.length==1 && before.revision==1);
  check('third valid capture',l.save('op3',2,capture('c',3),now)==Mutation.applied &&
      result(l).length==3);
  check('old row revision cannot overwrite',l.save('op4',3,capture('a',1),now)==Mutation.rejected);
  check('fresh correction invalidates prior pattern',l.save('op4',3,capture('a',1,rev:2,hour:9),now)==Mutation.applied &&
      result(l).every((p)=>p.signal!=Signal.measurement));
  check('stale delete denied',l.remove('op5',4,'a',1)==Mutation.rejected);
  check('interrupted deletion retains source',l.remove('op5',4,'a',2,interrupt:true)==Mutation.interrupted &&
      l.revision==4 && l.snapshot().rows.length==3);
  check('atomic delete removes capture evidence',l.remove('op5',4,'a',2)==Mutation.applied &&
      l.snapshot().rows.length==2 && result(l).isEmpty);
  check('stale resurrection denied',l.save('op6',5,capture('a',1),now)==Mutation.rejected);
  check('new revision resurrection also denied',l.save('op6',5,capture('a',1,rev:4),now)==Mutation.rejected);
  check('delete replay denied',l.remove('op5',5,'b',1)==Mutation.replay);
  check('legacy accepted but no inferred evidence',l.save('op6',5,capture('legacy',4,legacy:true),now)==Mutation.applied &&
      adaptSnapshot(l.snapshot(),owner,6)!.every((o)=>!o.id.contains('legacy')));
  check('legacy reattestation explicit revision',l.save('op7',6,capture('legacy',4,rev:2),now)==Mutation.applied &&
      result(l).length==3);
  final h=SuppressionLedger(owner);
  check('no stored derived profile by default',h.hidden.isEmpty);
  check('other owner suppression denied',!h.change('fixture-B',0,0,'meal:13',hide:true));
  check('invalid motif key denied',!h.change(owner,0,0,'meal:24',hide:true));
  check('suppression interrupted unchanged',!h.change(owner,0,0,'meal:13',hide:true,interrupt:true) &&
      h.hidden.isEmpty && h.revision==0);
  check('explicit suppression recorded',h.change(owner,0,0,'meal:13',hide:true) &&
      h.hidden.contains('meal:13'));
  check('stale suppression revision denied',!h.change(owner,0,0,'sleep:bad',hide:true));
  check('explicit restore',h.change(owner,0,1,'meal:13',hide:false) && h.hidden.isEmpty);
  check('second hide',h.change(owner,0,2,'sleep:bad',hide:true));
  final primary=l.snapshot();
  check('withdraw interrupted not confirmed',!h.withdraw(owner,0,3,interrupt:true) &&
      h.generation==0 && h.hidden.contains('sleep:bad'));
  check('withdraw changes generation and clears metadata',h.withdraw(owner,0,3) &&
      h.generation==1 && h.hidden.isEmpty);
  check('old generation cannot change preferences',!h.change(owner,0,4,'sleep:bad',hide:true));
  check('old withdrawal not replayable',!h.withdraw(owner,0,3));
  check('withdraw primary unchanged',l.revision==primary.revision &&
      l.snapshot().rows.length==primary.rows.length && result(l).length==3);
  print('D10_STORAGE_SYNTHETIC_PASS '+passed.toString());
}
