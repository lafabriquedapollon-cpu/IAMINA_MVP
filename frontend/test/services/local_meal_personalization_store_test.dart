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
    await a.save({'rice', 'not-a-food'});
    await a.enableForSession();
    expect(a.habitsEnabled, isTrue);
    AuthEpoch.advance();
    final b = open(812);
    expect(a.habitsEnabled, isFalse);
    expect(await b.load(), isEmpty);
    expect(b.habitsEnabled, isFalse);
    await b.save({'baghrir'});
    AuthEpoch.advance();
    final again = open(734);
    expect(await again.load(), {'rice'});
    expect(again.habitsEnabled, isFalse);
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
    expect(a.habitsEnabled, isFalse);
    admission.value = true;
    expect(a.habitsEnabled, isFalse);
    await expectLater(a.load(), throwsStateError);
    expect(open(734).habitsEnabled, isFalse);
  });

  test('malformed favorites and arbitrary persisted ON never activate', () async {
    storage.values['iamina.meal_food_favorites.v2.amina_vault_v1_native_734'] = '{';
    storage.values['iamina.local_meal_habits.receipt.v1.amina_vault_v1_native_734'] =
        'session-opt-in-v1';
    final a = open(734);
    expect(await a.load(), isEmpty);
    expect(a.habitsEnabled, isFalse);
  });

  test('read and enable failure do not grant consent', () async {
    final a = open(734);
    storage.failRead = true;
    await expectLater(a.load(), throwsStateError);
    storage.failWrite = true;
    await expectLater(a.enableForSession(), throwsStateError);
    expect(a.habitsEnabled, isFalse);
  });

  test('failed revoke stops immediately and new session stays OFF', () async {
    final a = open(734);
    await a.enableForSession();
    storage.failWrite = true;
    final revocation = a.revoke();
    expect(a.habitsEnabled, isFalse);
    await expectLater(revocation, throwsStateError);
    AuthEpoch.advance();
    expect(open(734).habitsEnabled, isFalse);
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
    expect(b.habitsEnabled, isFalse);
    expect(await again.load(), isEmpty);
  });

  test('revoke supersedes an in-flight enable', () async {
    final a = open(734);
    storage.writeGate = Completer<void>();
    final pending = expectLater(a.enableForSession(), throwsStateError);
    await storage.writeStarted.future;
    final revocation = a.revoke();
    expect(a.habitsEnabled, isFalse);
    storage.writeGate!.complete();
    await pending;
    await revocation;
    expect(a.habitsEnabled, isFalse);
    expect(storage.values.values, contains('off-v1'));
  });

  test('late write stays scoped and new A reads after queued A write', () async {
    final a = open(734);
    storage.writeGate = Completer<void>();
    final pending = expectLater(a.save({'rice'}), throwsStateError);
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

  test('concurrent saves are serialized and last snapshot wins', () async {
    final a = open(734);
    await Future.wait([a.save({'rice'}), a.save({'baghrir'})]);
    expect(await a.load(), {'baghrir'});
    expect(a.habitsEnabled, isFalse);
  });
}
