// Native contract tests have no browser peer contexts.
final class MealRevocationSignal {
  MealRevocationSignal(String namespace, void Function() onStop);
  bool get available => true;
  void stop() {}
  void close() {}
}
