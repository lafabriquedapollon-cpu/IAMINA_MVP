import 'package:flutter_test/flutter_test.dart';
import 'package:amina/services/sync_api_contract.dart';

void main() {
  test('guardSyncApiCall preserves success values', () async {
    final result = await guardSyncApiCall<int>(
      'batch_sync_logs',
      () async => 7,
    );

    expect(result, 7);
  });

  test('guardSyncApiCall wraps technical failures without payload leakage', () async {
    final future = guardSyncApiCall<bool>(
      'batch_sync_logs',
      () async => throw StateError('synthetic-sensitive-payload'),
    );

    await expectLater(
      future,
      throwsA(
        isA<SyncApiException>()
            .having((error) => error.operation, 'operation', 'batch_sync_logs')
            .having((error) => error.errorType, 'errorType', 'StateError')
            .having(
              (error) => error.toString(),
              'sanitized toString',
              isNot(contains('synthetic-sensitive-payload')),
            ),
      ),
    );
  });

  test('parseBatchSyncIds keeps ordinary empty confirmation semantics', () {
    expect(parseBatchSyncIds(null), isEmpty);
    expect(parseBatchSyncIds(<String, Object?>{}), isEmpty);
  });

  test('parseBatchSyncIds returns validated server UUIDs', () {
    expect(
      parseBatchSyncIds(<String, Object?>{
        'synced_ids': <String>['uuid-1', 'uuid-2'],
      }),
      <String>['uuid-1', 'uuid-2'],
    );
  });

  test('parseBatchSyncIds rejects malformed success payloads', () {
    expect(
      () => parseBatchSyncIds(<String, Object?>{
        'synced_ids': <Object>['uuid-1', 2],
      }),
      throwsA(isA<FormatException>()),
    );
  });

  group('D11 typed document undo status', () {
    const a = '00000000-0000-4000-8000-000000000001';
    const b = '00000000-0000-4000-8000-000000000002';
    const c = '00000000-0000-4000-8000-000000000003';
    final valid = <String, Object>{
      'patient_id': 12,
      'checked_ids': <String>[a, b],
      'undone_ids': <String>[a],
    };

    DocumentUndoStatus parse(Object? raw) => parseDocumentUndoStatus(
      raw,
      expectedPatientId: 12,
      requestedIds: <String>[a, b],
    );

    test('exact patient and UUID set returns only explicitly undone IDs', () {
      final receipt = parse(valid);
      expect(receipt.patientId, 12);
      expect(receipt.checkedIds, <String>{a, b});
      expect(receipt.undoneIds, <String>{a});
      expect(() => receipt.undoneIds.add(b), throwsUnsupportedError);
    });

    test('missing, malformed, foreign, or ambiguous receipts fail closed', () {
      final cases = <Object?>[
        null,
        <String, Object>{...valid, 'patient_id': 13},
        <String, Object>{...valid, 'patient_id': 12.0},
        <String, Object>{...valid, 'checked_ids': <String>[a]},
        <String, Object>{...valid, 'checked_ids': <String>[a, c]},
        <String, Object>{...valid, 'checked_ids': <String>[a, a]},
        <String, Object>{...valid, 'undone_ids': <String>[c]},
        <String, Object>{...valid, 'undone_ids': <String>[a, a]},
        <String, Object>{...valid, 'undone_ids': <Object>[1]},
        <String, Object>{'patient_id': 12, 'checked_ids': <String>[a, b]},
      ];
      for (final value in cases) {
        expect(() => parse(value), throwsFormatException);
      }
    });

    test('empty undone set is explicit and not proof of remote existence', () {
      expect(parse(<String, Object>{
        ...valid, 'undone_ids': <String>[],
      }).undoneIds, isEmpty);
    });

    test('invalid or duplicate request identity never passes preflight', () {
      for (final ids in <List<String>>[
        <String>[], <String>[a, a], <String>['bad'], List.filled(201, a),
      ]) {
        expect(() => documentUndoRequestIds(ids), throwsFormatException);
      }
    });
  });

}
