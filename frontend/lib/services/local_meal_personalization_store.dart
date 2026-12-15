import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:uuid/uuid.dart';

import '../core/data/meal_food_catalog.dart';
import '../data/drift/patient_vault_scope.dart';
import 'auth_epoch.dart';
import 'meal_revocation_signal_stub.dart'
    if (dart.library.js_interop) 'meal_revocation_signal_web.dart';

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

/// Opaque version of the OFF consent offer. Not an authorization grant.
final class MealHabitsConsentChallenge {
  const MealHabitsConsentChallenge._(this._owner, this._revision, this._generation);
  final LocalMealPersonalizationStore _owner;
  final int _revision;
  final String? _generation;
}

/// Admission must be bound to the unlocked physical vault.
/// A durable generation is a denial boundary, never an authorization grant.
final class LocalMealPersonalizationStore extends ChangeNotifier {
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
  bool _withdrawalUnconfirmed = false;
  int _withdrawalTicket = 0;
  int _revision = 0;
  String? _admittedGeneration;
  static final _generationPattern = RegExp(
    r'^rev-v1:[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
  );

  // In-process ordering complements the owner-bound browser locks.
  // Keep only pending work. A completed Future can retain its originating
  // Zone (including a retired widget-test FakeAsync scheduler).
  static Future<void>? _tail;

  String get _favoritesKey =>
      'iamina.meal_food_favorites.v2.${_scope.databaseName}';
  String get _receiptKey =>
      'iamina.local_meal_habits.receipt.v1.${_scope.databaseName}';
  String get _generationKey =>
      'iamina.local_meal_habits.revocation.v1.${_scope.databaseName}';

  String _newGeneration() => 'rev-v1:${const Uuid().v4()}';
  bool _validGeneration(String? value) =>
      value != null && _generationPattern.hasMatch(value);

  bool get _active =>
      !_retired && AuthEpoch.value == _epoch && _canUseVault();

  /// Cached UI hint only; never use as authority for processing or display.
  bool get hasLocalOptIn => _active && _enabled && !_withdrawalUnconfirmed;

  /// A failed/pending durable stop stays explicit across panels in this
  /// unlocked store. It cannot be reset by preparing another activation.
  bool get withdrawalUnconfirmed => _withdrawalUnconfirmed;

  void _checkAdmission() {
    if (!_active && !_retired) {
      _retired = true;
      _enabled = false;
      _admittedGeneration = null;
      _revision++;
      notifyListeners();
    }
  }

  void _stopFromPeer() {
    if (_retired) return;
    _revision++;
    _enabled = false;
    _admittedGeneration = null;
    notifyListeners();
  }

  void _requireActive() {
    if (!_active) throw StateError('Patient session retired');
  }

  Future<T> _serial<T>(Future<T> Function() work, {bool stopOnly = false}) {
    final previous = _tail;
    final completion = Completer<void>();
    final marker = completion.future;
    // Reserve our position before scheduling work, including reentrant calls.
    _tail = marker;
    return Future<T>.microtask(() async {
      try {
        if (previous != null) await previous;
        if (!stopOnly) _requireActive();
        final value = await work();
        _requireActive();
        return value;
      } finally {
        // Only the last queued operation may clear the tail. A failed or
        // retired operation still releases its successor, not its result.
        if (identical(_tail, marker)) _tail = null;
        completion.complete();
      }
    });
  }

  Future<Set<String>> _readFavorites({required bool strict}) async {
    final raw = await _storage.read(_favoritesKey);
    if (raw == null) return <String>{};
    try {
      final decoded = jsonDecode(raw);
      if (decoded is! List) throw const FormatException('Invalid favorites');
      if (strict && decoded.any((id) => id is! String || mealFoodById(id) == null)) {
        throw const FormatException('Invalid favorite id');
      }
      return decoded.whereType<String>()
          .where((id) => mealFoodById(id) != null).toSet();
    } on FormatException {
      if (strict) rethrow;
      return <String>{};
    }
  }

