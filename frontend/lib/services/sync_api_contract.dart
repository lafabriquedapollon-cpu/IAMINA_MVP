class SyncApiException implements Exception {
  final String operation;
  final String errorType;

  const SyncApiException({
    required this.operation,
    required this.errorType,
  });

  @override
  String toString() =>
      'SyncApiException(operation: $operation, errorType: $errorType)';
}

Future<T> guardSyncApiCall<T>(
  String operation,
  Future<T> Function() request,
) async {
  try {
    return await request();
  } catch (error, stackTrace) {
    Error.throwWithStackTrace(
      SyncApiException(
        operation: operation,
        errorType: error.runtimeType.toString(),
      ),
      stackTrace,
    );
  }
}

List<String> parseBatchSyncIds(Object? body) {
  if (body == null) return const <String>[];
  if (body is! Map) {
    throw const FormatException('Unexpected batch sync response body.');
  }

  final rawIds = body['synced_ids'];
  if (rawIds == null) return const <String>[];
  if (rawIds is! List || rawIds.any((value) => value is! String)) {
    throw const FormatException('Unexpected batch sync synced_ids payload.');
  }

  return rawIds.cast<String>().toList(growable: false);
}


/// A scoped erasure receipt, not proof that other UUIDs exist on the server.
/// Never interpret an unchecked, absent, or malformed receipt as erasure.
final class DocumentUndoStatus {
  final int patientId;
  final Set<String> checkedIds;
  final Set<String> undoneIds;

  DocumentUndoStatus._(this.patientId, Set<String> checked, Set<String> undone)
    : checkedIds = Set<String>.unmodifiable(checked),
      undoneIds = Set<String>.unmodifiable(undone);
}

final _documentUndoUuid = RegExp(
  r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$',
);

List<String> documentUndoRequestIds(Iterable<String> ids) {
  final values = ids.toList(growable: false);
  if (values.isEmpty ||
      values.length > 200 ||
      values.any((id) => !_documentUndoUuid.hasMatch(id)) ||
      values.toSet().length != values.length) {
    throw const FormatException('Invalid document undo request.');
  }
  return values;
}

DocumentUndoStatus parseDocumentUndoStatus(
  Object? body, {
  required int expectedPatientId,
  required Iterable<String> requestedIds,
}) {
  final requested = documentUndoRequestIds(requestedIds).toSet();
  if (expectedPatientId <= 0 ||
      body is! Map ||
      body['patient_id'] is! int ||
      body['patient_id'] != expectedPatientId) {
    throw const FormatException('Invalid document undo scope.');
  }

  Set<String> readIds(Object? raw) {
    if (raw is! List ||
        raw.length > 200 ||
        raw.any((id) => id is! String || !_documentUndoUuid.hasMatch(id))) {
      throw const FormatException('Invalid document undo receipt.');
    }
    final result = raw.cast<String>().toSet();
    if (result.length != raw.length) {
      throw const FormatException('Duplicate document undo receipt identity.');
    }
    return result;
  }

  final checked = readIds(body['checked_ids']);
  final undone = readIds(body['undone_ids']);
  if (checked.length != requested.length ||
      !checked.containsAll(requested) ||
      !checked.containsAll(undone)) {
    throw const FormatException('Unexpected document undo identities.');
  }
  return DocumentUndoStatus._(expectedPatientId, checked, undone);
}
