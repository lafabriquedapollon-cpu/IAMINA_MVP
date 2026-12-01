// D8-C QA-only. No patient account, network, persistence, AI or real sending.
// A free-text warning is not a guarantee of de-identification.
enum FeedbackCategory { usability, bug, suggestion, other }
enum FeedbackStage { editing, reviewing, simulated, retired }
enum Confirmation { simulated, denied }

enum FixtureOwner { a, b }
enum FixtureLanguage { fr, ar }

final class FeedbackContext {
  const FeedbackContext(this.owner, this.language, this.epoch);
  final FixtureOwner owner;
  final FixtureLanguage language;
  final int epoch;
}

// The exact reviewed content. No patient ID, health context, attachment, device
// metadata or inferred category; only a user-selected category and typed text.
final class FeedbackPreview {
  FeedbackPreview._(this.category, this.comment);
  final FeedbackCategory category;
  final String comment;
}

final class FeedbackFlow {
  FeedbackFlow(FeedbackContext context) : _context = context {
    if (context.epoch <= 0) throw ArgumentError('invalid fixture epoch');
  }

  FeedbackContext _context;
  FeedbackStage _stage = FeedbackStage.editing;
  FeedbackCategory? _category;
  String _comment = '';
  FeedbackPreview? _pending;

  FeedbackStage get stage => _stage;
  FeedbackCategory? get category => _category;
  String get comment => _comment;
  FeedbackPreview? get pending => _pending;
  static const maxScalars = 500;

  // Reject control characters (except LF), bidi overrides and isolates.
  // This is input hygiene only, not a PHI detector.
  static bool validComment(String text) {
    if (text.runes.length > maxScalars) return false;
    return !text.runes.any((n) =>
        (n < 32 && n != 10) ||
        (n >= 127 && n <= 159) ||
        (n >= 0x202A && n <= 0x202E) ||
        (n >= 0x2066 && n <= 0x2069) ||
        n == 0xFFFD);
  }

  bool get canReview => _stage == FeedbackStage.editing &&
      _category != null && validComment(_comment);

  bool edit({required FeedbackCategory? category, required String comment}) {
    if (_stage == FeedbackStage.retired || _stage == FeedbackStage.simulated) {
      return false;
    }
    _pending = null;
    _stage = FeedbackStage.editing;
    _category = category;
    // Refuse and clear invalid input rather than retain a previously approved
    // value or truncate silently. Caller must present the refusal.
    _comment = '';
    if (!validComment(comment)) {
      _category = null;
      return false;
    }
    _comment = comment;
    return true;
  }

  FeedbackPreview? review() {
    if (!canReview) return null;
    final snapshot = FeedbackPreview._(_category!, _comment);
    _pending = snapshot;
    _stage = FeedbackStage.reviewing;
    return snapshot;
  }

  Confirmation confirm(FeedbackPreview snapshot, {
    required FeedbackContext currentContext,
    required bool explicitlyConfirmed,
  }) {
    if (!identical(currentContext, _context)) {
      // A stale/mismatching authority cannot consume any content.
      retire();
      return Confirmation.denied;
    }
    if (!explicitlyConfirmed || _stage != FeedbackStage.reviewing ||
        !identical(snapshot, _pending)) {
      return Confirmation.denied;
    }
    // No sink or transport exists. Only mark a local simulation result.
    _clear();
    _stage = FeedbackStage.simulated;
    return Confirmation.simulated;
  }

  void cancelReview() {
    if (_stage != FeedbackStage.reviewing) return;
    _pending = null;
    _stage = FeedbackStage.editing;
  }

  void discard() {
    if (_stage == FeedbackStage.retired) return;
    _clear();
    _stage = FeedbackStage.editing;
  }

  // Every new session or locale receives a new context identity. A previous
  // context is never readmitted by this instance, even with matching values.
  void changeContext(FeedbackContext next) {
    if (_stage == FeedbackStage.retired || identical(next, _context)) return;
    if (next.epoch <= _context.epoch) {
      retire();
      return;
    }
    _clear();
    _context = next;
    _stage = FeedbackStage.editing;
  }

  void retire() {
    _clear();
    _stage = FeedbackStage.retired;
  }

  void _clear() {
    _pending = null;
    _category = null;
    _comment = '';
  }
}