  Future<Set<String>> load() => _serial(
    () => _revocations.exclusiveFavorites(() async {
      _requireActive();
      return _readFavorites(strict: false);
    }),
  );

  /// Explicit user intent, not a replacement snapshot from a stale view.
  Future<void> addFavorite(String id) => _mutateFavorite(id, add: true);
  Future<void> removeFavorite(String id) => _mutateFavorite(id, add: false);

  Future<void> _mutateFavorite(String id, {required bool add}) {
    if (mealFoodById(id) == null) {
      return Future<void>.error(ArgumentError.value(id, 'id', 'Unknown food'));
    }
    return _serial(() => _revocations.exclusiveFavorites(() async {
      _requireActive();
      final current = await _readFavorites(strict: true);
      _requireActive();
      final changed = add ? current.add(id) : current.remove(id);
      if (!changed) return;
      final ordered = current.toList()..sort();
      final encoded = jsonEncode(ordered);
      await _storage.write(_favoritesKey, encoded);
      _requireActive();
      if (await _storage.read(_favoritesKey) != encoded) {
        throw StateError('Favorite write not verified');
      }
      _requireActive();
    }));
  }

  /// Read the generation before offering a new explicit activation.
  /// No consent receipt or history is read or written by this preparation.
  Future<MealHabitsConsentChallenge> prepareHabitsConsent() {
    if (!_revocations.available) {
      return Future.error(StateError('Revocation coordination unavailable'));
    }
    _requireActive();
    final revision = _revision;
    return _serial(() => _revocations.exclusive(() async {
      _requireActive();
      final generation = await _storage.read(_generationKey);
      _requireActive();
      if (revision != _revision || _enabled || _withdrawalUnconfirmed ||
          (generation != null && !_validGeneration(generation))) {
        throw StateError('Consent offer superseded');
      }
      return MealHabitsConsentChallenge._(this, revision, generation);
    }));
  }

  /// Local lifecycle denial only, not a durable cross-tab withdrawal.
  /// Also invalidates queued activation and late derivation.
  void invalidateLocalHabits() {
    if (!_retired) _stopFromPeer();
  }

  /// Explicit user action only. Product UI supplies the prepared challenge
  /// so a queued click cannot cross a missed peer revocation.
  Future<void> enableWithConsent(MealHabitsConsentChallenge challenge) =>
      _enableForSession(challenge);

  /// Legacy entry for the existing isolated storage qualification fixture.
  /// Production presentation must use the challenged entry above.
  @visibleForTesting
  Future<void> enableForSession() => _enableForSession(null);

  Future<void> _enableForSession(MealHabitsConsentChallenge? challenge) {
    if (!_revocations.available) {
      return Future<void>.error(StateError('Revocation coordination unavailable'));
    }
    _requireActive();
    if (_withdrawalUnconfirmed || (challenge != null &&
        (!identical(challenge._owner, this) || challenge._revision != _revision))) {
      return Future.error(StateError('Consent offer superseded'));
    }
    final revision = ++_revision;
    _enabled = false;
    _admittedGeneration = null;
    notifyListeners();
    return _serial(() => _revocations.exclusive(() async {
      _requireActive();
      if (revision != _revision) throw StateError('Preference superseded');
      var generation = await _storage.read(_generationKey);
      _requireActive();
      if (revision != _revision ||
          (challenge != null && generation != challenge._generation)) {
        throw StateError('Preference superseded');
      }
      if (generation == null) {
        generation = _newGeneration();
        await _storage.write(_generationKey, generation);
      }
      if (!_validGeneration(generation)) {
        throw StateError('Invalid revocation generation');
      }
      _requireActive();
      if (revision != _revision) throw StateError('Preference superseded');
      await _storage.write(_receiptKey, 'session-opt-in-v1');
      if (await _storage.read(_receiptKey) != 'session-opt-in-v1') {
        throw StateError('Consent receipt not verified');
      }
      final observed = await _storage.read(_generationKey);
      _requireActive();
      if (revision != _revision || observed != generation) {
        throw StateError('Preference superseded');
      }
      _admittedGeneration = generation;
      _enabled = true;
      notifyListeners();
    }));
  }

