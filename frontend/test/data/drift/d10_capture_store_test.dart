import 'dart:io';
import 'package:amina/core/domain/d10_capture_candidate.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/d10_capture_store.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:drift/native.dart';
import 'package:flutter_test/flutter_test.dart';

final at = DateTime.utc(2026,12,15,9,30);
final a = PatientVaultScope.nativeDjango(900001);
final b = PatientVaultScope.nativeDjango(900002);
D10CaptureCandidate measurement(String id) => D10CaptureCandidate.confirm(
  kind: D10CaptureKind.measurement, source: D10CaptureSource.manual,
  recordId:id,eventId:id,confirmed:true,year:2026,month:12,day:15,
  hour:10,minute:30,offsetMinutes:60,nowUtc:at,authoritativeLoggedAt:at)!;
D10CaptureCandidate meal(String id) => D10CaptureCandidate.confirm(
  kind:D10CaptureKind.meal,source:D10CaptureSource.manual,
  recordId:id,eventId:'meal-1',confirmed:true,year:2026,month:12,day:15,
  hour:9,minute:0,offsetMinutes:60,nowUtc:at)!;
Future<void> save(D10CaptureStore store,{String id='r1',String op='op1',int rev=0,double glucose=100}) =>
  store.insert(operation:op,id:id,expected:rev,measuredAt:at,glucose:glucose,
    captures:[measurement(id),meal(id)]);

Future<void> activate(D10ConsentFixtureSession session,{int gen=0,
    String locale='fr',bool gesture=true,String? hash,String? purpose}) =>
  session.activateFixture(purpose:purpose??D10HabitsNoticeCandidate.purpose,
    version:D10HabitsNoticeCandidate.version,locale:locale,
    hash:hash??D10ConsentFixtureSession.noticeHash(locale)??'invalid',
    explicitGesture:gesture,expectedGeneration:gen);

