// Prepared D10 capture input boundary. No runtime wiring, persistence,
// consent grant, profiling, clinical decision, or network access.
enum D10CaptureKind { measurement, meal, sleepDeclaration }
enum D10CaptureSource { manual, voice, other }
enum D10SleepQuality { good, bad }

/// The UI must pass explicitly confirmed civil components and offset;
/// DateTime.now(), the device's current timezone and createdAt are not proof.
final class D10CaptureCandidate {
  const D10CaptureCandidate._(this.kind, this.eventId, this.civilStamp,
      this.instant, this.sleepQuality, this.recordId, this.source);

  final D10CaptureKind kind;
  final String eventId, civilStamp, recordId;
  final D10CaptureSource source;
  final DateTime instant;
  final D10SleepQuality? sleepQuality;

  static D10CaptureCandidate? confirm({
    required D10CaptureKind kind,
    required D10CaptureSource source,
    required String recordId,
    required String eventId,
    required bool confirmed,
    required int year,
    required int month,
    required int day,
    required int hour,
    required int minute,
    required int? offsetMinutes,
    required DateTime nowUtc,
    DateTime? authoritativeLoggedAt,
    D10SleepQuality? sleepQuality,
  }) {
    if (!confirmed || source == D10CaptureSource.other ||
        recordId.trim().isEmpty || eventId.trim().isEmpty ||
        !nowUtc.isUtc || offsetMinutes == null ||
        offsetMinutes.abs() > 840 || year < 1 || year > 9999 ||
        month < 1 || month > 12 || day < 1 || day > 31 ||
        hour < 0 || hour > 23 || minute < 0 || minute > 59) {
      return null;
    }
    final civil = DateTime.utc(year, month, day, hour, minute);
    if (civil.year != year || civil.month != month || civil.day != day) {
      return null;
    }
    final instant = civil.subtract(Duration(minutes: offsetMinutes));
    if (instant.isAfter(nowUtc)) return null;
    if (kind == D10CaptureKind.measurement) {
      if (eventId != recordId || authoritativeLoggedAt == null ||
          authoritativeLoggedAt.toUtc() != instant || sleepQuality != null) {
        return null;
      }
    } else if (eventId == recordId ||
        (kind == D10CaptureKind.sleepDeclaration) != (sleepQuality != null)) {
      return null;
    }
    String two(int n) => n.toString().padLeft(2, '0');
    final offset = offsetMinutes.abs();
    final zone = offset == 0
        ? 'Z'
        : '${offsetMinutes < 0 ? '-' : '+'}${two(offset ~/ 60)}:${two(offset % 60)}';
    final stamp = '${year.toString().padLeft(4, '0')}-${two(month)}-${two(day)}'
        'T${two(hour)}:${two(minute)}:00$zone';
    return D10CaptureCandidate._(kind, eventId, stamp, instant, sleepQuality, recordId, source);
  }
}

/// Proposed copy only. Do not display or persist as a grant before review,
/// storage/revocation qualification, and explicit purpose-specific consent.
final class D10HabitsNoticeCandidate {
  static const purpose = 'd10.local.explicit-habits';
  static const version = 'candidate-2026-12-15.1';
  static const notices = <String, String>{
    'fr': 'Si vous activez cette option, les heures de mesure et de repas et la qualité du sommeil que vous avez explicitement confirmées au cours des 90 derniers jours servent à afficher des habitudes descriptives dans votre coffre local. Aucun envoi pour cette analyse. Ce ne sont pas des conseils médicaux. Vous pouvez refuser, retirer votre accord ou masquer les habitudes. Le retrait efface les préférences de cette analyse, pas votre journal. L\'activation des aliments fréquents ne vaut pas accord pour cette analyse.',
    'en': 'If you enable this option, measurement times, meal times and sleep quality that you explicitly confirmed during the last 90 days are used to show descriptive habits in your local vault. No data is sent for this analysis. This is not medical advice. You can decline, withdraw consent or hide habits. Withdrawal clears preferences for this analysis, not your journal. Enabling frequent foods does not grant consent for this analysis.',
    'ar': 'إذا فعّلت هذا الخيار، تُستخدم أوقات القياس والوجبات وجودة النوم التي أكّدتها صراحةً خلال التسعين يومًا الماضية لعرض عادات وصفية في خزنتك المحلية. لا تُرسل أي بيانات لهذا التحليل. هذه ليست نصائح طبية. يمكنك الرفض أو سحب الموافقة أو إخفاء العادات. يمحو سحب الموافقة تفضيلات هذا التحليل، وليس سجلّك. تفعيل الأطعمة المتكررة لا يُعدّ موافقة على هذا التحليل.',
  };

  // Exact supported language only; no fallback to an unreviewed dialect.
  static String? textFor(String locale) => notices[locale];
}
