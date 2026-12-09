/// Proposed 24h offline freshness ceiling, not an admission authority.
/// elapsed must be measured from the last successful server validation.
/// The caller must establish reliable elapsed time across the active process.
enum OfflineFreshness { withinCeiling, expired, unknown }

const offlineFreshnessCeiling = Duration(hours: 24);

OfflineFreshness evaluateOfflineFreshness(Duration? elapsed) {
  if (elapsed == null || elapsed.isNegative) {
    return OfflineFreshness.unknown;
  }
  return elapsed >= offlineFreshnessCeiling
      ? OfflineFreshness.expired
      : OfflineFreshness.withinCeiling;
}
