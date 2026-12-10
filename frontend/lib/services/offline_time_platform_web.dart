import 'dart:js_interop';

import 'package:web/web.dart' as web;

// No Date.now fallback for the monotonic source.
Duration Function() createMonotonicElapsedSource() {
  double sample() {
    if (web.document.hidden) throw StateError('Time continuity unavailable');
    final value = web.window.performance.now();
    if (!value.isFinite || value < 0) {
      throw StateError('Time continuity unavailable');
    }
    return value;
  }

  final start = sample();
  return () => Duration(microseconds: ((sample() - start) * 1000).floor());
}

// Independent browser lifecycle signals supplement Flutter notifications.
void Function()? watchBrowserContinuity(void Function() onLost) {
  final visibility = ((web.Event _) {
    if (web.document.hidden) onLost();
  }).toJS;
  final lost = ((web.Event _) { onLost(); }).toJS;
  void remove() {
    web.document.removeEventListener('visibilitychange', visibility);
    web.document.removeEventListener('freeze', lost);
    web.window.removeEventListener('pagehide', lost);
    web.window.removeEventListener('pageshow', lost);
  }

  try {
    web.document.addEventListener('visibilitychange', visibility);
    web.document.addEventListener('freeze', lost);
    web.window.addEventListener('pagehide', lost);
    web.window.addEventListener('pageshow', lost);
    return remove;
  } catch (_) {
    try { remove(); } catch (_) { /* observation remains unavailable */ }
    return null;
  }
}
