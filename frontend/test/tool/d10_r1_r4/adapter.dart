// D10 synthetic connection rehearsal only. No production imports or data access.
import 'reference.dart';

final class CaptureProof {
  const CaptureProof(this.owner,this.recordId,this.revision,this.basis,
      this.eventId,this.civilStamp,this.instant,{this.sleep});
  final String owner,recordId,eventId,civilStamp;
  final int revision;
  final Basis basis;
  final DateTime instant;
  final Sleep? sleep;
}

// The nullable legacy fields are deliberately not authorization/provenance.
final class JournalFixture {
  const JournalFixture(this.owner,this.id,this.revision,this.source,{
    this.loggedAt,this.createdAt,this.sleepQuality,this.measurement,
    this.meal,this.sleep,
  });
  final String owner,id,source;
  final int revision;
  final DateTime? loggedAt,createdAt;
  final String? sleepQuality;
  final CaptureProof? measurement,meal,sleep;
}

final class Snapshot {
  Snapshot(this.owner,this.revision,Iterable<JournalFixture> rows)
      : rows=List.unmodifiable(rows);
  final String owner;
  final int revision;
  final List<JournalFixture> rows;
}

// Returns null for an invalid snapshot, empty for insufficient provenance.
// Neither a timestamp nor a non-null field proves explicit capture.
List<Observation>? adaptSnapshot(Snapshot snapshot,String owner,int revision){
  if(owner.trim().isEmpty || snapshot.owner!=owner ||
      snapshot.revision!=revision || revision<0 || snapshot.rows.length>1000){
    return null;
  }
  final ids=<String>{};
  for(final r in snapshot.rows){
    if(r.owner!=owner || r.id.trim().isEmpty || r.revision<0 ||
        !ids.add(r.id)) return null;
  }
  final out=<Observation>[];
  for(final r in snapshot.rows){
    final source=switch(r.source){
      'manual'=>Source.manual,'voice'=>Source.voice,_=>null,
    };
    if(source==null) continue;
    void add(CaptureProof? p,Basis basis,Signal signal){
      if(p==null || p.owner!=r.owner || p.recordId!=r.id ||
          p.revision!=r.revision || p.basis!=basis ||
          p.eventId.trim().isEmpty || !p.instant.isUtc) return;
      final parsed=civilTime(p.civilStamp);
      if(parsed==null || parsed.utc!=p.instant) return;
      if(signal==Signal.measurement){
        if(p.eventId!=r.id || r.loggedAt==null ||
            r.loggedAt!.toUtc()!=p.instant || p.sleep!=null) return;
      }else if(signal==Signal.meal){
        if(p.eventId==r.id || p.sleep!=null) return;
      }else{
        if(p.eventId==r.id || p.sleep==null ||
            p.sleep!.name!=r.sleepQuality) return;
      }
      out.add(Observation(owner,p.eventId,signal,basis,source,p.civilStamp,
          sleep:p.sleep));
    }
    add(r.measurement,Basis.measurementTime,Signal.measurement);
    add(r.meal,Basis.mealTime,Signal.meal);
    add(r.sleep,Basis.sleepDeclaration,Signal.sleep);
  }
  return List.unmodifiable(out);
}

// Synthetic permit fixture, NOT a production grant or attestation.
// Replaced (never restored) on ANY owner/admission/consent/source revision
// change. The actual implementation must use the existing owner-bound store,
// durable verification and commit lock, not a boolean or this class.
final class FixturePermit {
  const FixturePermit(this.owner,this.snapshotRevision,{
    required this.d1,required this.d3,required this.admitted,
    required this.explicitGrant,
  });
  final String owner;
  final int snapshotRevision;
  final bool d1,d3,admitted,explicitGrant;
  bool get allowed=>owner.trim().isNotEmpty && snapshotRevision>=0 &&
      d1 && d3 && admitted && explicitGrant;
}

// Test-only connection rehearsal; deliberately no real read/write port.
final class FixtureBridge {
  FixtureBridge(this.currentPermit,this.readFixture);
  final FixturePermit? Function() currentPermit;
  final Future<Snapshot> Function() readFixture;
  int _attempt=0;
  FixturePermit? _published;
  List<Pattern> _visible=const [];
  FixturePermit? _permit(){
    try{
      final p=currentPermit();
      return p!=null && p.allowed?p:null;
    }catch(_){return null;}
  }
  void invalidate(){
    ++_attempt;
    _published=null;
    _visible=const [];
  }
  List<Pattern> get visible{
    if(_published!=null && !identical(_published,_permit())) invalidate();
    return _visible;
  }
  bool _current(int attempt,FixturePermit permit)=>
      attempt==_attempt && identical(permit,_permit());
  Future<bool> refresh(DateTime now) async{
    invalidate();
    final attempt=_attempt,p=_permit();
    if(p==null || !now.isUtc) return false;
    try{
      if(!_current(attempt,p)) return false;
      final s=await readFixture();
      if(!_current(attempt,p)) return false;
      final rows=adaptSnapshot(s,p.owner,p.snapshotRevision);
      if(rows==null) return false;
      final result=project(p.owner,now,rows);
      if(!_current(attempt,p)) return false;
      // Synchronous fixture publication. Real publish must use
      // commitVerifiedHabits under durable owner revocation coordination.
      _visible=result;
      _published=p;
      return true;
    }catch(_){
      if(attempt==_attempt) invalidate();
      return false;
    }
  }
}
