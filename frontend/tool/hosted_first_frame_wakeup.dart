// Synthetic hosted review only. Preserve the engine's raster completion gate.
import 'dart:async';

/// Ask the scheduler for a small, bounded number of additional frames so a
/// quiet web renderer has an opportunity to deliver its pending frame timings.
/// Never completes the raster witness itself and never restarts the engine.
Future<void> awaitHostedFirstFrame({
  required Future<void> rasterized,
  required void Function(int attempt) requestFrame,
}) async {
  var attempts = 0;
  final timer = Timer.periodic(const Duration(milliseconds: 200), (timer) {
    attempts += 1;
    if (attempts == 5) timer.cancel();
    requestFrame(attempts);
  });
  try {
    await rasterized;
  } finally {
    timer.cancel();
  }
}
