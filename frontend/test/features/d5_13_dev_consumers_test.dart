import 'dart:convert';
import 'dart:io';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/d5_dev_capture.dart';
import 'package:amina/data/drift/d5_reading_set.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/features/journal/reports_screen.dart';
import 'package:amina/features/dashboard/widgets/dashboard_adaptive_kpi_section.dart';
import 'package:amina/features/dashboard/widgets/dashboard_trend_section.dart';
import 'package:amina/features/dashboard/widgets/dashboard_trend_view.dart';
import 'package:amina/features/dashboard/widgets/dashboard_trend_painter.dart';
import 'd5_03_dashboard_aggregate_oracle_test.dart' show RecordingCanvas;
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/synthetic_report_formatter.dart';
import 'package:drift/drift.dart' show Value, OrderingTerm;
import 'package:drift/native.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

const id='12345678-1234-4234-9234-123456789abc';
const id2='12345678-1234-4234-9234-123456789abd';
final at=DateTime.now().subtract(const Duration(minutes:2));
AppDatabase dbFor(int owner)=>AppDatabase.testPatientVault(NativeDatabase.memory(),PatientVaultScope.nativeDjango(owner));
LogEntriesCompanion draft(String uuid,double mg)=>LogEntriesCompanion.insert(
  clientUuid:uuid,createdAt:at,loggedAt:Value(at),bloodSugar:mg,mealDescription:const Value('synthetic'));
Future<List<LogEntryData>> rows(AppDatabase db)=> (db.select(db.logEntries)..orderBy([(r)=>OrderingTerm.asc(r.id)])).get();

