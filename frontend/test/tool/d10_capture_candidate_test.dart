import '../../lib/core/domain/d10_capture_candidate.dart';
import 'd10_r1_r4/reference.dart' as oracle;

void main() {
  final now = DateTime.utc(2026, 12, 15, 12);
  var checks = 0;
  void check(bool value, String label) {
    if (!value) throw StateError(label);
    checks++;
  }
  D10CaptureCandidate? make({
    D10CaptureKind kind = D10CaptureKind.meal,
    D10CaptureSource source = D10CaptureSource.manual,
    String record = 'r1',
    String event = 'm1',
    bool confirmed = true,
    int year = 2026,
    int month = 12,
    int day = 15,
    int hour = 10,
    int minute = 30,
    int? offset = 60,
    DateTime? logged,
    D10SleepQuality? sleep,
    DateTime? clock,
  }) => D10CaptureCandidate.confirm(
    kind: kind, source: source, recordId: record, eventId: event,
    confirmed: confirmed, year: year, month: month, day: day, hour: hour,
    minute: minute, offsetMinutes: offset, nowUtc: clock ?? now,
    authoritativeLoggedAt: logged, sleepQuality: sleep,
  );

  final meal = make()!;
  check(meal.civilStamp == '2026-12-15T10:30:00+01:00', 'civil stamp');
  check(meal.instant == DateTime.utc(2026, 12, 15, 9, 30), 'UTC instant');
  check(make(confirmed: false) == null, 'unconfirmed');
  check(make(offset: null) == null, 'unknown offset');
  check(make(source: D10CaptureSource.other) == null, 'unsupported source');
  check(make(source: D10CaptureSource.voice) != null, 'explicit voice');
  check(make(event: 'r1') == null, 'meal cannot use measurement identity');
  check(make(event: ' ') == null, 'empty event');
  check(make(record: '') == null, 'empty record');
  check(make(year: 0) == null, 'invalid year');
  check(make(month: 13) == null, 'invalid month');
  check(make(day: 0) == null, 'invalid day');
  check(make(month: 2, day: 30) == null, 'normalized invalid date');
  check(make(year: 2024, month: 2, day: 29) != null, 'valid leap date');
  check(make(hour: 24) == null, 'invalid hour');
  check(make(minute: 60) == null, 'invalid minute');
  check(make(offset: 841) == null, 'offset above limit');
  check(make(offset: -841) == null, 'offset below limit');
  check(make(hour: 14) == null, 'future instant');
  check(make(clock: DateTime(2026, 12, 15, 12)) == null, 'non UTC clock');
  check(make(offset: 0)!.civilStamp.endsWith('Z'), 'zero offset');
  check(make(offset: -90)!.instant == now, 'negative offset and boundary');
  final measurement = make(kind: D10CaptureKind.measurement, event: 'r1',
      logged: meal.instant);
  check(measurement != null, 'measurement matches authority');
  check(make(kind: D10CaptureKind.measurement, event: 'r1') == null, 'missing measurement');
  check(make(kind: D10CaptureKind.measurement, event: 'r1',
      logged: now) == null, 'mismatched measurement');
  check(make(kind: D10CaptureKind.measurement, logged: meal.instant) == null, 'wrong measurement identity');
  check(make(kind: D10CaptureKind.measurement, event: 'r1',
      logged: meal.instant, sleep: D10SleepQuality.good) == null, 'measurement sleep prohibited');
  check(make(sleep: D10SleepQuality.bad) == null, 'meal sleep prohibited');
  check(make(kind: D10CaptureKind.sleepDeclaration) == null, 'missing sleep unknown');
  check(make(kind: D10CaptureKind.sleepDeclaration,
      sleep: D10SleepQuality.good) != null, 'explicit good');
  check(make(kind: D10CaptureKind.sleepDeclaration,
      sleep: D10SleepQuality.bad) != null, 'explicit bad');
  check(make(kind: D10CaptureKind.sleepDeclaration, event: 'r1',
      sleep: D10SleepQuality.good) == null, 'sleep independent identity');

  // Compare the candidate's civil serialization with the unchanged oracle.
  for (final offset in [-840, -330, -60, 0, 60, 345, 840]) {
    final value = make(day: 14, offset: offset)!;
    final parsed = oracle.civilTime(value.civilStamp);
    check(parsed != null && parsed.utc == value.instant &&
        parsed.day == '2026-12-14' && parsed.hour == 10, 'oracle offset $offset');
  }
  check(D10HabitsNoticeCandidate.purpose == 'd10.local.explicit-habits', 'separate purpose');
  check(D10HabitsNoticeCandidate.notices.keys.toSet().containsAll(['fr', 'en', 'ar']) &&
      D10HabitsNoticeCandidate.notices.length == 3, 'three exact locales');
  check(D10HabitsNoticeCandidate.textFor('ar-MA') == null, 'unreviewed dialect denied');
  check(D10HabitsNoticeCandidate.textFor('es') == null, 'unsupported locale denied');
  check(D10HabitsNoticeCandidate.notices.values.every((s) => s.length > 150), 'complete draft copy');
  print('D10_CAPTURE_CANDIDATE_PASS $checks');
}
