import 'package:flutter/foundation.dart';

import 'auth_epoch.dart';

/// Binds future AI preferences to one admitted vault. The existing clinical
/// transport and server default-deny gates remain unchanged.
final class D3PreferencesAccess extends ChangeNotifier {
  D3PreferencesAccess({
    required Listenable admissionChanges,
    required bool Function() canUse,
    required Future<Map<String, dynamic>> Function(String) read,
    required Future<void> Function(String, Map<String, dynamic>) write,
  }) : _changes = admissionChanges, _canUse = canUse,
       _read = read, _write = write, _authEpoch = AuthEpoch.value {
    _lastAvailable = available;
    _changes.addListener(_reconcile);
    AuthEpoch.changes.addListener(_reconcile);
  }

  final Listenable _changes;
  final bool Function() _canUse;
  final Future<Map<String, dynamic>> Function(String) _read;
  final Future<void> Function(String, Map<String, dynamic>) _write;
  final int _authEpoch;
  final ValueNotifier<int> _scope = ValueNotifier(0);
  bool _retired = false;
  late bool _lastAvailable;

  ValueListenable<int> get scopeEpoch => _scope;

  bool get available {
    if (_retired || _authEpoch != AuthEpoch.value) return false;
    try { return _canUse(); } catch (_) { return false; }
  }

  void _reconcile() {
    final next = available;
    if (next == _lastAvailable) return;
    _lastAvailable = next;
    _scope.value++;
    notifyListeners();
  }

  void _require(int generation) {
    if (!available || generation != _scope.value) {
      throw StateError('Preferences unavailable');
    }
  }

  Future<Map<String, dynamic>> read(String locale) async {
    final generation = _scope.value;
    _require(generation);
    if (!['fr', 'ar', 'en'].contains(locale)) {
      throw ArgumentError('Unsupported locale');
    }
    final result = await _read(locale);
    _require(generation);
    return result;
  }

  Future<void> write(String feature, Map<String, dynamic> body) async {
    final generation = _scope.value;
    _require(generation);
    if (!['photo', 'companion', 'habits'].contains(feature)) {
      throw ArgumentError('Unsupported preference');
    }
    await _write(feature, body);
    _require(generation);
  }

  void retire() {
    if (_retired) return;
    _retired = true;
    _lastAvailable = false;
    _scope.value++;
    notifyListeners();
  }

  @override
  void dispose() {
    _retired = true;
    _changes.removeListener(_reconcile);
    AuthEpoch.changes.removeListener(_reconcile);
    _scope.dispose();
    super.dispose();
  }
}
