import '../core/domain/glucose_quantity_evidence.dart';
import '../features/journal/journal_business_payload_v1.dart';
import '../features/journal/journal_read_contract_v1.dart';
import 'd1_journal_runtime_contract.dart';

/// DTO-only translation for the internal, already-admitted product lease.
/// Does not acquire a lease or accept owner, key, grants, role or a raw handle.
/// The trusted bridge must serialize its OWN typed response, not user JSON.
final class D1JournalWireV1 {
  const D1JournalWireV1._();
  static const _maxSafe = 9007199254740991;
  static final _uuid = RegExp(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
  );
  static final _stamp = RegExp(
    r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$',
  );
  static final _micros = RegExp(r'^-?(0|[1-9][0-9]*)$');
  static Never _refuse() =>
      throw const FormatException('D1 journal transport refused');
  static void _check(bool value) {
    if (!value) _refuse();
  }
  static Map<String, Object?> _map(Object? value) {
    if (value is! Map<String, Object?>) _refuse();
    return value;
  }
  static String _string(Object? value) {
    if (value is! String) _refuse();
    return value;
  }
  static void _keys(Map<String, Object?> value, Set<String> keys) {
    _check(value.length == keys.length && keys.every(value.containsKey));
  }
  static String _id(Object? value) {
    final id = _string(value);
    _check(id.length == 36 && _uuid.hasMatch(id));
    return id;
  }
  static num _number(Object? value) {
    if (value is! num || !value.isFinite) _refuse();
    _check(!(value == 0 && value.isNegative));
    _check(value % 1 != 0 || value.abs() <= _maxSafe);
    return value;
  }
  static void _instant(Object? value) {
    final map = _map(value);
    _keys(map, const {'epochMicros', 'isUtc'});
    final text = _string(map['epochMicros']);
    _check(text.length <= 17 && text != '-0' && _micros.hasMatch(text));
    final micros = BigInt.tryParse(text);
    final max = BigInt.from(_maxSafe);
    _check(micros != null && micros >= -max && micros <= max);
    _check(map['isUtc'] is bool);
  }
  static JournalCompleteReadV1 _complete(Object? value, String uuid) {
    final payload = _map(value);
    // R2 Dart codec provides exact keys/types and original evidence invariants.
    final m = _map(payload['metadata']);
    _check(_id(m['clientUuid']) == uuid);
    _instant(m['createdAt']);
    if (m['loggedAt'] != null) _instant(m['loggedAt']);
    final e = _map(payload['evidence']);
    _number(e['originalRawValue']);
    final c = _map(payload['context']);
    if (c['insulinUnits'] != null) _number(c['insulinUnits']);
    if (c['fatigueLevel'] != null) {
      _check(c['fatigueLevel'] is int);
      _number(c['fatigueLevel']);
    }
    final row = JournalBusinessPayloadV1.decode(payload);
    // Every V2 complete row was created with explicit original unit.
    // Historical V1 remains partial; no inferred unit or invented context.
    _check(row.metadata.clientUuid == uuid && row.evidence.hasExplicitSourceUnit);
    return row;
  }

  static D1JournalReadResult decodeRead(Object? value, String requestedUuid) {
    final uuid = _id(requestedUuid);
    final data = _map(value);
    _check(_id(data['clientUuid']) == uuid);
    switch (data['format']) {
      case 'missing':
        _keys(data, const {'format', 'clientUuid'});
        return D1JournalMissing(uuid);
      case 'd1-reading-v1':
        _keys(data, const {'format', 'clientUuid', 'reading'});
        final reading = _map(data['reading']);
        _keys(reading, const {'uuid', 'originalValue', 'unit', 'provenance', 'recordedAt'});
        _check(_id(reading['uuid']) == uuid && reading['provenance'] == 'userEntered');
        final unit = GlucoseSourceUnit.fromExplicitUcumCode(_string(reading['unit']));
        if (unit == null) _refuse();
        final raw = reading['originalValue'];
        // V1 has no JS safe-integer limit, only finite positive evidence.
        if (raw is! num || !raw.isFinite || raw <= 0) _refuse();
        final stamp = _string(reading['recordedAt']);
        _check(stamp.length == 24 && _stamp.hasMatch(stamp));
        final at = DateTime.tryParse(stamp);
        if (at == null || !at.isUtc || at.toIso8601String() != stamp) _refuse();
        return D1JournalPartial(D1ReadingOnlyV1(
          uuid: uuid,
          evidence: GlucoseQuantityEvidence.userEntry(
            originalValue: raw.toDouble(), declaredUnit: unit),
          recordedAt: at,
        ));
      case 'journal-complete-v1':
        _keys(data, const {'format', 'clientUuid', 'entry'});
        return D1JournalFull(_complete(data['entry'], uuid));
      default:
        _refuse();
    }
  }

