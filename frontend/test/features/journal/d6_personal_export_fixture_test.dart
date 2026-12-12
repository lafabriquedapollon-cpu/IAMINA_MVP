import 'package:flutter_test/flutter_test.dart';
import '../../../tool/d6_personal_export_fixture.dart';

void main() {
  final now=DateTime.utc(2026,11,29,12,1);
  PersonalPreview preview(PersonalFixtureSession s,{PersonalFormat format=PersonalFormat.csv,int days=7}) =>
    s.preview(format:format,locale:'fr',days:days);
  PersonalConfirmation grant(PersonalFixtureSession s,PersonalPreview p) =>
    s.confirm(p,explicitlyConfirmed:true,nowUtc:now);
  test('real export hard disabled',()=>expect(PersonalFixtureSession.realPatientExportEnabled,isFalse));
  test('explicit confirmation required',(){
    final s=PersonalFixtureSession(FixtureOwner.alpha);final p=preview(s);
    expect(()=>s.confirm(p,explicitlyConfirmed:false,nowUtc:now),throwsStateError);
  });
  test('declining a replacement confirmation revokes the earlier grant',(){
    final s=PersonalFixtureSession(FixtureOwner.alpha);final p=preview(s);final g=grant(s,p);
    expect(()=>s.confirm(p,explicitlyConfirmed:false,nowUtc:now),throwsStateError);
    expect(()=>s.render(g,preview:p,nowUtc:now),throwsStateError);
  });
  test('single use for all formats',(){
    for(final format in PersonalFormat.values){
      final s=PersonalFixtureSession(FixtureOwner.alpha);final p=preview(s,format:format);final g=grant(s,p);
      expect(s.render(g,preview:p,nowUtc:now),isNotEmpty);
      expect(()=>s.render(g,preview:p,nowUtc:now),throwsStateError);
    }
  });
  test('expiry exact boundary and clock rollback',(){
    final s=PersonalFixtureSession(FixtureOwner.alpha);final p=preview(s);final g=grant(s,p);
    expect(()=>s.render(g,preview:p,nowUtc:now.add(const Duration(minutes:5))),throwsStateError);
    expect(()=>s.render(g,preview:p,nowUtc:now),throwsStateError);
    final q=preview(s);final h=grant(s,q);
    expect(()=>s.render(h,preview:q,nowUtc:now.subtract(const Duration(seconds:1))),throwsStateError);
  });
  test('A to B to A invalidates snapshot and grant',(){
    final s=PersonalFixtureSession(FixtureOwner.alpha);final p=preview(s);final g=grant(s,p);
    s.switchOwner(FixtureOwner.beta);final b=preview(s);
    expect(b.digest,isNot(p.digest));
    expect(()=>s.render(g,preview:b,nowUtc:now),throwsStateError);
    s.switchOwner(FixtureOwner.alpha);final a=preview(s);
    expect(a.digest,p.digest);
    expect(()=>s.render(g,preview:a,nowUtc:now),throwsStateError);
  });
  test('period or format change invalidates prior authorization',(){
    final s=PersonalFixtureSession(FixtureOwner.alpha);final p=preview(s);final g=grant(s,p);
    final next=preview(s,days:21,format:PersonalFormat.xlsx);
    expect(()=>s.render(g,preview:next,nowUtc:now),throwsStateError);
    expect(()=>s.render(g,preview:p,nowUtc:now),throwsStateError);
  });
  test('lock unlock and revoke invalidate',(){
    final s=PersonalFixtureSession(FixtureOwner.alpha);final p=preview(s);final g=grant(s,p);
    s.lock();expect(()=>preview(s),throwsStateError);s.unlock();
    expect(()=>s.render(g,preview:p,nowUtc:now),throwsStateError);
    final p2=preview(s);final g2=grant(s,p2);s.revoke();
    expect(()=>s.render(g2,preview:p2,nowUtc:now),throwsStateError);
  });
  test('independent session cannot use copied capability',(){
    final a=PersonalFixtureSession(FixtureOwner.alpha),b=PersonalFixtureSession(FixtureOwner.alpha);
    final p=preview(a),g=grant(a,p),q=preview(b);
    expect(()=>b.render(g,preview:q,nowUtc:now),throwsStateError);
    expect(()=>b.render(g,preview:p,nowUtc:now),throwsStateError);
  });
  test('only bounded fixture periods and locales',(){
    final s=PersonalFixtureSession(FixtureOwner.alpha);
    expect(()=>preview(s,days:365),throwsStateError);
    expect(()=>s.preview(format:PersonalFormat.pdf,locale:'xx',days:7),throwsStateError);
  });
  test('local time rejected',(){
    final s=PersonalFixtureSession(FixtureOwner.alpha);final p=preview(s);
    expect(()=>s.confirm(p,explicitlyConfirmed:true,nowUtc:DateTime(2026,11,29,12,1)),throwsStateError);
  });
}