void main(){
  test('exact consumers, export, atomic correction/deletion, stale replay, rollback',()async{
    final db=dbFor(900001),other=dbFor(900002);
    addTearDown(db.close);addTearDown(other.close);
    final p=await D5DevCapture.open(db,initialize:true);
    final a=D5DevCapture.capture('7.83','mmol/L')!;
    final b=D5DevCapture.capture('100','mg/dL')!;
    await p.save(db,draft(id,a.canonicalMgDl!),a);
    await p.save(db,draft(id2,b.canonicalMgDl!),b);
    final before=await rows(db);
    final set=await D5ReadingSet.load(db,before);
    expect(set.display(before[0],'mg/dL'),'141');
    expect(set.display(before[0],'mmol/L'),'7.8');
    expect(set.averageDisplay('mg/dL'),'121');
    expect(set.averageDisplay('mmol/L'),'6.7');
    expect(set.canonicalPlotValues(), {before[0].id:'141.0620697',before[1].id:'100'});
    final chartStart=at.subtract(const Duration(hours: 12));
    final chartEnd=at.add(const Duration(hours: 12));
    final axis=DashboardTrendTimeAxis(start:chartStart,end:chartEnd,left:46,right:590);
    final day=axis.dayKey(at);
    final canvas=RecordingCanvas();
    DashboardTrendPainter(logs:before,exact:set,medications:const [],
      start:chartStart,end:chartEnd,low:null,high:null,selectedLogId:-1,
      unit:'mmol/L',locale:'en_US',isDark:false,dailySummary:true).paint(canvas,const Size(600,250));
    final x=axis.xFor(axis.dayCenter(day));
    final expectedY=220-120.53103485/300*208;
    expect(canvas.circles.any((p)=>(p.dx-x).abs()<0.001&&(p.dy-expectedY).abs()<0.001),isTrue);
    expect(DashboardTrendPainter.exactAxisLabel(550,'mmol/L'),'30.5');
    final points=RecordingCanvas();
    DashboardTrendPainter(logs:before,exact:set,medications:const [],
      start:chartStart,end:chartEnd,low:null,high:null,selectedLogId:-1,
      unit:'mg/dL',locale:'en_US',isDark:false,dailySummary:false).paint(points,const Size(600,250));
    expect(points.circles.any((p)=>(p.dy-(220-141.0620697/300*208)).abs()<0.001),isTrue);
    expect(set.plotSummary([before[0].id,before[1].id]),
        (min:'100',median:'120.53103485',max:'141.0620697'));
    expect(set.plotSummary([before[0].id]),
        (min:'141.0620697',median:'141.0620697',max:'141.0620697'));
    expect(()=>set.plotSummary([]),throwsStateError);
    expect(()=>set.plotSummary([before[0].id,before[0].id]),throwsStateError);
    expect(()=>set.plotSummary([-1]),throwsStateError);
    final decoded=jsonDecode(utf8.decode(set.exportSynthetic(SyntheticReportFormat.json,DateTime.now().toUtc()))) as Map;
    expect(decoded['fixture_scope'],'synthetic_only');
    expect((decoded['lines'] as List).first['value'],'141.0620697');
    expect(utf8.decode(set.exportSynthetic(SyntheticReportFormat.csv,DateTime.now().toUtc())),contains('141.0620697'));
    await expectLater(p.replace(other,before[0],b),throwsStateError);
    expect(await p.replace(db,before[0],a),id); // no change
    await db.customStatement("""CREATE TRIGGER d5_fixture_fail_delete BEFORE INSERT ON d5_glucose_tombstones_v1
      BEGIN SELECT RAISE(ABORT,'fixture rollback'); END""");
    await expectLater(p.replace(db,before[0],b),throwsA(isA<Exception>()));
    expect(await rows(db),before);
    await db.customStatement('DROP TRIGGER d5_fixture_fail_delete');
    final fresh=await p.replace(db,before[0],b);
    expect(fresh,isNot(id));
    final after=await rows(db);
    expect(after,hasLength(2));
    expect(after.any((r)=>r.clientUuid==id),isFalse);
    expect(after.singleWhere((r)=>r.clientUuid==fresh).mealDescription,'synthetic');
    await expectLater(p.replace(db,before[0],b),throwsStateError);
    await expectLater(p.save(db,draft(id,a.canonicalMgDl!),a),throwsStateError);
    final replacement=after.singleWhere((r)=>r.clientUuid==fresh);
    await p.erase(db,replacement);
    await expectLater(p.erase(db,replacement),throwsStateError);
    expect(await db.getPendingLogs(),isEmpty);
    final payload=await p.payload(db,id2);
    final path=Platform.environment['D5_13_PAYLOAD_PATH'];
    if(path!=null)File(path).writeAsStringSync(jsonEncode(payload));
    await db.saveManualLogOnce(draft('12345678-1234-4234-9234-123456789abe',103.25));
    final mixed=await D5ReadingSet.load(db,await rows(db));
    expect(mixed.averageDisplay('mg/dL'),D5ReadingSet.unavailable);
    expect(mixed.canonicalPlotValues,throwsStateError);
    expect(()=>mixed.plotSummary([id2.hashCode]),throwsStateError);
    expect(mixed.display((await rows(db)).last,'mmol/L'),'5.7');
    expect(()=>mixed.exportSynthetic(SyntheticReportFormat.json,DateTime.now().toUtc()),throwsStateError);
    await db.customStatement('DELETE FROM d5_glucose_evidence_candidate_v1 WHERE client_uuid=?',[id2]);
    await expectLater(D5ReadingSet.load(db,await rows(db)),throwsStateError);
    print('D5_13_CORRECTION_EXPORT=PASS');
  });
  test('exact plot group odd median and close decimals',()async{
    final db=dbFor(900001);addTearDown(db.close);
    final p=await D5DevCapture.open(db,initialize:true);
    for(final (uuid,raw) in [(id,'100.00000001'),(id2,'99.99999999'),
      ('12345678-1234-4234-9234-123456789abe','100')]){
      final evidence=D5DevCapture.capture(raw,'mg/dL')!;
      await p.save(db,draft(uuid,evidence.canonicalMgDl!),evidence);
    }
    final readings=await rows(db);
    final set=await D5ReadingSet.load(db,readings);
    expect(set.plotSummary(readings.reversed.map((r)=>r.id)),
        (min:'99.99999999',median:'100',max:'100.00000001'));
    final pair=set.plotSummary([readings[0].id,readings[2].id]);
    expect(pair.median,'100.000000005');
    expect(readings.map((r)=>r.clientUuid),[id,id2,'12345678-1234-4234-9234-123456789abe']);
  });
  for(final locale in [const Locale('fr'),const Locale('ar')]){
    testWidgets('real descriptive consumers '+locale.languageCode,(tester)async{
      tester.view.physicalSize=const Size(390,844);tester.view.devicePixelRatio=1;
      addTearDown(tester.view.resetPhysicalSize);addTearDown(tester.view.resetDevicePixelRatio);
      final db=dbFor(900001);addTearDown(db.close);
      final p=await D5DevCapture.open(db,initialize:true);
      final a=D5DevCapture.capture('7.83','mmol/L')!;
      await p.save(db,draft(id,a.canonicalMgDl!),a);
      Widget harness(Widget child)=>Provider<AppDatabase>.value(value:db,child:MaterialApp(
        locale:locale,localizationsDelegates:AppLocalizations.localizationsDelegates,
        supportedLocales:AppLocalizations.supportedLocales,home:Scaffold(body:child)));
      await tester.pumpWidget(harness(const DashboardAdaptiveKpiSection(unit:'mg/dL',low:null,high:null)));
      await tester.pumpAndSettle();
      expect(find.text('141 mg/dL'),findsOneWidget);
      await tester.pumpWidget(harness(const SingleChildScrollView(child:DashboardTrendSection(unit:'mg/dL',low:70,high:180))));
      await tester.pumpAndSettle();
      expect(tester.widget<Text>(find.byKey(const Key('d5-trend-exact-average'))).data,'141');
      final plot=tester.widget<DashboardTrendPlot>(find.byType(DashboardTrendPlot));
      expect(plot.exact,isNotNull);
      expect(plot.low,isNull);expect(plot.high,isNull);
      expect(plot.exact!.canonicalPlotValues().values.single,'141.0620697');
      await tester.pumpWidget(harness(const SingleChildScrollView(child:DashboardTrendSection(unit:'mmol/L',low:null,high:null))));
      await tester.pumpAndSettle();
      expect(tester.widget<Text>(find.byKey(const Key('d5-trend-exact-average'))).data,'7.8');
      final plotFinder=find.byType(DashboardTrendPlot);
      final current=tester.widget<DashboardTrendPlot>(plotFinder);
      final rect=tester.getRect(plotFinder);
      final timeAxis=DashboardTrendTimeAxis(start:current.start,end:current.end,left:46,right:rect.width-10);
      await tester.tapAt(Offset(rect.left+timeAxis.xFor(timeAxis.dayCenter(timeAxis.dayKey(at))),rect.top+100));
      await tester.pumpAndSettle();
      final selection=tester.widget<DashboardTrendSelectionCard>(find.byType(DashboardTrendSelectionCard));
      expect(selection.exact!.display(selection.log,'mmol/L'),'7.8');
      await tester.pumpWidget(harness(const ReportsScreen()));
      await tester.pumpAndSettle();
      expect(find.text('141 mg/dL'),findsOneWidget);
      expect(tester.takeException(),isNull);
      await tester.pumpWidget(const SizedBox.shrink());await tester.pumpAndSettle();
    });
  }
}