  /// Range-only command. The existing typed lease determines all authority.
  static Map<String, Object?> encodeMeasureQuery(int days, DateTime now) {
    _check(days == 0 || days == 7 || days == 30);
    final micros = now.microsecondsSinceEpoch.toString();
    _instant({'epochMicros': micros, 'isUtc': true});
    return {'days': days, 'nowMicros': micros};
  }

  static List<D1JournalMeasureV1> decodeMeasures(Object? value, {
    required int days, required DateTime now,
  }) {
    encodeMeasureQuery(days, now);
    if (value is! List || value.length > 2048) _refuse();
    final rows = <D1JournalMeasureV1>[];
    final seen = <String>{};
    final lower = now.subtract(Duration(days: days));
    for (final item in value) {
      final row = _map(item);
      _keys(row, const {'clientUuid', 'format', 'effectiveAt',
        'originalValue', 'unit', 'provenance'});
      final uuid = _id(row['clientUuid']);
      _check(seen.add(uuid) && row['provenance'] == 'userEntered');
      final unit = GlucoseSourceUnit.fromExplicitUcumCode(_string(row['unit']));
      if (unit == null) _refuse();
      final raw = row['originalValue'];
      if (raw is! num || !raw.isFinite || raw <= 0) _refuse();
      final DateTime at;
      final D1JournalMeasureFormatV1 format;
      switch (row['format']) {
        case 'd1-reading-v1':
          final stamp = _string(row['effectiveAt']);
          _check(stamp.length == 24 && _stamp.hasMatch(stamp));
          final parsed = DateTime.tryParse(stamp);
          if (parsed == null || !parsed.isUtc ||
              parsed.toIso8601String() != stamp) {
            _refuse();
          }
          at = parsed;
          format = D1JournalMeasureFormatV1.partialSource;
          break;
        case 'journal-complete-v1':
          _number(raw);
          final instant = _map(row['effectiveAt']);
          _instant(instant);
          at = DateTime.fromMicrosecondsSinceEpoch(
            int.parse(_string(instant['epochMicros'])),
            isUtc: instant['isUtc'] as bool,
          );
          format = D1JournalMeasureFormatV1.completeSource;
          break;
        default:
          _refuse();
      }
      _check(days == 0 || (!at.isBefore(lower) && !at.isAfter(now)));
      rows.add(D1JournalMeasureV1(
        clientUuid: uuid, effectiveAt: at, format: format,
        evidence: GlucoseQuantityEvidence.userEntry(
          originalValue: raw.toDouble(), declaredUnit: unit,
        ),
      ));
    }
    rows.sort((a, b) {
      final timeOrder = b.effectiveAt.compareTo(a.effectiveAt);
      return timeOrder != 0 ? timeOrder : a.clientUuid.compareTo(b.clientUuid);
    });
    return List<D1JournalMeasureV1>.unmodifiable(rows);
  }

  static D1JournalCreateReceipt decodeCreateReceipt(Object? value, String requestedUuid) {
    final uuid = _id(requestedUuid);
    final data = _map(value);
    _keys(data, const {'clientUuid', 'status'});
    _check(_id(data['clientUuid']) == uuid);
    final status = switch (data['status']) {
      'created' => D1JournalCreateStatus.created,
      'duplicateEquivalent' => D1JournalCreateStatus.duplicateEquivalent,
      'duplicateConflict' => D1JournalCreateStatus.duplicateConflict,
      _ => _refuse(),
    };
    return D1JournalCreateReceipt(clientUuid: uuid, status: status);
  }

  /// operationId comes ONLY from the established business command producer,
  /// not the UI, not a derived ID, not a new admission/grant.
  static Map<String, Object?> encodeCreate(JournalCompleteReadV1 entry,
      {required String operationId}) {
    final uuid = _id(entry.metadata.clientUuid);
    final operation = _id(operationId);
    final payload = JournalBusinessPayloadV1.encode(entry);
    _complete(payload, uuid);
    return Map.unmodifiable({
      'kind': 'insertComplete', 'id': operation, 'uuid': uuid, 'payload': payload,
    });
  }
}