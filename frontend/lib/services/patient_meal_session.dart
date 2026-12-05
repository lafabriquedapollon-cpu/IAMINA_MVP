import 'package:flutter/foundation.dart';

import '../data/drift/patient_vault_scope.dart';
import 'auth_epoch.dart';
import 'local_meal_personalization_store.dart';

/// One bound physical vault's meal preferences. An unlock opens a fresh
/// in-memory session, never a restored opt-in. A lock/epoch/scope change
/// invalidates the old store before the next asynchronous completion.
final class PatientMealSession extends ChangeNotifier {
  PatientMealSession({
    required PatientVaultScope scope,
    required Listenable admissionChanges,
    required bool Function() canUseVault,
    LocalMealPreferenceStorage storage = const SecureLocalMealPreferenceStorage(),
  }) : _scope = scope,
       _changes = admissionChanges,
       _canUseVault = canUseVault,
       _storage = storage,
       _epoch = AuthEpoch.value {
    _changes.addListener(_reconcile);
    AuthEpoch.changes.addListener(_reconcile);
    _reconcile();
  }

  final PatientVaultScope _scope;
  final Listenable _changes;
  final bool Function() _canUseVault;
  final LocalMealPreferenceStorage _storage;
  final int _epoch;
  LocalMealPersonalizationStore? _store;
  bool _retired = false;
  int _generation = 0;

  bool get _admitted {
    if (_retired || AuthEpoch.value != _epoch ||
        _scope.databaseName == PatientVaultScope.auditOnly().databaseName) {
      return false;
    }
    try {
      return _canUseVault();
    } catch (_) {
      return false;
    }
  }

  LocalMealPersonalizationStore? get current => _admitted ? _store : null;

  bool ownsScope(PatientVaultScope? scope) =>
      _admitted && scope != null && scope.databaseName == _scope.databaseName;

  void _reconcile() {
    if (_retired) return;
    if (!_admitted) {
      _clear();
      return;
    }
    if (_store != null) return;
    final generation = ++_generation;
    try {
      _store = LocalMealPersonalizationStore(
        scope: _scope,
        admissionChanges: _changes,
        canUseVault: () => _admitted && generation == _generation,
        storage: _storage,
      );
    } catch (_) {
      // Unsupported coordination/storage never falls back to a global store.
      return;
    }
    notifyListeners();
  }

  void _clear({bool notify = true}) {
    final old = _store;
    _store = null;
    ++_generation;
    if (old == null) return;
    // Invalidate the presentation synchronously before retiring the notifier.
    // Consumers also recheck current identity, including in late callbacks.
    old.invalidateLocalHabits();
    old.dispose();
    if (notify) notifyListeners();
  }

  /// Terminal even if the previous bundle remains mounted until next frame.
  void retire() {
    if (_retired) return;
    _retired = true;
    _clear();
  }

  @override
  void dispose() {
    _retired = true;
    _changes.removeListener(_reconcile);
    AuthEpoch.changes.removeListener(_reconcile);
    _clear(notify: false);
    super.dispose();
  }
}
