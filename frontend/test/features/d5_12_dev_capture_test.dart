import 'dart:convert';
import 'dart:io';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/d5_dev_capture.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/features/dashboard/widgets/add_log_sheet.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:drift/native.dart';
import 'package:drift/drift.dart' show Value;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

AppDatabase fixtureDb(int id) => AppDatabase.testPatientVault(
    NativeDatabase.memory(), PatientVaultScope.nativeDjango(id));

void main() {
  test('v1 rejects source precision collapse, invalid units, bounds and non-test vault', () async {
    expect(D5DevCapture.capture('7,83','mmol/L'), isNotNull);
    expect(D5DevCapture.capture('69.99999999999999999999999999','mg/dL'), isNull);
    expect(D5DevCapture.capture('29.99','mg/dL'), isNull);
    expect(D5DevCapture.capture('600.01','mg/dL'), isNull);
    expect(D5DevCapture.capture('70','g/L'), isNull);
    final db = AppDatabase(NativeDatabase.memory());
    addTearDown(db.close);
    await expectLater(D5DevCapture.open(db, initialize: true), throwsStateError);
  });

  for (final locale in [const Locale('fr'), const Locale('ar')]) {
    testWidgets('real AddLogSheet DEV captures unit and refuses legacy sync/edit: ' + locale.languageCode,
        (tester) async {
      tester.view.physicalSize = const Size(390,844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final db = fixtureDb(900001);
      final other = fixtureDb(900002);
      addTearDown(db.close);
      addTearDown(other.close);
      final port = await D5DevCapture.open(db, initialize:true);
      await tester.pumpWidget(MultiProvider(
        providers: [
          Provider<AppDatabase>.value(value:db),
          Provider<PatientProfileData?>.value(value:null),
        ],
        child: MaterialApp(
          locale:locale,
          localizationsDelegates:AppLocalizations.localizationsDelegates,
          supportedLocales:AppLocalizations.supportedLocales,
          home: Scaffold(body:AddLogSheet(devCapture:port)),
        ),
      ));
      await tester.pumpAndSettle();
      final input = find.byKey(const Key('glucose-input'));
      final toggle = find.byKey(const Key('glucose-half-dial-unit-toggle'));
      final save = find.byKey(const Key('save-log-button'));
      await tester.tap(toggle);
      await tester.pumpAndSettle();
      await tester.enterText(input,'7,83');
      await tester.pumpAndSettle();
      await tester.tap(toggle);
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(input).controller!.text,'141');
      await tester.tap(toggle);
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(input).controller!.text,'7.8');
      final click = tester.widget<FilledButton>(save).onPressed!;
      click(); click();
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('post-save-receipt')),findsOneWidget);
      final row = (await db.select(db.logEntries).get()).single;
      final payload = await port.payload(db,row.clientUuid);
      expect((payload['envelope'] as Map)['original_value'],'7.83');
      expect((payload['envelope'] as Map)['original_unit'],'mmol/L');
      expect(row.bloodSugar,7.83*18.01559);
      expect(row.syncStatus,'d5_candidate_local');
      expect(await db.getPendingLogs(),isEmpty);
      await expectLater(db.updateLog(row.id,const LogEntriesCompanion(
        syncStatus:Value('pending'))),throwsStateError);
      await expectLater(db.deleteLog(row.id),throwsStateError);
      await expectLater(port.payload(other,row.clientUuid),throwsStateError);
      expect(await db.getLogById(row.id),row);
      expect(await db.getPendingLogs(),isEmpty);
      if (locale.languageCode == 'fr') {
        final path = Platform.environment['D5_12_PAYLOAD_PATH'];
        if (path != null) File(path).writeAsStringSync(jsonEncode(payload));
      }
      print('D5_12_REAL_CAPTURE=PASS ' + locale.languageCode);
    });
  }
}
