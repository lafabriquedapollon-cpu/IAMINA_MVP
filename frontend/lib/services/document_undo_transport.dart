import 'api_client.dart';
import 'auth_epoch.dart';
import 'sync_api_contract.dart';

/// Reuse the authenticated client; no automatic call site until vault admission.
Future<DocumentUndoStatus> lookupDocumentUndoStatus(
  ApiClient api, {
  required int patientId,
  required Iterable<String> clientUuids,
  required bool Function() isSessionActive,
}) {
  return guardSyncApiCall<DocumentUndoStatus>('document_undo_status', () async {
    if (!api.canSyncClinicalData || patientId <= 0 || !isSessionActive()) {
      throw StateError('Document undo status unavailable.');
    }
    final ids = documentUndoRequestIds(clientUuids);
    final epoch = AuthEpoch.value;
    final response = await api.client.post(
      Uri.parse('/api/v1/logs/document-undo-status'),
      body: <String, Object>{'client_uuids': ids},
    );
    requireCurrentAuthEpoch(epoch);
    if (!isSessionActive() || !response.isSuccessful) {
      throw StateError('Document undo status unavailable.');
    }
    return parseDocumentUndoStatus(response.body,
      expectedPatientId: patientId, requestedIds: ids);
  });
}
