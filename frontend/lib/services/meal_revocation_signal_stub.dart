// Native contract tests have no browser peer contexts.
final class MealRevocationSignal {
  MealRevocationSignal(String namespace, void Function() onStop);
  bool get available => true;
  Future<T> exclusive<T>(Future<T> Function() work) => work();
  Future<T> exclusiveFavorites<T>(Future<T> Function() work) => work();
  void stop() {}
  void close() {}
}
