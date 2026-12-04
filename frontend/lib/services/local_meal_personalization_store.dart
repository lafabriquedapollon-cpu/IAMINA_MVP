import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../core/data/meal_food_catalog.dart';
import '../data/drift/patient_vault_scope.dart';
import 'auth_epoch.dart';
import 'meal_revocation_signal_stub.dart'
    if (dart.library.js_interop) 'meal_revocation_signal_web.dart';
import 'meal_food_favorites_repository.dart';

/// Storage adapter only; neither storage nor a namespace grants admission.
abstract interface class LocalMealPreferenceStorage {
  Future<String?> read(String key);
  Future<void> write(String key, String value);
}

final class SecureLocalMealPreferenceStorage
    implements LocalMealPreferenceStorage {
  const SecureLocalMealPreferenceStorage(
      [this.storage = const FlutterSecureStorage()]);
  final FlutterSecureStorage storage;

  @override
  Future<String?> read(String key) => storage.read(key: key);

  @override
  Future<void> write(String key, String value) =>
      storage.write(key: key, value: value);
}

/// Unwired D10-B1 candidate. Host must supply admission bound to the active,
/// unlocked physical vault and notify on every admission change.
/// ON is deliberately session-only: a persisted receipt never authorizes
/// profiling, including after failed revocation or a process restart.
final class LocalMealPersonalizationStore extends ChangeNotifier
    implements MealFoodFavoritesRepository {
  LocalMealPersonalizationStore({
    required PatientVaultScope scope,
    required Listenable admissionChanges,
    required bool Function() canUseVault,
    LocalMealPreferenceStorage storage =
        const SecureLocalMealPreferenceStorage(),
  }) : _scope = scope,
       _admissionChanges = admissionChanges,
       _canUseVault = canUseVault,
       _storage = storage,
       _epoch = AuthEpoch.value {
    if (scope.databaseName == PatientVaultScope.auditOnly().databaseName ||
        !canUseVault()) {
      throw StateError('Patient vault admission required');
    }
    _revocations = MealRevocationSignal(_scope.databaseName, _stopFromPeer);
    _admissionChanges.addListener(_checkAdmission);
    AuthEpoch.changes.addListener(_checkAdmission);
  }

  final PatientVaultScope _scope;
  final Listenable _admissionChanges;
  final bool Function() _canUseVault;
  final LocalMealPreferenceStorage _storage;
  final int _epoch;
  late final MealRevocationSignal _revocations;
  bool _retired = false;
  bool _enabled = false;
  int _revision = 0;

  // Serialize even across recreated instances so a started A write cannot
  // overtake a later A read after A -> B -> A. Never access a global legacy key.
  static Future<void> _tail = Future<void>.value();

  String get _favoritesKey =>
      'iamina.meal_food_favorites.v2.${_scope.databaseName}';
  String get _receiptKey =>
      'iamina.local_meal_habits.receipt.v1.${_scope.databaseName}';

  bool get _active =>
      !_retired && AuthEpoch.value == _epoch && _canUseVault();
  bool get habitsEnabled => _active && _enabled;

  void _checkAdmission() {
    if (!_active && !_retired) {
      _retired = true;
      _enabled = false;
      _revision++;
      notifyListeners();
    }
  }

  void _stopFromPeer() {
    if (_retired) return;
    _revision++;
    _enabled = false;
    notifyListeners();
  }

  void _requireActive() {
    if (!_active) throw StateError('Patient session retired');
  }

  Future<T> _serial<T>(Future<T> Function() work) {
    final result = _tail.then((_) async {
      _requireActive();
      final value = await work();
      _requireActive();
      return value;
    });
    _tail = result.then<void>((_) {}, onError: (Object e, StackTrace s) {});
    return result;
  }

  @override
  Future<Set<String>> load() => _serial(() async {
    final raw = await _storage.read(_favoritesKey);
    if (raw == null) return <String>{};
    try {
      final decoded = jsonDecode(raw);
      if (decoded is! List) return <String>{};
      return decoded.whereType<String>()
          .where((id) => mealFoodById(id) != null).toSet();
    } on FormatException {
      return <String>{};
    }
  });

  @override
  Future<void> save(Set<String> ids) {
    final snapshot = ids.where((id) => mealFoodById(id) != null).toList()
      ..sort();
    return _serial(() => _storage.write(_favoritesKey, jsonEncode(snapshot)));
  }

  /// Caller must obtain explicit informed user action before calling.
  Future<void> enableForSession() {
    if (!_revocations.available) {
      return Future<void>.error(StateError('Revocation channel unavailable'));
    }
    final revision = ++_revision;
    return _serial(() async {
      if (revision != _revision) throw StateError('Preference superseded');
      await _storage.write(_receiptKey, 'session-opt-in-v1');
      _requireActive();
      if (revision != _revision) throw StateError('Preference superseded');
      _enabled = true;
      notifyListeners();
    });
  }

  /// OFF is synchronous even when storage is slow or fails.
  /// A failed receipt write is reported, never represented as durable success.
  Future<void> revoke() {
    _requireActive();
    _revision++;
    _enabled = false;
    notifyListeners();
    // Publish before any queued storage operation; failure never restores ON.
    try {
      _revocations.stop();
    } catch (error, stack) {
      return Future<void>.error(error, stack);
    }
    return _serial(() => _storage.write(_receiptKey, 'off-v1'));
  }

  @override
  void dispose() {
    _retired = true;
    _enabled = false;
    _revision++;
    _admissionChanges.removeListener(_checkAdmission);
    AuthEpoch.changes.removeListener(_checkAdmission);
    _revocations.close();
    super.dispose();
  }
}
