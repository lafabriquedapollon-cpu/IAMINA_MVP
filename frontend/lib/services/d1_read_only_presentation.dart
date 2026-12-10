// CONV-05C.2: read-only presentation bound to an admitted session.
// Not an admission issuer, patient identity source, or provisioning port.
import 'dart:async';

import '../core/domain/glucose_display_projection.dart';
import '../core/domain/glucose_quantity_evidence.dart';
import 'd1_runtime_admission.dart';

/// Owns a single display lifetime. A replacement record or session needs a
/// new instance. No raw key, database, sync, or mutation capability escapes.
/// Deadlines apply only while Dart can execute; suspended tabs must still
/// be cleared by the host lifecycle boundary.
final class D1ReadOnlyPresentation {
  D1ReadOnlyPresentation({
    required D1RuntimeSession session,
    required String uuid,
    required void Function() onChange,
  }) : _session = session, _uuid = uuid, _onChange = onChange {
    if (!session.isActive) throw const D1RuntimeAdmissionException();
    _watch = Timer.periodic(const Duration(seconds: 1), (_) {
      unawaited(confirmCurrent());
    });
    unawaited(session.locallyRetired.then((_) => _invalidate()));
  }

  final D1RuntimeSession _session;
  final String _uuid;
  final void Function() _onChange;
  Timer? _watch;
  GlucoseDisplayProjection? _display;
  bool _closed = false, _busy = false, _failed = false, _checking = false;
  int _generation = 0;

  bool get active => !_closed && _session.isActive;
  bool get busy => active && _busy;
  bool get failed => _failed;
  GlucoseDisplayProjection? get display => active ? _display : null;

  void _invalidate() {
    if (_closed) return;
    close();
    _failed = true;
    _onChange();
  }

  /// Synchronously remove local authority and stop polling. Durable cleanup
  /// is separate; its failure must never restore presentation authority.
  void close() {
    if (_closed) return;
    _closed = true;
    _generation++;
    _display = null;
    _busy = false;
    _watch?.cancel();
    _watch = null;
    unawaited(_session.retire().catchError((Object _) {}));
  }

  Future<void> read(GlucoseSourceUnit unit) async {
    if (_closed || _busy) return;
    if (!active) { _invalidate(); return; }
    final g = ++_generation;
    _display = null;
    _busy = true;
    _failed = false;
    _onChange();
    // The listener can close the presentation synchronously.
    if (!active || g != _generation) return;
    try {
      final value = await _session.readDisplay(_uuid, unit)
          .timeout(const Duration(seconds: 5));
      if (_closed || g != _generation) return;
      if (!active) { _invalidate(); return; }
      _display = value;
      _busy = false;
      _failed = value == null;
      _onChange();
    } catch (_) {
      if (!_closed && g == _generation) _invalidate();
    }
  }

  /// Poll even before the first read. A stalled authority check must not
  /// leave rendered evidence or open controls indefinitely.
  Future<void> confirmCurrent() async {
    if (_closed) return;
    if (!active) { _invalidate(); return; }
    if (_checking || _busy) return;
    _checking = true;
    try {
      await _session.confirmDisplayAuthority()
          .timeout(const Duration(seconds: 2));
      if (!_closed && !active) _invalidate();
    } catch (_) {
      if (!_closed) _invalidate();
    } finally {
      _checking = false;
    }
  }
}
