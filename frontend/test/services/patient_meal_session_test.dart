import 'dart:async';

import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/services/auth_epoch.dart';
import 'package:amina/services/local_meal_personalization_store.dart';
import 'package:amina/services/patient_meal_session.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';

class _Storage implements LocalMealPreferenceStorage {
  final values = <String, String>{};
  Completer<String?>? pendingRead;
  Completer<void>? readStarted;

  @override
  Future<String?> read(String key) async {
    final pending = pendingRead;
    if (pending != null) {
      readStarted?.complete();
      return pending.future;
    }
    return values[key];
  }

  @override
  Future<void> write(String key, String value) async {
    values[key] = value;
  }
}

void main() {
  test('lock invalidates old session, unlock creates OFF session', () async {
    final allowed = ValueNotifier(true);
    final session = PatientMealSession(
      scope: PatientVaultScope.nativeDjango(734),
      admissionChanges: allowed,
      canUseVault: () => allowed.value,
      storage: _Storage(),
    );
    addTearDown(() { session.dispose(); allowed.dispose(); });
    final old = session.current!;
    await old.enableForSession();
    await old.addFavorite('egg');
    allowed.value = false;
    expect(session.current, isNull);
    expect(old.hasLocalOptIn, isFalse);
    await expectLater(old.load(), throwsStateError);
    allowed.value = true;
    final next = session.current!;
    expect(identical(old, next), isFalse);
    expect(next.hasLocalOptIn, isFalse);
    expect(await next.load(), {'egg'});
  });

  test('late read cannot publish after lock and unlock', () async {
    final allowed = ValueNotifier(true);
    final storage = _Storage();
    final session = PatientMealSession(
      scope: PatientVaultScope.nativeDjango(734),
      admissionChanges: allowed,
      canUseVault: () => allowed.value,
      storage: storage,
    );
    addTearDown(() { session.dispose(); allowed.dispose(); });
    final old = session.current!;
    storage.pendingRead = Completer<String?>();
    storage.readStarted = Completer<void>();
    final lateRead = old.load();
    final denied = expectLater(lateRead, throwsStateError);
    await storage.readStarted!.future;
    allowed.value = false;
    allowed.value = true;
    storage.pendingRead!.complete('["egg"]');
    storage.pendingRead = null;
    await denied;
    expect(session.current, isNot(same(old)));
    expect(await session.current!.load(), isEmpty);
  });

  test('epoch retirement is terminal and audit never admits', () async {
    final allowed = ValueNotifier(true);
    final storage = _Storage();
    final session = PatientMealSession(
      scope: PatientVaultScope.nativeDjango(734),
      admissionChanges: allowed,
      canUseVault: () => allowed.value,
      storage: storage,
    );
    final audit = PatientMealSession(
      scope: PatientVaultScope.auditOnly(),
      admissionChanges: allowed,
      canUseVault: () => true,
      storage: storage,
    );
    addTearDown(() { audit.dispose(); session.dispose(); allowed.dispose(); });
    expect(audit.current, isNull);
    final old = session.current!;
    AuthEpoch.advance();
    expect(session.current, isNull);
    expect(old.hasLocalOptIn, isFalse);
    allowed.value = false;
    allowed.value = true;
    expect(session.current, isNull);
    expect(audit.current, isNull);
    await expectLater(old.addFavorite('egg'), throwsStateError);
    expect(storage.values, isEmpty);
  });

  test('A B A creates fresh stores with isolated favorites', () async {
    final allowed = ValueNotifier(true);
    final storage = _Storage();
    PatientMealSession make(int id) => PatientMealSession(
      scope: PatientVaultScope.nativeDjango(id),
      admissionChanges: allowed,
      canUseVault: () => allowed.value,
      storage: storage,
    );
    final a = make(734);
    final b = make(812);
    addTearDown(() { a.dispose(); b.dispose(); allowed.dispose(); });
    await a.current!.addFavorite('egg');
    a.retire();
    expect(a.current, isNull);
    expect(await b.current!.load(), isEmpty);
    await b.current!.addFavorite('rice');
    b.retire();
    final next = make(734);
    addTearDown(next.dispose);
    expect(await next.current!.load(), {'egg'});
    expect(next.current!.hasLocalOptIn, isFalse);
  });
}
