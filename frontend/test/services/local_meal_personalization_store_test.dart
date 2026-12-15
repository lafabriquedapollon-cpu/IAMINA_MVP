import 'dart:async';

import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/services/auth_epoch.dart';
import 'package:amina/services/local_meal_personalization_store.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';

class MemoryStorage implements LocalMealPreferenceStorage {
  final values = <String, String>{};
  bool failRead = false;
  bool failWrite = false;
  bool dropReceiptWrites = false;
  Completer<void>? readGate;
  Completer<void>? writeGate;
  final readStarted = Completer<void>();
  final writeStarted = Completer<void>();

  @override
  Future<String?> read(String key) async {
    if (!readStarted.isCompleted) readStarted.complete();
    await readGate?.future;
    if (failRead) throw StateError('read failed');
    return values[key];
  }

  @override
  Future<void> write(String key, String value) async {
    if (!writeStarted.isCompleted) writeStarted.complete();
    await writeGate?.future;
    if (failWrite) throw StateError('write failed');
    if (dropReceiptWrites && key.startsWith('iamina.local_meal_habits.receipt.')) {
      return; // Simulate successful completion without persistence.
    }
    values[key] = value;
  }
}

void main() {
  late MemoryStorage storage;
  late ValueNotifier<bool> admission;
  final stores = <LocalMealPersonalizationStore>[];

  LocalMealPersonalizationStore open(int id) {
    final store = LocalMealPersonalizationStore(
      scope: PatientVaultScope.nativeDjango(id),
      admissionChanges: admission,
      canUseVault: () => admission.value,
      storage: storage,
    );
    stores.add(store);
    return store;
  }

  setUp(() {
    storage = MemoryStorage();
    admission = ValueNotifier(true);
  });
  tearDown(() {
    for (final store in stores) {
      store.dispose();
    }
    stores.clear();
    admission.dispose();
  });

  test('A B A favorites isolated, legacy unchanged, new session OFF', () async {
    storage.values['iamina.meal_food_favorites.v1'] = '["harira"]';
    final a = open(734);
    expect(await a.load(), isEmpty);
    await a.addFavorite('rice');
    await expectLater(a.addFavorite('not-a-food'), throwsArgumentError);
    await a.enableForSession();
    expect(a.hasLocalOptIn, isTrue);
    AuthEpoch.advance();
    final b = open(812);
    expect(a.hasLocalOptIn, isFalse);
    expect(await b.load(), isEmpty);
    expect(b.hasLocalOptIn, isFalse);
    await b.addFavorite('baghrir');
    AuthEpoch.advance();
    final again = open(734);
    expect(await again.load(), {'rice'});
    expect(again.hasLocalOptIn, isFalse);
    expect(storage.values['iamina.meal_food_favorites.v1'], '["harira"]');
  });

  test('audit and denied admission cannot construct repository', () {
    LocalMealPersonalizationStore candidate(PatientVaultScope scope) =>
        LocalMealPersonalizationStore(
          scope: scope, admissionChanges: admission,
          canUseVault: () => admission.value, storage: storage,
        );
    expect(() => candidate(PatientVaultScope.auditOnly()), throwsStateError);
    admission.value = false;
    expect(() => candidate(PatientVaultScope.nativeDjango(734)), throwsStateError);
    expect(storage.values, isEmpty);
  });

  test('lock retirement is terminal even after unlock', () async {
    final a = open(734);
    await a.enableForSession();
    admission.value = false;
    expect(a.hasLocalOptIn, isFalse);
    admission.value = true;
    expect(a.hasLocalOptIn, isFalse);
    await expectLater(a.load(), throwsStateError);
    expect(open(734).hasLocalOptIn, isFalse);
  });

  test('malformed favorites and arbitrary persisted ON never activate', () async {
    storage.values['iamina.meal_food_favorites.v2.amina_vault_v1_native_734'] = '{';
    storage.values['iamina.local_meal_habits.receipt.v1.amina_vault_v1_native_734'] =
        'session-opt-in-v1';
    final a = open(734);
    expect(await a.load(), isEmpty);
    expect(a.hasLocalOptIn, isFalse);
  });

  test('read and enable failure do not grant consent', () async {
    final a = open(734);
    storage.failRead = true;
    await expectLater(a.load(), throwsStateError);
    storage.failWrite = true;
    await expectLater(a.enableForSession(), throwsStateError);
    expect(a.hasLocalOptIn, isFalse);
  });

  test('D10 receipt: silent consent write denies activation', () async {
    final a = open(734);
    final challenge = await a.prepareHabitsConsent();
    storage.dropReceiptWrites = true;
    await expectLater(a.enableWithConsent(challenge), throwsStateError);
    expect(a.hasLocalOptIn, isFalse);
    var read = false;
    expect(await a.withVerifiedHabits(() async {
      read = true;
      return 'derived';
    }), isNull);
    expect(read, isFalse);
    storage.dropReceiptWrites = false;
    await a.enableWithConsent(await a.prepareHabitsConsent());
    expect(await a.verifyHabitsEnabled(), isTrue);
  });

  test('D10 receipt: silent withdrawal write remains unconfirmed', () async {
    final a = open(734);
    final peer = open(734);
    await a.addFavorite('rice');
    await a.enableWithConsent(await a.prepareHabitsConsent());
    await peer.enableWithConsent(await peer.prepareHabitsConsent());
    storage.dropReceiptWrites = true;
    final stop = a.revoke();
    expect(a.hasLocalOptIn, isFalse);
    await expectLater(stop, throwsStateError);
    expect(a.withdrawalUnconfirmed, isTrue);
    expect(await peer.verifyHabitsEnabled(), isFalse);
    await expectLater(a.prepareHabitsConsent(), throwsStateError);
    expect(await a.load(), {'rice'});
    storage.dropReceiptWrites = false;
    await a.revoke();
    expect(a.withdrawalUnconfirmed, isFalse);
    expect(a.hasLocalOptIn, isFalse);
    expect(await a.load(), {'rice'});
  });

  test('failed revoke stops immediately and new session stays OFF', () async {
    final a = open(734);
    await a.enableForSession();
    storage.failWrite = true;
    final revocation = a.revoke();
    expect(a.hasLocalOptIn, isFalse);
    await expectLater(revocation, throwsStateError);
    AuthEpoch.advance();
    expect(open(734).hasLocalOptIn, isFalse);
  });

  test('late A read is rejected across A B A', () async {
    final a = open(734);
    storage.readGate = Completer<void>();
    final pending = expectLater(a.load(), throwsStateError);
    await storage.readStarted.future;
    AuthEpoch.advance();
    final b = open(812);
    AuthEpoch.advance();
    final again = open(734);
    storage.readGate!.complete();
    await pending;
    expect(b.hasLocalOptIn, isFalse);
    expect(await again.load(), isEmpty);
  });

  test('revoke supersedes an in-flight enable', () async {
    final a = open(734);
    storage.writeGate = Completer<void>();
    final pending = expectLater(a.enableForSession(), throwsStateError);
    await storage.writeStarted.future;
    final revocation = a.revoke();
    expect(a.hasLocalOptIn, isFalse);
    storage.writeGate!.complete();
    await pending;
    await revocation;
    expect(a.hasLocalOptIn, isFalse);
    expect(storage.values.values, contains('off-v1'));
  });

  test('late write stays scoped and new A reads after queued A write', () async {
    final a = open(734);
    storage.writeGate = Completer<void>();
    final pending = expectLater(a.addFavorite('rice'), throwsStateError);
    await storage.writeStarted.future;
    AuthEpoch.advance();
    final b = open(812);
    final bRead = b.load();
    storage.writeGate!.complete();
    await pending;
    expect(await bRead, isEmpty);
    AuthEpoch.advance();
    expect(await open(734).load(), {'rice'});
  });

  test('missed peer stop is denied by durable generation', () async {
    final a = open(734);
    final peer = open(734);
    await a.enableForSession();
    await peer.enableForSession();
    expect(await peer.verifyHabitsEnabled(), isTrue);
    await a.revoke();
    expect(peer.hasLocalOptIn, isTrue);
    expect(await peer.verifyHabitsEnabled(), isFalse);
    expect(peer.hasLocalOptIn, isFalse);
  });

  test('missing or corrupt generation and read failure deny local grant', () async {
    final a = open(734);
    const key = 'iamina.local_meal_habits.revocation.v1.amina_vault_v1_native_734';
    await a.enableForSession();
    storage.values.remove(key);
    expect(await a.verifyHabitsEnabled(), isFalse);
    await a.enableForSession();
    storage.values[key] = 'invalid';
    expect(await a.verifyHabitsEnabled(), isFalse);
    await expectLater(a.enableForSession(), throwsStateError);
    storage.values.remove(key);
    await a.enableForSession();
    storage.failRead = true;
    expect(await a.verifyHabitsEnabled(), isFalse);
  });

  test('revocation during derivation prevents result publication', () async {
    final a = open(734);
    final peer = open(734);
    await a.enableForSession();
    final started = Completer<void>();
    final finish = Completer<void>();
    final result = a.withVerifiedHabits(() async {
      started.complete();
      await finish.future;
      return 'derived';
    });
    await started.future;
    await peer.revoke();
    finish.complete();
    expect(await result, isNull);
  });

  test('different owner generation does not revoke a valid grant', () async {
    final a = open(734);
    final b = open(812);
    await a.enableForSession();
    await b.enableForSession();
    await a.revoke();
    expect(await b.verifyHabitsEnabled(), isTrue);
  });

  test('concurrent independent additions survive across instances', () async {
    final a = open(734);
    final peer = open(734);
    await Future.wait([a.addFavorite('rice'), peer.addFavorite('baghrir')]);
    expect(await a.load(), {'rice', 'baghrir'});
    expect(await peer.load(), {'rice', 'baghrir'});
    expect(a.hasLocalOptIn, isFalse);
  });

  test('concurrent removal and addition preserve explicit intent', () async {
    final a = open(734);
    final peer = open(734);
    await a.addFavorite('rice');
    await a.addFavorite('baghrir');
    await Future.wait([a.removeFavorite('baghrir'), peer.addFavorite('msemen')]);
    expect(await a.load(), {'rice', 'msemen'});
    await peer.removeFavorite('baghrir');
    await a.addFavorite('rice');
    expect(await peer.load(), {'rice', 'msemen'});
  });

  test('mutation failures do not overwrite corrupt or existing favorites', () async {
    final a = open(734);
    const key = 'iamina.meal_food_favorites.v2.amina_vault_v1_native_734';
    storage.values[key] = '{';
    await expectLater(a.addFavorite('rice'), throwsFormatException);
    expect(storage.values[key], '{');
    storage.values[key] = '["rice"]';
    storage.failRead = true;
    await expectLater(a.removeFavorite('rice'), throwsStateError);
    storage.failRead = false;
    storage.failWrite = true;
    await expectLater(a.addFavorite('baghrir'), throwsStateError);
    expect(storage.values[key], '["rice"]');
    storage.failWrite = false;
    await a.addFavorite('baghrir');
    expect(await a.load(), {'rice', 'baghrir'});
  });

  test('retirement during mutation read prevents subsequent write', () async {
    final a = open(734);
    storage.readGate = Completer<void>();
    final pending = expectLater(a.addFavorite('rice'), throwsStateError);
    await storage.readStarted.future;
    AuthEpoch.advance();
    storage.readGate!.complete();
    await pending;
    expect(storage.values, isEmpty);
  });
}
