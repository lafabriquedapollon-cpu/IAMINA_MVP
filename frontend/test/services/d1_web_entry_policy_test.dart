import 'package:amina/services/d1_cutover_policy.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('all 32 startup combinations preserve the Web guest boundary', () {
    for (var mask = 0; mask < 32; mask++) {
      final web = (mask & 1) != 0;
      final audit = (mask & 2) != 0;
      final cutover = (mask & 4) != 0;
      final synthetic = (mask & 8) != 0;
      final guest = (mask & 16) != 0;
      final legacyAllowed = !(cutover || synthetic || guest) &&
          (!web || audit);
      expect(requiresD1GuestEntry(
        isWeb: web,
        auditAllowed: audit,
        cutover: cutover,
        synthetic: synthetic,
        guest: guest,
      ), !legacyAllowed, reason: 'startup combination $mask');
    }
  });
}
