import '../../core/domain/glucose_quantity_evidence.dart';
import 'journal_read_contract_v1.dart';

/// Complete business payload v1. In-memory only; this codec neither opens nor
/// writes any store and does not create, verify or extend authorization.
/// Its input must be the complete DTO already supplied by the product.
final class JournalBusinessPayloadV1 {
  const JournalBusinessPayloadV1._();

  static Map<String, Object?> encode(JournalCompleteReadV1 row) {
    final e = row.evidence;
    if (!e.originalRawValue.isFinite) {
      throw const FormatException('Unsupported non-finite journal value');
    }
    final m = row.metadata;
    if (m.syncStatus == 'd5_candidate_local' && !e.hasExplicitSourceUnit) {
      throw const FormatException('Missing original D5 evidence');
    }
    final c = row.context;
    return Map.unmodifiable({
      'version': JournalCompleteReadV1.schemaVersion,
      'metadata': Map<String, Object?>.unmodifiable({
        'clientUuid': m.clientUuid,
        'createdAt': _time(m.createdAt),
        'loggedAt': m.loggedAt == null ? null : _time(m.loggedAt!),
        'source': m.source,
        'syncStatus': m.syncStatus,
      }),
      'evidence': Map<String, Object?>.unmodifiable({
        'originalRawValue': e.originalRawValue,
        'originalUnit': e.originalUnit?.ucumCode,
        'provenance': e.provenance.name,
      }),
      'context': Map<String, Object?>.unmodifiable({
        'insulinUnits': _finiteNullable(c.insulinUnits),
        'glycemicContext': c.glycemicContext,
        'mealType': c.mealType,
        'mealDescription': c.mealDescription,
        'mealItemsJson': c.mealItemsJson,
        'mealPortionsJson': c.mealPortionsJson,
        'fatigueLevel': c.fatigueLevel,
        'isSick': c.isSick,
        'isStressed': c.isStressed,
        'isTired': c.isTired,
        'isActive': c.isActive,
        'ramadanMode': c.ramadanMode,
        'sleepQuality': c.sleepQuality,
      }),
    });
  }

  static JournalCompleteReadV1 decode(Map<String, Object?> value) {
    _keys(value, const {'version', 'metadata', 'evidence', 'context'});
    if (value['version'] != JournalCompleteReadV1.schemaVersion ||
        value['version'] is! int) {
      throw const FormatException('Unsupported journal business version');
    }
    final m = _object(value['metadata']);
    _keys(m, const {'clientUuid', 'createdAt', 'loggedAt', 'source', 'syncStatus'});
    final e = _object(value['evidence']);
    _keys(e, const {'originalRawValue', 'originalUnit', 'provenance'});
    final c = _object(value['context']);
    _keys(c, const {
      'insulinUnits', 'glycemicContext', 'mealType', 'mealDescription',
      'mealItemsJson', 'mealPortionsJson', 'fatigueLevel', 'isSick',
      'isStressed', 'isTired', 'isActive', 'ramadanMode', 'sleepQuality',
    });
    final raw = _number(e['originalRawValue']);
    final unit = _nullable<String>(e['originalUnit']);
    final provenance = _required<String>(e['provenance']);
    final GlucoseQuantityEvidence evidence;
    if (provenance == GlucoseValueProvenance.userEntered.name) {
      final declared = GlucoseSourceUnit.fromExplicitUcumCode(unit);
      if (declared == null) throw const FormatException('Missing explicit unit');
      evidence = GlucoseQuantityEvidence.userEntry(
        originalValue: raw,
        declaredUnit: declared,
      );
    } else if (provenance == GlucoseValueProvenance.legacyUnknown.name &&
        unit == null) {
      evidence = GlucoseQuantityEvidence.unknownLegacy(storedValue: raw);
    } else {
      throw const FormatException('Unsupported journal evidence');
    }
    final syncStatus = _required<String>(m['syncStatus']);
    if (syncStatus == 'd5_candidate_local' && !evidence.hasExplicitSourceUnit) {
      throw const FormatException('Missing original D5 evidence');
    }
    return JournalCompleteReadV1(
      metadata: JournalReadMetadataV1(
        clientUuid: _required<String>(m['clientUuid']),
        createdAt: _readTime(m['createdAt']),
        loggedAt: m['loggedAt'] == null ? null : _readTime(m['loggedAt']),
        source: _required<String>(m['source']),
        syncStatus: syncStatus,
      ),
      evidence: evidence,
      context: JournalClinicalContextV1(
        insulinUnits: c['insulinUnits'] == null ? null : _number(c['insulinUnits']),
        glycemicContext: _nullable<String>(c['glycemicContext']),
        mealType: _nullable<String>(c['mealType']),
        mealDescription: _nullable<String>(c['mealDescription']),
        mealItemsJson: _nullable<String>(c['mealItemsJson']),
        mealPortionsJson: _nullable<String>(c['mealPortionsJson']),
        fatigueLevel: _nullable<int>(c['fatigueLevel']),
        isSick: _required<bool>(c['isSick']),
        isStressed: _required<bool>(c['isStressed']),
        isTired: _required<bool>(c['isTired']),
        isActive: _required<bool>(c['isActive']),
        ramadanMode: _required<bool>(c['ramadanMode']),
        sleepQuality: _nullable<String>(c['sleepQuality']),
      ),
    );
  }

  static Map<String, Object?> _time(DateTime value) =>
      Map.unmodifiable({
        'epochMicros': value.microsecondsSinceEpoch.toString(),
        'isUtc': value.isUtc,
      });

  static DateTime _readTime(Object? value) {
    final map = _object(value);
    _keys(map, const {'epochMicros', 'isUtc'});
    final text = _required<String>(map['epochMicros']);
    final micros = int.tryParse(text);
    if (micros == null || micros.toString() != text) {
      throw const FormatException('Invalid journal instant');
    }
    final result = DateTime.fromMicrosecondsSinceEpoch(
      micros,
      isUtc: _required<bool>(map['isUtc']),
    );
    if (result.microsecondsSinceEpoch != micros) {
      throw const FormatException('Unsupported journal instant');
    }
    return result;
  }

  static void _keys(Map<String, Object?> value, Set<String> expected) {
    if (value.length != expected.length || !expected.every(value.containsKey)) {
      throw const FormatException('Incomplete or unsupported journal business payload');
    }
  }

  static Map<String, Object?> _object(Object? value) {
    if (value is! Map<String, Object?>) {
      throw const FormatException('Invalid journal object');
    }
    return value;
  }

  static T _required<T>(Object? value) {
    if (value is! T) throw const FormatException('Invalid journal field type');
    return value;
  }

  static T? _nullable<T>(Object? value) =>
      value == null ? null : _required<T>(value);

  static double _number(Object? value) {
    if (value is! num || !value.isFinite) {
      throw const FormatException('Invalid journal numeric value');
    }
    // Integer inputs outside the cross-platform exact integer range are
    // ambiguous (particularly after JSON decoding on the web). Do not
    // silently round them into the double-valued product model.
    const maxSafeInteger = 9007199254740991;
    if (value is int && (value > maxSafeInteger || value < -maxSafeInteger)) {
      throw const FormatException('Unsupported journal integer precision');
    }
    final number = value.toDouble();
    if (!number.isFinite) throw const FormatException('Unsupported journal numeric range');
    return number;
  }

  static double? _finiteNullable(double? value) =>
      value == null ? null : _number(value);
}
