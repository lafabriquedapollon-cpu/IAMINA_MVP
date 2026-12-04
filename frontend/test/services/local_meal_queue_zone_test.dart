import 'dart:async';

import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/services/local_meal_personalization_store.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';

class _Storage implements LocalMealPreferenceStorage {
  final values = <String, String>{};
  bool failRead = false;
  int reads = 0;
  Completer<void>? writeGate;

  @override
  Future<String?> read(String key) async {
    ++reads;
    if (failRead) throw StateError('read failed');
    return values[key];
  }

  @override
  Future<void> write(String key, String value) async {
    final gate = writeGate;
    if (gate != null) await gate.future;
    values[key] = value;
  }
}

LocalMealPersonalizationStore _open(_Storage storage, ValueNotifier<bool> admission) =>
    LocalMealPersonalizationStore(
      scope: PatientVaultScope.nativeDjango(734),
      admissionChanges: admission,
      canUseVault: () => admission.value,
      storage: storage,
    );

class _Result<T> {
  _Result(Future<T> future) {
    future.then<void>((result) {
      value = result;
      done = true;
    }, onError: (Object failure, StackTrace stack) {
      error = failure;
      done = true;
    });
  }
  bool done = false;
  T? value;
  Object? error;

  void expectDone() => expect(done, isTrue, reason: 'R3_QUEUE_PROGRESS');
}

void main() {
  // Deliberately keep these tests in one file/process: the binding creates
  // a fresh FakeAsync zone for each testWidgets body.
  testWidgets('R3 queue first widget zone drains normally', (tester) async {
    final storage = _Storage();
    final admission = ValueNotifier(true);
    final store = _open(storage, admission);
    try {
      final write = _Result(store.addFavorite('egg'));
      await tester.pump();
      write.expectDone();
      expect(write.error, isNull);
      final read = _Result(store.load());
      await tester.pump();
      read.expectDone();
      expect(read.error, isNull);
      expect(read.value, {'egg'});
    } finally {
      store.dispose();
      admission.dispose();
    }
  });

  testWidgets('R3 queue next widget zone drains and propagates failure', (tester) async {
    final storage = _Storage()..failRead = true;
    final admission = ValueNotifier(true);
    final store = _open(storage, admission);
    try {
      final failed = _Result(store.load());
      await tester.pump();
      failed.expectDone();
      expect(failed.error, isA<StateError>());
      expect(storage.reads, 1);
    } finally {
      store.dispose();
      admission.dispose();
    }
  });

  testWidgets('R3 queue next widget zone recovers after failure', (tester) async {
    final storage = _Storage();
    final admission = ValueNotifier(true);
    final store = _open(storage, admission);
    try {
      final read = _Result(store.load());
      await tester.pump();
      read.expectDone();
      expect(read.error, isNull);
      expect(read.value, isEmpty);
      expect(storage.reads, 1);
    } finally {
      store.dispose();
      admission.dispose();
    }
  });

  testWidgets('R3 queue preserves pending writes across instances', (tester) async {
    final storage = _Storage()..writeGate = Completer<void>();
    final admission = ValueNotifier(true);
    final a = _open(storage, admission);
    final b = _open(storage, admission);
    try {
      final first = _Result(a.addFavorite('egg'));
      final second = _Result(b.addFavorite('rice'));
      await tester.pump();
      expect(storage.reads, 1);
      expect(first.done, isFalse);
      expect(second.done, isFalse);
      storage.writeGate!.complete();
      await tester.pump();
      first.expectDone();
      second.expectDone();
      expect(first.error, isNull);
      expect(second.error, isNull);
      final read = _Result(b.load());
      await tester.pump();
      read.expectDone();
      expect(read.error, isNull);
      expect(read.value, {'egg', 'rice'});
    } finally {
      if (!storage.writeGate!.isCompleted) storage.writeGate!.complete();
      await tester.pump();
      a.dispose();
      b.dispose();
      admission.dispose();
    }
  });
}
