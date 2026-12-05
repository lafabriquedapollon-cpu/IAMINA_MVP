import 'dart:async';

import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/services/local_meal_personalization_store.dart';
import 'package:amina/services/meal_habits_controller.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';

class _Storage implements LocalMealPreferenceStorage {
  final values = <String, String>{};
  bool failRead = false;
  bool failWrite = false;
  Completer<void>? writeGate;
  Completer<void>? writeStarted;

  @override
  Future<String?> read(String key) async {
    if (failRead) throw StateError('read denied');
    return values[key];
  }

  @override
  Future<void> write(String key, String value) async {
    if (writeStarted case final started?) {
      if (!started.isCompleted) started.complete();
    }
    final gate = writeGate;
    if (gate != null) await gate.future;
    if (failWrite) throw StateError('write denied');
    values[key] = value;
  }
}

const declared = <String?>[
  '["harees"]', '["rfissa"]', '["moroccan_bread"]', '["whole_grain_bread"]',
  '["egg"]', '["msemen"]', '["baghrir"]', '["rice","rice"]', '["rice"]',
  '["fries","fries"]', 'invalid', null,
];

Future<void> waitUntil(bool Function() condition) async {
  for (var i = 0; i < 100; i++) {
    if (condition()) return;
    await Future<void>.delayed(const Duration(milliseconds: 2));
  }
  expect(condition(), isTrue, reason: 'asynchronous state did not settle');
}

