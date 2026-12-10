import 'offline_freshness.dart';
import 'offline_time_platform_stub.dart'
    if (dart.library.js_interop) 'offline_time_platform_web.dart' as platform;


/// A process-local observation, never an admission or a permission.
/// No restoration, renewal, network, storage, or wall-clock authority.
/// Lifecycle continuity must be established by the future composition.
final class OfflineTimeObservation {
  OfflineTimeObservation(this._elapsedSource) : _wallElapsed = null;

  // The wall clock is only a veto, never a source of fresh authority.
  OfflineTimeObservation.guarded(this._elapsedSource, this._wallElapsed)
      : _last = Duration.zero, _lastWall = Duration.zero;

  final Duration Function() _elapsedSource;
  final Duration Function()? _wallElapsed;
  Duration? _last;
  Duration? _lastWall;
  static const _maxSampleGap = Duration(seconds: 10);
  static const _maxClockDisagreement = Duration(seconds: 2);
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
    final wallSource = _wallElapsed;
    if (wallSource != null) {
      try {
        final wall = wallSource();
        final previousWall = _lastWall!;
        final previousElapsed = last!;
        // A wall-clock jump, undercounted suspension or observation gap
        // cannot extend the window. Even a benign discontinuity requires
        // a new server validation. Never renew from either clock.
        if (wall.isNegative || wall < previousWall ||
            wall - previousWall > _maxSampleGap ||
            elapsed - previousElapsed > _maxSampleGap ||
            (wall - elapsed).abs() > _maxClockDisagreement) {
          invalidateContinuity();
          return _terminal!;
        }
        _lastWall = wall;
        if (wall >= offlineFreshnessCeiling) {
          _terminal = OfflineFreshness.expired;
          return _terminal!;
        }
      } catch (_) {
        invalidateContinuity();
        return _terminal!;
      }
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
  try {
    final monotonic = platform.createMonotonicElapsedSource();
    final startWall = DateTime.now().toUtc();
    return OfflineTimeObservation.guarded(
      monotonic, () => DateTime.now().toUtc().difference(startWall),
    );
  } catch (_) {
    return OfflineTimeObservation(() => Duration.zero)..invalidateContinuity();
  }
}
