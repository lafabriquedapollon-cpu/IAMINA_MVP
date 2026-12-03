import 'habits_fixture.dart';

void check(bool condition, String message) {
  if (!condition) throw StateError(message);
  print('PASS $message');
}

void main() {
  final model = HabitsFixture();
  check(!model.enabled && model.habitual.isEmpty, 'default OFF');
  check(model.recent.isEmpty, 'history closed until requested');
  check(
    model.favorites.length == 1 && model.favorites.contains('rice'),
    'manual favorites available',
  );
  model.showHistory(true);
  check(
    model.recent.join(',') == 'rice,harira,baghrir,msemen',
    'explicit recent list in recency order',
  );
  check(model.habitual.isEmpty, 'opening history does not enable habits');
  model.toggleFavorite('baghrir');
  check(
    model.favorites.contains('baghrir') && !model.enabled,
    'manual favorite independent',
  );
  model.toggleFavorite('unknown');
  check(!model.favorites.contains('unknown'), 'unknown ID rejected');
  model.setEnabled(true);
  check(model.habitual.join(',') == 'harira,rice', 'frequency ranking');
  check(
    rankedHabits([
          ['rice'],
          ['harira'],
          ['rice'],
          ['harira'],
        ]).join(',') ==
        'rice,harira',
    'tie by recency',
  );
  check(
    rankedHabits([
      ['rice'],
      ['harira'],
    ]).isEmpty,
    'single observations excluded',
  );
  model.setEnabled(false);
  check(
    model.habitual.isEmpty && model.favorites.contains('baghrir'),
    'OFF hides habits and preserves manual favorites',
  );
  model.showHistory(false);
  check(model.recent.isEmpty, 'history closes independently');
  model.reset();
  check(
    !model.enabled &&
        model.recent.isEmpty &&
        model.habitual.isEmpty &&
        model.favorites.length == 1,
    'reset fixture',
  );
  check(
    HabitsFixture(before: true).habitual.isNotEmpty,
    'legacy behavior reconstruction shows automatic ranking',
  );
  check(HabitsFixture().habitual.isEmpty, 'fresh instance remains OFF');
  print('D10_FIXTURE_CONTRACT_PASS 15/15');
}