void main() {
  late _Storage storage;
  late ValueNotifier<bool> admitted;
  final stores = <LocalMealPersonalizationStore>[];
  final controllers = <MealHabitsController>[];
  late int reads;
  late Set<String> excluded;
  late Future<List<String?>> Function() read;
  late LocalMealPersonalizationStore store;

  LocalMealPersonalizationStore open([int id = 734]) {
    final s = LocalMealPersonalizationStore(
      scope: PatientVaultScope.nativeDjango(id),
      admissionChanges: admitted,
      canUseVault: () => admitted.value,
      storage: storage,
    );
    stores.add(s);
    return s;
  }

  MealHabitsController controller({Duration refresh = const Duration(days: 1)}) {
    final c = MealHabitsController(
      store: store, isCurrent: () => admitted.value,
      foreground: true, refreshInterval: refresh,
      readDeclaredMeals: () { ++reads; return read(); },
      excludedIds: () => excluded,
    );
    controllers.add(c);
    return c;
  }

  setUp(() {
    storage = _Storage();
    admitted = ValueNotifier(true);
    reads = 0;
    excluded = {};
    read = () async => declared;
    store = open();
  });
  tearDown(() {
    for (final c in controllers.reversed) {
      c.dispose();
    }
    controllers.clear();
    for (final s in stores.reversed) {
      s.dispose();
    }
    stores.clear();
    admitted.dispose();
  });

  test('frequency counts records, excludes recent and favorites, rejects malformed IDs', () {
    expect(deriveFrequentFoods(declared, {}), ['rice']);
    expect(deriveFrequentFoods(declared, {'rice'}), isEmpty);
    expect(deriveFrequentFoods(['["rice","rice"]'], {}), isEmpty);
  });

  test('OFF preparation does not read declared history or write consent', () async {
    final c = controller();
    await waitUntil(() => c.canEnable);
    expect(c.phase, MealHabitsPhase.off);
    expect(reads, 0);
    expect(storage.values, isEmpty);
    expect(c.items, isEmpty);
    await c.enable();
    expect(c.phase, MealHabitsPhase.on);
    expect(c.items, ['rice']);
    expect(reads, 1);
    expect(store.hasLocalOptIn, isTrue);
  });

  test('challenge is owner-bound, consumed and cannot cross missed peer revoke', () async {
    final challenge = await store.prepareHabitsConsent();
    final peer = open();
    await expectLater(peer.enableWithConsent(challenge), throwsStateError);
    await peer.enableForSession();
    await peer.revoke();
    await expectLater(store.enableWithConsent(challenge), throwsStateError);
    expect(store.hasLocalOptIn, isFalse);
    expect(storage.values.values, contains('off-v1'));
    final fresh = await store.prepareHabitsConsent();
    await store.enableWithConsent(fresh);
    await expectLater(store.enableWithConsent(fresh), throwsStateError);
  });

  test('stale prepared UI click cannot activate after missed peer revoke', () async {
    final c = controller();
    await waitUntil(() => c.canEnable);
    final peer = open();
    await peer.enableForSession();
    await peer.revoke();
    await c.enable();
    expect(c.phase, MealHabitsPhase.unavailable);
    expect(c.items, isEmpty);
    expect(reads, 0);
    await c.retryPreparation();
    expect(c.canEnable, isTrue);
    expect(reads, 0);
    expect(store.hasLocalOptIn, isFalse);
  });

  test('withdrawal during asynchronous history read discards late result', () async {
    final c = controller();
    await waitUntil(() => c.canEnable);
    final pending = Completer<List<String?>>();
    final started = Completer<void>();
    read = () { started.complete(); return pending.future; };
    final activation = c.enable();
    await started.future;
    expect(c.items, isEmpty);
    await c.stop();
    expect(c.items, isEmpty);
    pending.complete(declared);
    await activation;
    expect(c.phase, MealHabitsPhase.off);
    expect(store.hasLocalOptIn, isFalse);
  });

  test('failed durable stop is explicit, retry does not re-enable', () async {
    final c = controller();
    await waitUntil(() => c.canEnable);
    await c.enable();
    storage.failWrite = true;
    final stop = c.stop();
    expect(c.items, isEmpty);
    expect(c.phase, MealHabitsPhase.stopping);
    await stop;
    expect(c.phase, MealHabitsPhase.stopUnconfirmed);
    expect(c.canEnable, isFalse);
    expect(store.hasLocalOptIn, isFalse);
    storage.failWrite = false;
    await c.stop();
    expect(c.phase, MealHabitsPhase.off);
    expect(c.canEnable, isTrue);
    expect(c.items, isEmpty);
  });

  test('failed stop survives changing panel within the same session', () async {
    final c = controller();
    await waitUntil(() => c.canEnable);
    await c.enable();
    storage.failWrite = true;
    await c.stop();
    expect(store.withdrawalUnconfirmed, isTrue);
    controllers.remove(c);
    c.dispose();
    final reopened = controller();
    await waitUntil(() => reopened.phase == MealHabitsPhase.stopUnconfirmed);
    expect(reopened.canEnable, isFalse);
    expect(reopened.items, isEmpty);
    await expectLater(store.prepareHabitsConsent(), throwsStateError);
    storage.failWrite = false;
    await reopened.stop();
    expect(reopened.canEnable, isTrue);
    expect(store.withdrawalUnconfirmed, isFalse);
    expect(store.hasLocalOptIn, isFalse);
  });

  test('foreground loss cancels in-flight activation; resume requires click', () async {
    final c = controller();
    await waitUntil(() => c.canEnable);
    storage.writeGate = Completer<void>();
    storage.writeStarted = Completer<void>();
    final activation = c.enable();
    await storage.writeStarted!.future;
    c.setForeground(false);
    expect(c.visible, isFalse);
    expect(c.items, isEmpty);
    storage.writeGate!.complete();
    await activation;
    expect(store.hasLocalOptIn, isFalse);
    c.setForeground(true);
    await waitUntil(() => c.canEnable);
    expect(reads, 0);
    expect(c.phase, MealHabitsPhase.off);
  });

  test('lost admission invalidates publication and selection', () async {
    final c = controller();
    await waitUntil(() => c.canEnable);
    await c.enable();
    admitted.value = false;
    expect(c.visible, isFalse);
    expect(c.items, isEmpty);
    var selected = false;
    await c.select('rice', () => selected = true);
    expect(selected, isFalse);
  });

  test('missed peer withdrawal cannot authorize a selection', () async {
    final c = controller();
    await waitUntil(() => c.canEnable);
    await c.enable();
    final peer = open();
    await peer.revoke();
    expect(store.hasLocalOptIn, isTrue); // Native stub drops peer callbacks.
    var selected = false;
    await c.select('rice', () => selected = true);
    expect(selected, isFalse);
    expect(c.items, isEmpty);
    expect(store.hasLocalOptIn, isFalse);
  });

  test('fresh read prevents selection after history correction', () async {
    final c = controller();
    await waitUntil(() => c.canEnable);
    await c.enable();
    read = () async => declared.where((raw) => !(raw?.contains('rice') ?? false)).toList();
    var selected = false;
    await c.select('rice', () => selected = true);
    expect(selected, isFalse);
    expect(c.items, isEmpty);
    expect(c.phase, MealHabitsPhase.on);
  });

  test('selection is explicit; favorite change hides duplicate', () async {
    final c = controller();
    await waitUntil(() => c.canEnable);
    await c.enable();
    var selected = 0;
    await c.select('rice', () { ++selected; });
    expect(selected, 1);
    excluded.add('rice');
    expect(c.items, isEmpty);
    await c.select('rice', () { ++selected; });
    expect(selected, 1);
  });

  test('foreground revalidation detects missed callback without user tap', () async {
    final c = controller(refresh: const Duration(milliseconds: 50));
    await waitUntil(() => c.canEnable);
    await c.enable();
    final peer = open();
    await peer.revoke();
    await waitUntil(() => !store.hasLocalOptIn && c.items.isEmpty);
    expect(c.items, isEmpty);
  });

  test('durable publication gate rejects stale generation even with cached ON', () async {
    await store.enableWithConsent(await store.prepareHabitsConsent());
    final peer = open();
    await peer.revoke();
    var published = false;
    expect(await store.commitVerifiedHabits(() => published = true), isFalse);
    expect(published, isFalse);
  });
}