void main(){
  late D10SyntheticV13 db;
  late D10CaptureStore store;
  setUp(() {db=D10SyntheticV13(NativeDatabase.memory(),a);store=D10CaptureStore(db);});
  tearDown(() async => db.close());
  test('v12 file migration preserves journal and does not backfill; restart binds owner',() async {
    final dir=await Directory.systemTemp.createTemp('d10-synthetic-');
    final file=File('${dir.path}/fixture.sqlite');
    try {
      final v12=AppDatabase.testPatientVault(NativeDatabase(file),a);
      await v12.into(v12.logEntries).insert(LogEntriesCompanion.insert(
        clientUuid:'legacy',createdAt:at,bloodSugar:100));
      await v12.close();
      var v13=D10SyntheticV13(NativeDatabase(file),a);
      try {
        final port=D10CaptureStore(v13);
        expect(await port.anchors('legacy'),isEmpty);
        expect(await v13.select(v13.logEntries).get(),hasLength(1));
        expect((await v13.customSelect('PRAGMA user_version').getSingle()).read<int>('user_version'),13);
        await save(port);
      } finally {await v13.close();}
      v13=D10SyntheticV13(NativeDatabase(file),a);
      try {expect(await D10CaptureStore(v13).anchors('r1'),hasLength(2));}
      finally {await v13.close();}
      final wrong=D10SyntheticV13(NativeDatabase(file),b);
      try {await expectLater(D10CaptureStore(wrong).revision(),throwsA(anything));}
      finally {await wrong.close();}
    } finally {await dir.delete(recursive:true);}
  });
  test('atomic new row and independent anchors; no pending sync',() async {
    await save(store);
    expect(await store.anchors('r1'),hasLength(2));
    expect(await db.getPendingLogs(),isEmpty);
    expect(await store.revision(),1);
  });
  test('sleep good explicitly stored, no default for missing sleep',() async {
    final sleep=D10CaptureCandidate.confirm(
      kind:D10CaptureKind.sleepDeclaration,source:D10CaptureSource.manual,
      recordId:'r1',eventId:'sleep-1',confirmed:true,year:2026,month:12,day:15,
      hour:9,minute:0,offsetMinutes:60,nowUtc:at,sleepQuality:D10SleepQuality.good)!;
    await store.insert(operation:'op1',id:'r1',expected:0,measuredAt:at,
      glucose:100,captures:[sleep]);
    expect((await db.select(db.logEntries).getSingle()).sleepQuality,'good');
    expect((await store.anchors('r1')).single['sleep_quality'],'good');
    await store.insert(operation:'op2',id:'r2',expected:1,measuredAt:at,
      glucose:100,captures:[]);
    expect((await db.select(db.logEntries).get()).singleWhere((r)=>r.clientUuid=='r2').sleepQuality,isNull);
  });
  test('same operation exact retry idempotent, altered payload rejected',() async {
    await save(store);await save(store);
    await expectLater(save(store,glucose:101),throwsStateError);
    expect(await store.revision(),1);
    expect(await db.countLogs(),1);
  });
  test('wrong capture record rejected',() async {
    await expectLater(store.insert(operation:'x',id:'r2',expected:0,
      measuredAt:at,glucose:100,captures:[measurement('r1')]),throwsStateError);
    expect(await db.countLogs(),0);
  });
  test('SQL abort rolls back primary row, anchors and revision',() async {
    await store.revision();
    await db.customStatement("CREATE TRIGGER fail_capture BEFORE INSERT ON d10_capture_anchors_v1 BEGIN SELECT RAISE(ABORT,'fixture'); END");
    await expectLater(save(store),throwsA(anything));
    expect(await db.countLogs(),0);expect(await store.revision(),0);
    expect(await store.anchors('r1'),isEmpty);
  });
  test('unique event and stale revision prevent duplicate anchors',() async {
    await save(store);
    await expectLater(save(store,id:'r2',op:'op2'),throwsStateError);
    await expectLater(save(store,id:'r2',op:'op2',rev:1),throwsA(anything));
    expect(await db.countLogs(),1);expect(await store.revision(),1);
  });
  test('legacy edit invalidates proof and replay; deletion prevents resurrection',() async {
    await save(store);
    await db.customStatement("UPDATE log_entries SET blood_sugar=101 WHERE client_uuid='r1'");
    expect(await store.anchors('r1'),isEmpty);expect(await store.revision(),2);
    await expectLater(save(store),throwsStateError);
    await db.customStatement("DELETE FROM log_entries WHERE client_uuid='r1'");
    expect(await store.revision(),3);
    await expectLater(save(store,op:'op2',rev:3),throwsStateError);
    expect(await db.countLogs(),0);
  });
  test('withdrawal purge atomic, old generation denied; journal preserved',() async {
    await save(store);await store.hideFixture('meal:09',0);
    await db.customStatement("CREATE TRIGGER fail_stop BEFORE UPDATE OF generation ON d10_capture_state_v1 BEGIN SELECT RAISE(ABORT,'fixture'); END");
    await expectLater(store.withdrawFixture(0),throwsA(anything));
    expect(await store.generation(),0);
    expect(await db.customSelect('SELECT * FROM d10_suppression_v1').get(),hasLength(1));
    await db.customStatement('DROP TRIGGER fail_stop');
    await store.withdrawFixture(0);
    expect(await store.generation(),1);
    expect(await db.customSelect('SELECT * FROM d10_suppression_v1').get(),isEmpty);
    await expectLater(store.hideFixture('meal:09',0),throwsStateError);
    expect(await db.countLogs(),1);
  });
  test('correction atomically replaces anchors and invalidates stale tickets',() async {
    await save(store);
    final session=D10ConsentFixtureSession(store);await activate(session);
    final ticket=(await session.ticketFixture())!;
    Future<void> correct({double glucose=101,int rev=1}) => store.correctFixture(
      operation:'edit1',id:'r1',expected:1,expectedRowRevision:rev,
      measuredAt:at,glucose:glucose,captures:[measurement('r1')]);
    await correct();await correct();
    expect(await store.revision(),2);
    expect(await store.anchors('r1'),hasLength(1));
    expect((await db.select(db.logEntries).getSingle()).bloodSugar,101);
    expect(await session.validateFixture(ticket),isFalse);
    await expectLater(correct(glucose:102),throwsStateError);
    await expectLater(save(store),throwsStateError);
  });
  test('failed correction rolls back invalidation and original row',() async {
    await save(store);
    await db.customStatement("CREATE TRIGGER fail_edit_capture BEFORE INSERT ON d10_capture_anchors_v1 BEGIN SELECT RAISE(ABORT,'fixture'); END");
    await expectLater(store.correctFixture(operation:'edit1',id:'r1',expected:1,
      expectedRowRevision:1,measuredAt:at,glucose:101,
      captures:[measurement('r1')]),throwsA(anything));
    expect(await store.revision(),1);
    expect(await store.anchors('r1'),hasLength(2));
    expect((await db.select(db.logEntries).getSingle()).bloodSugar,100);
  });
  test('dedicated receipt rejects implicit gesture, unknown locale, purpose and hash',() async {
    final session=D10ConsentFixtureSession(store);
    expect(await session.ticketFixture(),isNull);
    await expectLater(activate(session,gesture:false),throwsStateError);
    await expectLater(activate(session,locale:'ar-MA'),throwsStateError);
    await expectLater(activate(session,purpose:'frequent-foods'),throwsStateError);
    await expectLater(activate(session,hash:'wrong'),throwsStateError);
    await activate(session,locale:'ar');
    expect(await session.ticketFixture(),isNotNull);
    final receipt=await db.customSelect('SELECT * FROM d10_consent_fixture_v1').getSingle();
    expect(receipt.read<String>('locale'),'ar');
    expect(receipt.read<String>('notice_hash'),D10ConsentFixtureSession.noticeHash('ar'));
  });
  test('receipt write failure refuses session activation',() async {
    final session=D10ConsentFixtureSession(store);await store.generation();
    await db.customStatement("CREATE TRIGGER fail_receipt BEFORE INSERT ON d10_consent_fixture_v1 BEGIN SELECT RAISE(IGNORE); END");
    await expectLater(activate(session),throwsA(anything));
    expect(session.activeInMemory,isFalse);
    expect(await session.ticketFixture(),isNull);
    await db.customStatement('DROP TRIGGER fail_receipt');
    await activate(session);expect(await session.ticketFixture(),isNotNull);
  });
  test('new session OFF, fresh receipt invalidates old ticket, other owner denied',() async {
    final first=D10ConsentFixtureSession(store);await activate(first);
    final ticket=(await first.ticketFixture())!;
    final second=D10ConsentFixtureSession(store);
    expect(await second.ticketFixture(),isNull);
    expect(await second.validateFixture(ticket),isFalse);
    await activate(second,locale:'en');
    expect(await first.validateFixture(ticket),isFalse);
    final other=D10SyntheticV13(NativeDatabase.memory(),b);
    try {
      final session=D10ConsentFixtureSession(D10CaptureStore(other));await activate(session);
      expect(await session.validateFixture((await second.ticketFixture())!),isFalse);
    } finally {await other.close();}
  });
  test('withdraw hides immediately, failure blocks reactivation, retry purges receipt',() async {
    final session=D10ConsentFixtureSession(store);await activate(session);
    final ticket=(await session.ticketFixture())!;
    await store.hideFixture('meal:09',0);
    await db.customStatement("CREATE TRIGGER fail_generation BEFORE UPDATE OF generation ON d10_capture_state_v1 BEGIN SELECT RAISE(ABORT,'fixture'); END");
    final stop=session.withdrawFixture();
    expect(session.activeInMemory,isFalse);
    await expectLater(stop,throwsA(anything));
    expect(session.withdrawalUnconfirmed,isTrue);
    expect(await session.validateFixture(ticket),isFalse);
    await expectLater(activate(session),throwsStateError);
    await db.customStatement('DROP TRIGGER fail_generation');
    await session.withdrawFixture();
    expect(session.withdrawalUnconfirmed,isFalse);
    expect(await store.generation(),1);
    expect(await db.customSelect('SELECT * FROM d10_consent_fixture_v1').get(),isEmpty);
    expect(await db.customSelect('SELECT * FROM d10_suppression_v1').get(),isEmpty);
    await expectLater(activate(session),throwsStateError);
    await activate(session,gen:1);
    expect(await session.validateFixture(ticket),isFalse);
  });
  test('durable receipt does not restore session after file restart',() async {
    final dir=await Directory.systemTemp.createTemp('d10-consent-');
    final file=File('${dir.path}/fixture.sqlite');
    try {
      var disk=D10SyntheticV13(NativeDatabase(file),a);
      try {await activate(D10ConsentFixtureSession(D10CaptureStore(disk)));}
      finally {await disk.close();}
      disk=D10SyntheticV13(NativeDatabase(file),a);
      try {
        final session=D10ConsentFixtureSession(D10CaptureStore(disk));
        expect(await disk.customSelect('SELECT * FROM d10_consent_fixture_v1').get(),hasLength(1));
        expect(await session.ticketFixture(),isNull);
        await activate(session);expect(await session.ticketFixture(),isNotNull);
      } finally {await disk.close();}
    } finally {await dir.delete(recursive:true);}
  });
  test('separate physical fixture B does not see A',() async {
    await save(store);
    final other=D10SyntheticV13(NativeDatabase.memory(),b);
    try {expect(await D10CaptureStore(other).anchors('r1'),isEmpty);}
    finally {await other.close();}
  });
}
