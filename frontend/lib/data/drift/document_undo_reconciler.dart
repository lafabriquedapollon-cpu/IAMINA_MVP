import 'package:drift/drift.dart';
import '../../services/sync_api_contract.dart';
import 'database.dart';

/// A conflict retains clinical values but must never be uploaded as pending.
const documentUndoConflictStatus = 'document_undo_conflict';

typedef DocumentUndoLookup = Future<DocumentUndoStatus> Function(
  int patientId, List<String> clientUuids,
);

final class DocumentUndoPageResult {
  final int lastId;
  final int checked;
  final int quarantined;
  const DocumentUndoPageResult({
    required this.lastId, required this.checked, required this.quarantined,
  });
}

/// Staged adapter: automatic callers must exclude conflicts from clinical
/// consumers and bind the callback to the unlocked patient session.
final class DocumentUndoReconciler {
  final AppDatabase db;
  final int patientId;
  final bool Function() isSessionActive;
  final DocumentUndoLookup lookup;

  DocumentUndoReconciler({
    required this.db, required this.patientId,
    required this.isSessionActive, required this.lookup,
  });

  void _requireScope() {
    if (patientId <= 0 ||
        db.patientVaultScope?.nativeDjangoUserId != patientId ||
        !isSessionActive()) {
      throw StateError('Document undo reconciliation unavailable.');
    }
  }

  Future<DocumentUndoPageResult> reconcilePage({int afterId = 0}) async {
    _requireScope();
    if (afterId < 0) throw ArgumentError.value(afterId, 'afterId');
    final candidates = await (db.select(db.logEntries)
          ..where((row) =>
              row.id.isBiggerThanValue(afterId) &
              row.syncStatus.isIn(const ['pending', 'synced']) &
              row.source.equals('demo').not())
          ..orderBy([(row) => OrderingTerm.asc(row.id)])
          ..limit(200)).get();
    _requireScope();
    if (candidates.isEmpty) {
      return DocumentUndoPageResult(lastId: afterId, checked: 0, quarantined: 0);
    }
    final ids = documentUndoRequestIds(candidates.map((row) => row.clientUuid));
    final receipt = await lookup(patientId, ids);
    _requireScope();
    if (receipt.patientId != patientId ||
        receipt.checkedIds.length != ids.length ||
        !receipt.checkedIds.containsAll(ids) ||
        !receipt.checkedIds.containsAll(receipt.undoneIds)) {
      throw StateError('Unexpected document undo receipt.');
    }
    return db.transaction(() async {
      _requireScope();
      var quarantined = 0;
      for (final snapshot in candidates) {
        if (!receipt.undoneIds.contains(snapshot.clientUuid)) continue;
        final current = await db.getLogById(snapshot.id);
        _requireScope();
        // Generated equality covers all persisted fields. Any competing edit,
        // restore or ACK invalidates the page rather than losing local data.
        if (current != snapshot) {
          throw StateError('Document undo snapshot changed.');
        }
        final changed = await (db.update(db.logEntries)
              ..where((row) => row.id.equals(snapshot.id) &
                  row.clientUuid.equals(snapshot.clientUuid)))
            .write(const LogEntriesCompanion(
              syncStatus: Value(documentUndoConflictStatus),
              errorSync: Value(true),
            ));
        _requireScope();
        if (changed != 1) throw StateError('Document undo quarantine failed.');
        quarantined++;
      }
      _requireScope();
      return DocumentUndoPageResult(
        lastId: candidates.last.id, checked: candidates.length,
        quarantined: quarantined,
      );
    });
  }
}
