// Isolated D10 reference. Not a runtime authorization API.
enum Signal { measurement, meal, sleep }
enum Basis { measurementTime, mealTime, sleepDeclaration }
enum Source { manual, voice, demo, cgm, imported }
enum Sleep { good, bad }

final class Observation {
  const Observation(this.owner,this.id,this.signal,this.basis,this.source,
      this.stamp,{this.sleep});
  final String owner,id,stamp;
  final Signal signal;
  final Basis basis;
  final Source source;
  final Sleep? sleep;
}

final class CivilTime {
  const CivilTime(this.utc,this.day,this.hour);
  final DateTime utc;
  final String day;
  final int hour;
}

// Strict civil timestamp plus original attested offset. No fallback.
CivilTime? civilTime(String value) {
  final m=RegExp(r'^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(Z|[+-]\d{2}:\d{2})$').firstMatch(value);
  if(m==null || m.end!=value.length) return null;
  int n(int i)=>int.parse(m.group(i)!);
  final y=n(1),mo=n(2),d=n(3),h=n(4),mi=n(5),s=n(6);
  if(y<1 || h>23 || mi>59 || s>59) return null;
  final t=DateTime.utc(y,mo,d,h,mi,s);
  if(t.year!=y || t.month!=mo || t.day!=d) return null;
  final z=m.group(7)!;
  var offset=0;
  if(z!='Z'){
    final zh=int.parse(z.substring(1,3)),zm=int.parse(z.substring(4,6));
    if(zh>14 || zm>59 || (zh==14 && zm!=0) || z=='-00:00') return null;
    offset=(zh*60+zm)*(z.startsWith('-')?-1:1);
  }
  return CivilTime(t.subtract(Duration(minutes:offset)),value.substring(0,10),h);
}

final class Pattern {
  Pattern(this.signal,this.bucket,Iterable<String> ids,Iterable<String> days)
      : evidenceIds=List.unmodifiable(ids.toList()..sort()),
        distinctDays=Set.unmodifiable(days);
  final Signal signal;
  final String bucket;
  final List<String> evidenceIds;
  final Set<String> distinctDays;
  String get key=>signal.name+':'+bucket;
  int get count=>evidenceIds.length;
}

List<Pattern> project(String owner,DateTime now,Iterable<Observation> rows){
  if(owner.trim().isEmpty || !now.isUtc) return const [];
  final input=rows.toList(growable:false);
  if(input.any((r)=>r.owner!=owner)) return const [];
  final unique=<(Signal,String),Observation>{};
  final conflicts=<(Signal,String)>{};
  for(final r in input){
    if(r.id.trim().isEmpty) continue;
    final k=(r.signal,r.id),old=unique[k];
    if(old!=null && (old.basis!=r.basis || old.source!=r.source ||
        old.stamp!=r.stamp || old.sleep!=r.sleep)) conflicts.add(k);
    unique[k]=r;
  }
  final groups=<(Signal,String),List<(Observation,CivilTime)>>{};
  final sleepDays=<String,List<(Observation,CivilTime)>>{};
  final cutoff=now.subtract(const Duration(days:90));
  for(final e in unique.entries){
    if(conflicts.contains(e.key)) continue;
    final r=e.value;
    if(r.source!=Source.manual && r.source!=Source.voice) continue;
    final basis=switch(r.signal){
      Signal.measurement=>Basis.measurementTime,
      Signal.meal=>Basis.mealTime,
      Signal.sleep=>Basis.sleepDeclaration,
    };
    if(r.basis!=basis || (r.signal==Signal.sleep?r.sleep==null:r.sleep!=null)) continue;
    final t=civilTime(r.stamp);
    if(t==null || t.utc.isBefore(cutoff) || t.utc.isAfter(now)) continue;
    if(r.signal==Signal.sleep){
      (sleepDays[t.day]??=[]).add((r,t));
    }else{
      (groups[(r.signal,t.hour.toString().padLeft(2,'0'))]??=[]).add((r,t));
    }
  }
  // Sleep declaration date, not a claimed bedtime or distinct night.
  for(final day in sleepDays.values){
    if(day.map((e)=>e.$1.sleep).toSet().length!=1) continue;
    day.sort((a,b)=>a.$1.id.compareTo(b.$1.id));
    final e=day.first;
    (groups[(Signal.sleep,e.$1.sleep!.name)]??=[]).add(e);
  }
  final patterns=<Pattern>[];
  for(final e in groups.entries){
    final days=e.value.map((v)=>v.$2.day).toSet();
    if(e.value.length<3 || days.length<2) continue;
    patterns.add(Pattern(e.key.$1,e.key.$2,e.value.map((v)=>v.$1.id),days));
  }
  patterns.sort((a,b)=>a.key.compareTo(b.key));
  return List.unmodifiable(patterns);
}

// Fixture lifecycle ONLY. Never replace real PatientMealSession/store.
final class Ticket {
  Ticket._(this.session,this.revision);
  final FixtureSession session;
  final int revision;
}
final class FixtureSession {
  FixtureSession(this.owner,{required this.admitted});
  final String owner;
  final bool admitted;
  bool _retired=false,_on=false;
  int _revision=0;
  final _dismissed=<String>{};
  List<Pattern> _visible=const [];
  List<Pattern> get visible=>_on && !_retired?_visible:const [];
  Ticket? enable(){
    if(!admitted || _retired || _on || owner.trim().isEmpty) return null;
    _on=true;
    return Ticket._(this,++_revision);
  }
  bool _valid(Ticket t)=>admitted && _on && !_retired &&
      identical(t.session,this) && t.revision==_revision;
  bool publish(Ticket t,DateTime now,Iterable<Observation> rows){
    if(!_valid(t)) return false;
    final snapshot=rows.toList(growable:false);
    if(!_valid(t)) return false;
    if(snapshot.any((r)=>r.owner!=owner) || !now.isUtc){
      revoke();
      return false;
    }
    final result=project(owner,now,snapshot);
    if(!_valid(t)) return false;
    _visible=List.unmodifiable(result.where((p)=>!_dismissed.contains(p.key)));
    return true;
  }
  Ticket? sourceChanged(){
    if(!_on || _retired) return null;
    _visible=const [];
    return Ticket._(this,++_revision);
  }
  Ticket? dismiss(Ticket t,String key){
    if(!_valid(t) || !_visible.any((p)=>p.key==key)) return null;
    _dismissed.add(key);
    _visible=List.unmodifiable(_visible.where((p)=>p.key!=key));
    return Ticket._(this,++_revision);
  }
  void revoke(){
    _on=false;
    ++_revision;
    _visible=const [];
    _dismissed.clear();
  }
  void retire(){revoke();_retired=true;}
}
