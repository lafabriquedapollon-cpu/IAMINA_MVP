// Test-only entrypoint: loopback, synthetic bearer, real scoped Drift.
import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:web/web.dart' as web;
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/dashboard_trend_queries.dart';
import 'package:amina/data/drift/local_backup.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/features/journal/journal_queries.dart';
import 'package:amina/services/api_client.dart';
import 'package:amina/services/auth_epoch.dart';
import 'package:amina/services/auth_service.dart';
import 'package:amina/services/document_undo_transport.dart';
import 'package:amina/services/sync_service.dart';
import 'package:drift/drift.dart' as drift;
import 'package:flutter/widgets.dart';

String _stage = 'BOOT';
void stage(String name) {
  _stage = name;
  web.document.title = 'D11_UNDO_STAGE:$name';
}

class SyntheticAuth extends AuthService {
  SyntheticAuth(this.bearer);
  final String bearer;
  @override
  Future<String?> getIdToken() async => bearer;
  @override
  Future<String?> refreshToken() async => null;
}

void require(bool condition) {
  if (!condition) throw StateError('D11 undo browser assertion');
}

Future<void> run(String raw) async {
  AppDatabase? db;
  SyncService? sync;
  try {
    require(Uri.base.host == '127.0.0.1');
    stage('FIXTURE');
    final fixture = jsonDecode(raw) as Map<String, dynamic>;
    final owner = fixture['patient'] as int;
    final other = fixture['other'] as int;
    final undone = fixture['undone'] as String;
    final survivor = fixture['survivor'] as String;
    ApiClient api(String token) => ApiClient(
      baseUrl: 'http://127.0.0.1:8000',
      authService: SyntheticAuth(token),
      allowClinicalTransportForSyntheticTests: () => true,
      canUsePatientSyncTransport: () => true,
    );
    stage('CLIENT');
    final client = api(fixture['token'] as String);
    final scope = PatientVaultScope.nativeDjango(owner);
    stage('OPEN_VAULT');
    final local = AppDatabase.forPatientVault(scope);
    db = local;
    final at = DateTime.utc(2026, 8, 20, 8, 15);
    await local.into(local.patientProfiles).insert(PatientProfilesCompanion.insert(
      userId: drift.Value(owner), updatedAt: at));
    for (final id in [undone, survivor]) {
      await local.into(local.logEntries).insert(LogEntriesCompanion.insert(
        clientUuid: id, createdAt: at, loggedAt: drift.Value(at),
        bloodSugar: id == undone ? 126 : 131,
        syncStatus: drift.Value(id == undone ? 'synced' : 'pending'),
      ));
    }
    stage('RECEIPT_BEFORE');
    final before = await lookupDocumentUndoStatus(client, patientId: owner,
      clientUuids: [undone,survivor], isSessionActive: () => true);
    require(before.undoneIds.isEmpty);
    final oldBackup = await LocalBackup.exportVaultJson(local);
    final report = fixture['report'] as int;
    stage('UNDO_HTTP');
    final response = await client.client.post(Uri.parse('/api/v1/documents/$report/undo'));
    require(response.isSuccessful);
    stage('SYNC');
    sync = SyncService(local, client);
    await sync.syncPendingLogs();
    require(sync.state.value == SyncUiState.error);
    stage('CLINICAL_READS');
    final conflicts = await local.getDocumentUndoConflicts();
    require(conflicts.length == 1 && conflicts.single.clientUuid == undone &&
      conflicts.single.bloodSugar == 126);
    stage('RECENT');
    require((await local.getRecentLogs()).single.clientUuid == survivor);
    stage('JOURNAL');
    require((await local.watchAllJournalLogs().first).single.clientUuid == survivor);
    stage('DASHBOARD');
    require((await local.watchDashboardTrendLogs(at.subtract(const Duration(days:1)),
      at.add(const Duration(days:1))).first).single.clientUuid == survivor);
    stage('DETAIL');
    require(await local.getClinicalLogById(conflicts.single.id) == null);
    stage('PENDING_ACK');
    require((await local.getPendingLogs()).isEmpty);
    stage('RESTORE');
    var refused = false;
    try {
      await LocalBackup.restoreVaultJson(local, oldBackup);
    } catch (_) { refused = true; }
    require(refused);
    sync.dispose();
    sync = null;
    await local.close();
    db = null;
    stage('REOPEN');
    final reopened = AppDatabase.forPatientVault(scope);
    db = reopened;
    require((await reopened.getDocumentUndoConflicts()).single.clientUuid == undone);
    require((await reopened.getRecentLogs()).single.clientUuid == survivor);
    await reopened.close();
    db = null;
    stage('ISOLATION');
    AuthEpoch.advance();
    final otherClient = api(fixture['otherToken'] as String);
    final foreign = await lookupDocumentUndoStatus(otherClient, patientId: other,
      clientUuids: [undone], isSessionActive: () => true);
    require(foreign.undoneIds.isEmpty);
    web.document.title = 'D11_UNDO_PASS';
  } catch (error) {
    web.document.title = 'D11_UNDO_FAIL:$_stage:${error.runtimeType}';
  } finally {
    sync?.dispose();
    await db?.close();
  }
}

Future<void> main() async {
  stage('BOOT');
  try {
    WidgetsFlutterBinding.ensureInitialized();
    stage('BINDING_READY');
    require(Uri.base.scheme == 'http' && Uri.base.host == '127.0.0.1');
    // Playwright supplies this one-shot same-origin route in memory. No bearer
    // in URL, build files, storage, console or artifacts.
    final response = await http.get(Uri.base.resolve('/__d11_undo_fixture'));
    require(response.statusCode == 200);
    await run(response.body);
  } catch (error) {
    web.document.title = 'D11_UNDO_FAIL:$_stage:${error.runtimeType}';
  }
}
