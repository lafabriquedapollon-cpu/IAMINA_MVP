import 'dart:convert';
import 'package:amina/core/domain/glucose_boundary_candidate.dart';
import 'package:amina/core/domain/glucose_quantity_storage_envelope.dart';
import 'package:amina/features/dashboard/widgets/add_log_sheet.dart'
    show classifyGlucoseEntrySafety;
import 'package:flutter_test/flutter_test.dart';

import '../../fixtures/d5_11_boundaries_fixture.dart';

const input = d5BoundaryFixtureJson;
void main() {
  test('shared exact partition, canonical v1 and precision probes', () {
    expect(input, isNotEmpty);
    final cases = jsonDecode(input) as List<dynamic>;
    expect(cases, hasLength(53));
    var accepted = 0;
    var wireCompatible = 0;
    var entryDivergences = 0;
    for (final c in cases) {
      final raw = c['raw'] as String;
      final unit = c['unit'] as String;
      final result = GlucoseBoundaryCandidate.fromToken(raw, unit);
      expect(result?.band, c['band'], reason: c['id'] as String);
      expect(result?.canonicalMgDl, c['exact'], reason: c['id'] as String);
      if (result != null) accepted++;
      final envelope = <String, Object?>{
        'version': 'v1', 'client_uuid': '12345678-1234-4234-9234-123456789abc',
        'original_value': raw, 'original_unit': unit,
        'provenance': 'user_entered', 'conversion_policy': 'glucose-molar-mass-v1',
      };
      if (c['v1'] == true) {
        final evidence = GlucoseQuantityStorageEnvelope.decode(
          expectedClientUuid: envelope['client_uuid']! as String, envelope: envelope)!;
        expect(GlucoseQuantityStorageEnvelope.encode(
          clientUuid: envelope['client_uuid']! as String, evidence: evidence), envelope);
        wireCompatible++;
      } else {
        expect(() => GlucoseQuantityStorageEnvelope.decode(
          expectedClientUuid: envelope['client_uuid']! as String, envelope: envelope),
          throwsFormatException, reason: c['id'] as String);
      }
      if (result != null && c['v1'] == false) {
        final expectedEntry = result.band == 'L2' ? 'level2Low'
            : result.band == 'L1' ? 'level1Low' : 'nonLow';
        if (classifyGlucoseEntrySafety(double.parse(result.canonicalMgDl)).name
            != expectedEntry) entryDivergences++;
      }
    }
    expect(wireCompatible, 34);
    expect(entryDivergences, 2);
    print('D5_11_DART_BOUNDARIES=PASS ' + cases.length.toString() +
        '; accepted=$accepted; wire_v1=$wireCompatible; non_v1_entry_divergences=$entryDivergences');
  });
}
