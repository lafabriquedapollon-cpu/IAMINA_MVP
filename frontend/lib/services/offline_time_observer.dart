import 'offline_freshness.dart';

/// A process-local observation, never an admission or a permission.
/// No restoration, renewal, network, storage, or wall-clock authority.
/// Lifecycle continuity must be established by the future composition.
final class OfflineTimeObservation {
  OfflineTimeObservation(this._elapsedSource);

  final Duration Function() _elapsedSource;
  Duration? _last;
  OfflineFreshness? _terminal;

  /// Call when continuity is lost, including suspension or detachment.
  void invalidateContinuity() {
    _terminal ??= OfflineFreshness.unknown;
  }

  OfflineFreshness observe() {
    final terminal = _terminal;
    if (terminal != null) return terminal;
    final Duration elapsed;
    try {
      elapsed = _elapsedSource();
    } catch (_) {
      invalidateContinuity();
      return _terminal!;
    }
    final last = _last;
    if (elapsed.isNegative || (last != null && elapsed < last)) {
      invalidateContinuity();
      return _terminal!;
    }
    _last = elapsed;
    final freshness = evaluateOfflineFreshness(elapsed);
    if (freshness != OfflineFreshness.withinCeiling) {
      _terminal = freshness;
    }
    return freshness;
  }
}

/// Starts only a stopwatch, not an authenticated session.
/// The future caller must bind the start to fresh server validation.
OfflineTimeObservation startProcessTimeObservation() {
  final clock = Stopwatch()..start();
  return OfflineTimeObservation(() => clock.elapsed);
}
