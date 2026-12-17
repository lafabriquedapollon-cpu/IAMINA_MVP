import 'package:amina/core/domain/d5_glucose_confirmation_candidate.dart';
import 'package:amina/core/domain/glucose_quantity_storage_envelope.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  const uuid = '12345678-1234-4234-9234-123456789abc';
  D5GlucoseConfirmationCandidate? prepare(String text, String? unit) =>
      D5GlucoseConfirmationCandidate.prepare(text, unit);

  test('explicit decimal comma preserves numeric source and exact projection', () {
    final draft = prepare('7,83', 'mmol/L')!;
    expect(draft.originalValue, '7.83');
    expect(draft.originalUnit, 'mmol/L');
    expect(draft.canonicalMgDl, '141.0620697');
    final envelope = draft.confirmedEnvelope(
      clientUuid: uuid, confirmed: true, currentInput: '7,83',
      currentUnit: 'mmol/L',
    )!;
    expect(envelope, {
      'version': 'v1', 'client_uuid': uuid, 'original_value': '7.83',
      'original_unit': 'mmol/L', 'provenance': 'user_entered',
      'conversion_policy': 'glucose-molar-mass-v1',
    });
    expect(GlucoseQuantityStorageEnvelope.decode(
      expectedClientUuid: uuid, envelope: envelope,
    )!.originalRawValue, 7.83);
  });

  test('mg/dL source is not reinterpreted', () {
    final draft = prepare('126.53', 'mg/dL')!;
    expect(draft.canonicalMgDl, '126.53');
    expect(draft.originalUnit, 'mg/dL');
  });

  test('unit must be explicit and supported', () {
    for (final unit in [null, '', 'g/L', 'MG/DL', 'mmol']) {
      expect(prepare('70', unit), isNull);
    }
  });

  test('reject malformed numeric input and out-of-range source', () {
    for (final text in ['', 'NaN', 'Infinity', '0', '-70', '29.99', '600.01',
      '7,8,3', 'ma glycémie est 120']) {
      expect(prepare(text, 'mg/dL'), isNull, reason: text);
    }
  });

  test('reject precision collapse rather than manufacture original precision', () {
    expect(prepare('69.99999999999999999999999999', 'mg/dL'), isNull);
    expect(prepare('180.00000000000000000000000001', 'mg/dL'), isNull);
    expect(prepare('7.830', 'mmol/L')!.originalValue, '7.83');
  });

  test('no confirmation produces no envelope', () {
    final draft = prepare('7.83', 'mmol/L')!;
    expect(draft.confirmedEnvelope(clientUuid: uuid, confirmed: false,
      currentInput: '7.83', currentUnit: 'mmol/L'), isNull);
  });

  test('changed value or unit cannot reuse stale confirmation', () {
    final draft = prepare('7.83', 'mmol/L')!;
    for (final (text, unit) in [('7.84', 'mmol/L'), ('141', 'mg/dL'),
      ('7.83', 'mg/dL'), ('7.83', null)]) {
      expect(draft.confirmedEnvelope(clientUuid: uuid, confirmed: true,
        currentInput: text, currentUnit: unit), isNull);
    }
  });

  test('refuse missing, malformed or non-v4 identity', () {
    final draft = prepare('7.83', 'mmol/L')!;
    for (final id in ['', 'fixture', '12345678-1234-1234-9234-123456789abc',
      '$uuid\n']) {
      expect(draft.confirmedEnvelope(clientUuid: id, confirmed: true,
        currentInput: '7.83', currentUnit: 'mmol/L'), isNull);
    }
  });
}
