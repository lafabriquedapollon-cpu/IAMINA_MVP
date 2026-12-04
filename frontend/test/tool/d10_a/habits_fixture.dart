// QA-only, in-memory fixture. Not a consent record or runtime preference.
// Same count/recency ordering as the existing meal_capture_panel.dart.
List<String> rankedHabits(List<List<String>> newestFirst) {
  final counts = <String, int>{};
  final recency = <String, int>{};
  for (var index = 0; index < newestFirst.length; index++) {
    for (final id in newestFirst[index]) {
      counts[id] = (counts[id] ?? 0) + 1;
      recency.putIfAbsent(id, () => index);
    }
  }
  final ids = counts.keys.where((id) => counts[id]! >= 2).toList()
    ..sort((a, b) {
      final count = counts[b]!.compareTo(counts[a]!);
      if (count != 0) return count;
      return recency[a]!.compareTo(recency[b]!);
    });
  return List.unmodifiable(ids.take(6));
}

final class HabitsFixture {
  HabitsFixture({this.before = false});
  final bool before;
  static const history = <List<String>>[
    ['rice', 'harira'],
    ['baghrir', 'harira'],
    ['harira', 'rice'],
    ['msemen'],
  ];
  final _favorites = <String>{'rice'};
  static const catalogue = <String>['rice', 'harira', 'baghrir', 'msemen'];
  bool _enabled = false;
  bool _historyOpen = false;
  bool get enabled => _enabled;
  bool get historyOpen => before || _historyOpen;
  Set<String> get favorites => Set.unmodifiable(_favorites);
  List<String> get recent => historyOpen
      ? List.unmodifiable(history.expand((r) => r).toSet())
      : const [];
  List<String> get habitual =>
      before || _enabled ? rankedHabits(history) : const [];
  void toggleFavorite(String id) {
    if (!catalogue.contains(id)) return;
    if (!_favorites.add(id)) _favorites.remove(id);
  }

  void showHistory(bool value) => _historyOpen = value;
  void setEnabled(bool value) => _enabled = value;
  void reset() {
    _enabled = false;
    _historyOpen = false;
    _favorites
      ..clear()
      ..add('rice');
  }
}
