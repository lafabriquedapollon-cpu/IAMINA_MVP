// Native test/development clock. IAMINA's qualified product surface is Web.
Duration Function() createMonotonicElapsedSource() {
  final clock = Stopwatch()..start();
  return () => clock.elapsed;
}

void Function()? watchBrowserContinuity(void Function() onLost) => null;
