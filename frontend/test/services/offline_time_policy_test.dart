import 'package:amina/services/offline_freshness.dart';
import 'package:amina/services/offline_time_observer.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  const within = OfflineFreshness.withinCeiling;
  const unknown = OfflineFreshness.unknown;
  const expired = OfflineFreshness.expired;

  group('24h observation ceiling (not admission)', () {
    test('unknown and negative elapsed are unknown', () {
      expect(evaluateOfflineFreshness(null), unknown);
      expect(
        evaluateOfflineFreshness(const Duration(microseconds: -1)),
        unknown,
      );
    });
    test('strict microsecond boundary', () {
      expect(evaluateOfflineFreshness(Duration.zero), within);
      expect(
        evaluateOfflineFreshness(
          const Duration(hours: 24) - const Duration(microseconds: 1),
        ),
        within,
      );
      expect(evaluateOfflineFreshness(const Duration(hours: 24)), expired);
      expect(
        evaluateOfflineFreshness(const Duration(hours: 24, microseconds: 1)),
        expired,
      );
    });
    for (var hour = 0; hour <= 48; hour++) {
      test('hour $hour', () {
        expect(
          evaluateOfflineFreshness(Duration(hours: hour)),
          hour < 24 ? within : expired,
        );
      });
    }
  });

  group('process-local observation (not admission)', () {
    test('expiry cannot be renewed', () {
      var time = const Duration(hours: 23);
      final observation = OfflineTimeObservation(() => time);
      expect(observation.observe(), within);
      time = const Duration(hours: 24);
      expect(observation.observe(), expired);
      time = Duration.zero;
      expect(observation.observe(), expired);
      observation.invalidateContinuity();
      expect(observation.observe(), expired);
    });
    test('regression is terminal', () {
      var time = const Duration(hours: 1);
      final observation = OfflineTimeObservation(() => time);
      expect(observation.observe(), within);
      time = const Duration(hours: 2);
      expect(observation.observe(), within);
      time = Duration.zero;
      expect(observation.observe(), unknown);
      time = const Duration(hours: 3);
      expect(observation.observe(), unknown);
    });
    test('negative first sample is terminal', () {
      var time = const Duration(microseconds: -1);
      final observation = OfflineTimeObservation(() => time);
      expect(observation.observe(), unknown);
      time = Duration.zero;
      expect(observation.observe(), unknown);
    });
    test('source exception is terminal', () {
      var broken = true;
      final observation = OfflineTimeObservation(() {
        if (broken) throw StateError('test clock');
        return Duration.zero;
      });
      expect(observation.observe(), unknown);
      broken = false;
      expect(observation.observe(), unknown);
    });
    test('simulated lifecycle loss and resume cannot renew', () {
      var time = const Duration(minutes: 1);
      final observation = OfflineTimeObservation(() => time);
      expect(observation.observe(), within);
      observation.invalidateContinuity();
      time = const Duration(minutes: 2);
      expect(observation.observe(), unknown);
      observation.invalidateContinuity();
      expect(observation.observe(), unknown);
    });
    test('invalidation before first observation', () {
      final observation = OfflineTimeObservation(() => Duration.zero);
      observation.invalidateContinuity();
      expect(observation.observe(), unknown);
    });
    test('long elapsed gap expires', () {
      var time = const Duration(hours: 23);
      final observation = OfflineTimeObservation(() => time);
      expect(observation.observe(), within);
      time = const Duration(hours: 25);
      expect(observation.observe(), expired);
    });
    test('native foreground stopwatch smoke', () {
      final observation = startProcessTimeObservation();
      expect(observation.observe(), within);
      observation.invalidateContinuity();
      expect(observation.observe(), unknown);
    });
  });
}
