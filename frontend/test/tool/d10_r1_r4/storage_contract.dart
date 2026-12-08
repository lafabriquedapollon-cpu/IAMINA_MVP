// D10 storage contract rehearsal. In-memory synthetic values only.
// No database, runtime authorization, actual durability, migration or sync.
import 'adapter.dart';
import 'reference.dart';

enum Mutation { applied, rejected, replay, interrupted }

final class CaptureLedger {
  CaptureLedger(this.owner);
  final String owner;
  int _revision=0;
  Map<String,JournalFixture> _rows={};
  Map<String,int> _deleted={};
  Set<String> _operations={};
  int get revision=>_revision;
  Snapshot snapshot()=>Snapshot(owner,_revision,_rows.values);

  bool _eligible(String op,int expected){
    return owner.trim().isNotEmpty && op.trim().isNotEmpty &&
        expected==_revision;
  }

  // Compare-and-swap transaction; reject replay instead of silently accepting
  // a changed payload under a previously consumed operation identity.
  Mutation save(String op,int expected,JournalFixture row,DateTime now,
      {bool interrupt=false}){
    if(_operations.contains(op)) return Mutation.replay;
    if(!_eligible(op,expected) || !now.isUtc || row.owner!=owner ||
        row.id.trim().isEmpty || _deleted.containsKey(row.id)){
      return Mutation.rejected;
    }
    final previous=_rows[row.id];
    if(row.revision!=(previous?.revision??0)+1) return Mutation.rejected;
    final proofs=[row.measurement,row.meal,row.sleep].whereType<CaptureProof>().toList();
    // Legacy/unknown capture is retained, but an explicitly supplied invalid
    // proof must reject the write, not quietly lose the attestation.
    final adapted=adaptSnapshot(Snapshot(owner,expected,[row]),owner,expected);
    if(adapted==null || adapted.length!=proofs.length ||
        proofs.any((p)=>p.instant.isAfter(now))) return Mutation.rejected;
    // One canonical capture anchor per owner/signal/event. Reuse explicit
    // meal episode linkage in a future adapter, never duplicate capture rows.
    final others=_rows.values.where((r)=>r.id!=row.id);
    final keys=<(Basis,String)>{};
    for(final r in others){
      for(final p in [r.measurement,r.meal,r.sleep].whereType<CaptureProof>()){
        keys.add((p.basis,p.eventId));
      }
    }
    if(proofs.any((p)=>!keys.add((p.basis,p.eventId)))) return Mutation.rejected;
    final next={..._rows,row.id:row};
    if(interrupt) return Mutation.interrupted;
    _rows=next;
    _operations={..._operations,op};
    ++_revision;
    return Mutation.applied;
  }

  Mutation remove(String op,int expected,String recordId,int rowRevision,
      {bool interrupt=false}){
    if(_operations.contains(op)) return Mutation.replay;
    if(!_eligible(op,expected) || _rows[recordId]?.revision!=rowRevision){
      return Mutation.rejected;
    }
    final next={..._rows}..remove(recordId);
    final tombstones={..._deleted,recordId:rowRevision+1};
    if(interrupt) return Mutation.interrupted;
    _rows=next;
    _deleted=tombstones;
    _operations={..._operations,op};
    ++_revision;
    return Mutation.applied;
  }
}

// Models ONLY the persistence contract for motif suppression and withdrawal.
// No authorization grant is issued here. External real store must validate
// owner, admission, generation and consent, then perform atomic mutation.
// Suppression is metadata, not a stored computed profile.
final class SuppressionLedger {
  SuppressionLedger(this.owner);
  final String owner;
  int _generation=0,_revision=0;
  Set<String> _hidden={};
  int get generation=>_generation;
  int get revision=>_revision;
  Set<String> get hidden=>Set.unmodifiable(_hidden);
  bool _current(String who,int generation,int revision)=>
      who==owner && owner.trim().isNotEmpty &&
      generation==_generation && revision==_revision;
  bool change(String who,int generation,int revision,String key,
      {required bool hide,bool interrupt=false}){
    if(!_current(who,generation,revision) || !validMotif(key)) return false;
    final next={..._hidden};
    if(hide){next.add(key);}else{next.remove(key);}
    if(interrupt) return false;
    _hidden=next;
    ++_revision;
    return true;
  }

  bool withdraw(String who,int generation,int revision,{bool interrupt=false}){
    if(!_current(who,generation,revision) || interrupt) return false;
    _hidden={};
    ++_generation;
    ++_revision;
    return true;
  }
}
bool validMotif(String key){
  if(key=='sleep:good' || key=='sleep:bad') return true;
  final match=RegExp(r'^(measurement|meal):([01][0-9]|2[0-3])$').firstMatch(key);
  return match!=null && match.end==key.length;
}
