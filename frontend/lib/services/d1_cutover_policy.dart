/// Explicit candidate build switch, not proof of encrypted storage.
/// Old builds cannot be fenced by this client-side switch. Do not activate
/// the clinical runtime until the durable vault and admission are qualified.
const bool kD1CutoverCandidate = bool.fromEnvironment(
  'IAMINA_D1_CUTOVER_CANDIDATE',
  defaultValue: false,
);

/// Additional explicit opt-in for the isolated product-entry qualification.
const bool kD1SyntheticEntryCandidate = bool.fromEnvironment(
  'IAMINA_D1_SYNTHETIC_ENTRY', defaultValue: false,
);

/// Called before driftDatabase constructs any persistent legacy executor.
/// The synthetic memory-only constructor remains available to isolated probes.
String requireD1LegacyDatabaseAllowed(String name) {
  if (kD1CutoverCandidate || kD1SyntheticEntryCandidate) {
    throw StateError('Legacy database blocked during encrypted vault cutover');
  }
  return name;
}

// Normal Web builds stay guest-only until account admission is qualified.
// Only the existing explicitly compiled loopback audit policy may select
// the legacy visual-audit composition. Explicit guest flags always win.
bool requiresD1GuestEntry({
  required bool isWeb,
  required bool auditAllowed,
  required bool cutover,
  required bool synthetic,
  required bool guest,
}) => (isWeb && !auditAllowed) || cutover || synthetic || guest;