  /// Check before using or displaying derived habits. Missing, changed or
  /// unreadable generation invalidates the local grant. Never restores ON.
  Future<bool> verifyHabitsEnabled() async {
    if (!hasLocalOptIn) return false;
    final revision = _revision;
    final generation = _admittedGeneration;
    try {
      final observed = await _serial(() => _storage.read(_generationKey));
      if (revision != _revision || !hasLocalOptIn) return false;
      if (_validGeneration(generation) && observed == generation) return true;
    } catch (_) {
      // Read/admission errors are denial, never authorization.
    }
    if (!_retired && revision == _revision) _stopFromPeer();
    return false;
  }

  /// Side-effect-free local derivation only. Caller must not publish inside
  /// work, must clear rendered data on lifecycle/admission changes, and must
  /// check again before use. This is not an external egress authorization.
  Future<T?> withVerifiedHabits<T>(Future<T> Function() work) async {
    if (!await verifyHabitsEnabled() || !hasLocalOptIn) return null;
    final revision = _revision;
    final result = await work();
    if (revision != _revision || !await verifyHabitsEnabled() ||
        revision != _revision) {
      return null;
    }
    return result;
  }

  /// A synchronous publication/selection boundary under the same owner lock
  /// as durable revoke. The action must not await, enqueue store work, or
  /// perform external egress. Callers still invalidate rendered data on
  /// lifecycle/session/peer events; this is not a guarantee of pixel-level
  /// instantaneous revocation in another tab.
  Future<bool> commitVerifiedHabits(void Function() action) async {
    if (!hasLocalOptIn || !_revocations.available) return false;
    final revision = _revision;
    final generation = _admittedGeneration;
    try {
      final ok = await _serial(() => _revocations.exclusive(() async {
        _requireActive();
        final observed = await _storage.read(_generationKey);
        _requireActive();
        if (revision != _revision || !hasLocalOptIn ||
            !_validGeneration(generation) || observed != generation) {
          return false;
        }
        action();
        return true;
      }));
      if (ok) return true;
    } catch (_) {
      // Any uncertain result is denial.
    }
    if (!_retired && revision == _revision) _stopFromPeer();
    return false;
  }

  /// OFF locally before await. Complete the owner-bound denial even if the
  /// initiating session retires. A signal failure must not skip persistence.
  /// If persistence and signal both fail, remote delivery is not guaranteed.
  Future<void> revoke() async {
    _requireActive();
    final withdrawal = ++_withdrawalTicket;
    _withdrawalUnconfirmed = true;
    _stopFromPeer();
    Object? signalError;
    try {
      _revocations.stop();
    } catch (error) {
      signalError = error;
    }
    await _serial(() => _revocations.exclusive(() async {
      final generation = _newGeneration();
      await _storage.write(_generationKey, generation);
      if (await _storage.read(_generationKey) != generation) {
        throw StateError('Revocation persistence not verified');
      }
      await _storage.write(_receiptKey, 'off-v1');
      if (await _storage.read(_receiptKey) != 'off-v1') {
        throw StateError('Withdrawal receipt not verified');
      }
    }), stopOnly: true);
    if (signalError != null) throw StateError('Stop notification failed');
    if (!_retired && _active && withdrawal == _withdrawalTicket) {
      _withdrawalUnconfirmed = false;
      notifyListeners();
    }
  }

  @override
  void dispose() {
    _retired = true;
    _enabled = false;
    _admittedGeneration = null;
    _revision++;
    _admissionChanges.removeListener(_checkAdmission);
    AuthEpoch.changes.removeListener(_checkAdmission);
    _revocations.close();
    super.dispose();
  }
}
