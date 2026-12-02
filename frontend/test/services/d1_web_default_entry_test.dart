import 'package:amina/features/navigation/d2_guest_entry.dart';
import 'package:amina/main.dart' as app;
import 'package:amina/services/audit_access_policy.dart';
import 'package:amina/services/d1_cutover_policy.dart';
import 'package:amina/services/patient_vault_app_host.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('ordinary Web main enters guest without any admission flags',
      (tester) async {
    expect(kIsWeb, isTrue);
    expect(kD1CutoverCandidate, isFalse);
    expect(kD1SyntheticEntryCandidate, isFalse);
    expect(AuditAccessPolicy.compiledIn, isFalse);
    expect(const bool.fromEnvironment('IAMINA_D2_GUEST_CANDIDATE'), isFalse);
    await app.main();
    await tester.pumpAndSettle();
    expect(find.byType(D2GuestEntry), findsOneWidget);
    expect(find.byType(PatientVaultAppHost), findsNothing);
    expect(find.byKey(const Key('d2-guest-section')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('d2-guest-action:/ajouter')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('d2-submit')), findsNothing);
    expect(find.byType(PatientVaultAppHost), findsNothing);
    await tester.tap(find.byKey(const Key('d2-cancel')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('d2-guest-section')), findsOneWidget);
  }, skip: !kIsWeb);
}
