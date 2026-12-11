// CI-only: actual D5 synthetic Drift readback, no product route or patient data.
import 'dart:convert';
import 'dart:io';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/d5_dev_capture.dart';
import 'package:amina/data/drift/d5_reading_set.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/services/synthetic_doctor_report.dart';
import 'package:amina/services/synthetic_report_formatter.dart';
import 'package:crypto/crypto.dart';
import 'package:drift/drift.dart' show Value, OrderingTerm;
import 'package:drift/native.dart';
import 'package:flutter_test/flutter_test.dart';

final start = DateTime.utc(2026,11,1);
final end = DateTime.utc(2026,11,30);
final generated = DateTime.utc(2026,12,1);
const tokens = [('7.83','mmol/L'),('100','mg/dL'),('90.98','mg/dL'),
  ('3.89','mmol/L'),('30','mg/dL'),('54','mg/dL'),('70','mg/dL'),
  ('180','mg/dL'),('250','mg/dL'),('600','mg/dL'),
  ('5.55','mmol/L'),('8.2','mmol/L')];
String uuid(int i) => '12345678-1234-4234-9234-${(i+1).toString().padLeft(12,'0')}';
DateTime timestamp(int i) => start.add(Duration(days:i+1,hours:8));
AppDatabase fixtureDb() => AppDatabase.testPatientVault(NativeDatabase.memory(),
  PatientVaultScope.nativeDjango(900001));

Future<SyntheticDoctorReport> exactReport(AppDatabase db, DateTime periodEnd) =>
  db.transaction(() async {
    final port = await D5DevCapture.open(db);
    final rows = await (db.select(db.logEntries)
      ..orderBy([(r)=>OrderingTerm.asc(r.loggedAt)])).get();
    final selected = rows.where((r) => r.loggedAt != null &&
      !r.loggedAt!.toUtc().isBefore(start) &&
      !r.loggedAt!.toUtc().isAfter(periodEnd)).toList();
    final set = await D5ReadingSet.load(db,selected);
    if (!set.allVersioned) throw StateError('Exact synthetic set required');
    final observations = <SyntheticGlucoseObservation>[];
    for(final row in selected) {
      final payload = await port.payload(db,row.clientUuid);
      final envelope = Map<String,Object?>.from(payload['envelope'] as Map);
      final observation = SyntheticGlucoseObservation.exactFromEnvelope(
        recordedAtUtc:row.loggedAt!.toUtc(),expectedClientUuid:row.clientUuid,
        envelope:envelope);
      if (observation.exact!.canonical != set.canonicalPlotValue(row.id)) {
        throw StateError('Readback disagreement');
      }
      observations.add(observation);
    }
    return SyntheticDoctorReport(generatedAtUtc:generated,
      periodStartUtc:start,periodEndUtc:periodEnd,observations:observations);
  });

void main() {
  test('D6 exact documents from persisted D5 evidence, no legacy adoption', () async {
    final db = fixtureDb();
    addTearDown(db.close);
    final port = await D5DevCapture.open(db,initialize:true);
    for(var i=0;i<tokens.length;i++) {
      final e = D5DevCapture.capture(tokens[i].$1,tokens[i].$2)!;
      await port.save(db,LogEntriesCompanion.insert(clientUuid:uuid(i),
        createdAt:timestamp(i),loggedAt:Value(timestamp(i)),bloodSugar:e.canonicalMgDl!),e);
    }
    final before=await db.select(db.logEntries).get();
    final compact=await exactReport(db,timestamp(2));
    final dense=await exactReport(db,end);
    expect(compact.observations.length,3);
    expect(dense.observations.length,12);
    expect(compact.observations.first.exact,
      (canonical:'141.0620697',original:'7.83',unit:'mmol/L'));
    expect(compact.observations[1].exact!.original,'100');
    expect(compact.observations[2].exact!.canonical,'90.98');
    final output=Platform.environment['D6_EXACT_OUT'];
    final manifest=<Map<String,Object?>>[];
    for(final entry in [('compact',compact),('dense',dense)]) {
      final (name,report)=entry;
      for(final format in SyntheticReportFormat.values) {
        final data=report.format(format);
        expect(data,orderedEquals(report.format(format)));
        expect(utf8.decode(data),contains('141.0620697'));
        expect(utf8.decode(data),isNot(contains(uuid(0))));
        final file='$name.${format.name}';
        if(output!=null)File('$output/$file').writeAsBytesSync(data);
        manifest.add({'file':file,'sha256':sha256.convert(data).toString()});
      }
      for(final locale in ['fr','ar','en']) {
        final html=SyntheticDoctorHtml.build(report:report,languageCode:locale);
        expect(html,contains('141.0620697 mg/dL'));
        expect(html,contains('7.83 mmol/L'));
        expect(html,isNot(contains(uuid(0))));
        final file='$name-$locale.html', data=utf8.encode(html);
        if(output!=null)File('$output/$file').writeAsBytesSync(data);
        manifest.add({'file':file,'sha256':sha256.convert(data).toString()});
      }
    }
    expect(await db.select(db.logEntries).get(),before);
    expect(await db.getPendingLogs(),isEmpty);
    await db.saveManualLogOnce(LogEntriesCompanion.insert(clientUuid:uuid(99),
      createdAt:timestamp(15),loggedAt:Value(timestamp(15)),bloodSugar:103.25));
    await expectLater(exactReport(db,end),throwsStateError);
    final legacyOnly=await D5ReadingSet.load(db,
      (await db.select(db.logEntries).get()).where((r)=>r.clientUuid==uuid(99)).toList());
    expect(legacyOnly.allVersioned,isFalse);
    if(output!=null)File('$output/manifest.json').writeAsStringSync(jsonEncode(manifest));
  });
  test('reject bad envelope, mismatched identity and mixed report', () {
    final e=<String,Object?>{'version':'v1','client_uuid':uuid(0),
      'original_value':'7.83','original_unit':'mmol/L',
      'provenance':'user_entered','conversion_policy':'glucose-molar-mass-v1'};
    SyntheticGlucoseObservation obs(Map<String,Object?> value,{String? id}) =>
      SyntheticGlucoseObservation.exactFromEnvelope(recordedAtUtc:timestamp(0),
        expectedClientUuid:id??uuid(0),envelope:value);
    for(final patch in [
      {'original_value':'7.830'}, {'original_value':'=1+1'},
      {'original_value':'601','original_unit':'mg/dL'},
      {'original_unit':'unknown'}, {'provenance':'unknown'},
      {'conversion_policy':'unknown'}, {'version':'v2'}
    ]) {
      expect(()=>obs({...e,...patch}),throwsFormatException);
    }
    expect(()=>obs(e,id:uuid(1)),throwsFormatException);
    expect(()=>SyntheticDoctorReport(generatedAtUtc:generated,
      periodStartUtc:start,periodEndUtc:end,observations:[obs(e),
      SyntheticGlucoseObservation(recordedAtUtc:timestamp(1),mgDl:null)]),
      throwsArgumentError);
  });
}
