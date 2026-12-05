import 'dart:async';

import 'package:flutter/foundation.dart';

import '../core/data/meal_food_catalog.dart';
import 'local_meal_personalization_store.dart';

enum MealHabitsPhase {
  preparing, off, enabling, checking, on, stopping, stopUnconfirmed, unavailable,
}

/// Panel-local presentation only. No automatic activation on mount/resume.
/// All history reads for derivation occur after a durable consent check.
final class MealHabitsController extends ChangeNotifier {
  MealHabitsController({
    required LocalMealPersonalizationStore store,
    required bool Function() isCurrent,
    required Future<List<String?>> Function() readDeclaredMeals,
    required Set<String> Function() excludedIds,
    required bool foreground,
    Duration refreshInterval = const Duration(seconds: 2),
    Duration operationTimeout = const Duration(seconds: 8),
  }) : _store = store,
       _isCurrent = isCurrent,
       _readDeclaredMeals = readDeclaredMeals,
       _excludedIds = excludedIds,
       _foreground = foreground,
       _refreshInterval = refreshInterval,
       _operationTimeout = operationTimeout {
    _store.addListener(_storeChanged);
    _invalidateGrant();
    if (_canRun) unawaited(_prepare());
  }

  final LocalMealPersonalizationStore _store;
  final bool Function() _isCurrent;
  final Future<List<String?>> Function() _readDeclaredMeals;
  final Set<String> Function() _excludedIds;
  final Duration _refreshInterval;
  final Duration _operationTimeout;
  bool _foreground;
  bool _disposed = false;
  bool _invalidating = false;
  int _ticket = 0;
  Timer? _timer;
  MealHabitsConsentChallenge? _challenge;
  MealHabitsPhase _phase = MealHabitsPhase.off;
  List<String> _items = const [];

  bool get _admitted => !_disposed && _isCurrent();
  bool get _canRun => _admitted && _foreground;
  bool get visible => _canRun;
  MealHabitsPhase get phase => _canRun ? _phase : MealHabitsPhase.off;
  List<String> get items => _canRun && _phase == MealHabitsPhase.on &&
      _store.hasLocalOptIn
      ? List.unmodifiable(_items.where((id) => !_excludedIds().contains(id)))
      : const [];
  bool get canEnable => _canRun && _phase == MealHabitsPhase.off && _challenge != null;

  bool _valid(int ticket) => _canRun && ticket == _ticket;
  bool _validStop(int ticket) => _admitted && ticket == _ticket;

  void _set(MealHabitsPhase phase, [List<String> items = const []]) {
    if (_disposed) return;
    _phase = phase;
    _items = List.unmodifiable(items);
    notifyListeners();
  }

  void _invalidateGrant() {
    _invalidating = true;
    try {
      _store.invalidateLocalHabits();
    } finally {
      _invalidating = false;
    }
  }

  void _cancelWork() {
    ++_ticket;
    _timer?.cancel();
    _timer = null;
    _challenge = null;
    _items = const [];
  }

  void _storeChanged() {
    if (_disposed || _invalidating) return;
    if (!_admitted) {
      _cancelWork();
      _set(MealHabitsPhase.off);
      return;
    }
    if (_phase == MealHabitsPhase.stopUnconfirmed &&
        !_store.withdrawalUnconfirmed) {
      if (_canRun) unawaited(_prepare());
      return;
    }
    if (_phase == MealHabitsPhase.enabling ||
        _phase == MealHabitsPhase.stopping ||
        _phase == MealHabitsPhase.stopUnconfirmed) {
      // Own enable/revoke notifications also enter here. Their guarded
      // completion decides the outcome; no derived rows are published.
      return;
    }
    if (!_store.hasLocalOptIn) {
      _cancelWork();
      _set(MealHabitsPhase.off);
      if (_canRun) unawaited(_prepare());
    }
  }

  Future<void> _prepare() async {
    if (!_canRun || _phase == MealHabitsPhase.stopping) return;
    if (_store.withdrawalUnconfirmed) {
      _cancelWork();
      _set(MealHabitsPhase.stopUnconfirmed);
      return;
    }
    _cancelWork();
    final ticket = _ticket;
    _set(MealHabitsPhase.preparing);
    try {
      final challenge = await _store.prepareHabitsConsent().timeout(_operationTimeout);
      if (!_valid(ticket)) return;
      _challenge = challenge;
      _set(MealHabitsPhase.off);
    } catch (_) {
      if (_valid(ticket)) _set(MealHabitsPhase.unavailable);
    }
  }

  Future<void> retryPreparation() async {
    if (_canRun && _phase == MealHabitsPhase.unavailable) {
      await _prepare(); // A retry never activates; a fresh click is required.
    }
  }

  Future<void> enable() async {
    if (!canEnable) return;
    final challenge = _challenge!;
    _cancelWork();
    final ticket = _ticket;
    _set(MealHabitsPhase.enabling);
    try {
      await _store.enableWithConsent(challenge).timeout(_operationTimeout);
      if (!_valid(ticket)) return;
      await _refresh(ticket);
    } catch (_) {
      if (_valid(ticket)) _failClosed();
    }
  }

  void _failClosed() {
    _cancelWork();
    _invalidateGrant();
    _set(MealHabitsPhase.unavailable);
  }

  Future<List<String?>?> _readVerified(int ticket) =>
      _store.withVerifiedHabits<List<String?>?>(() async {
        if (!_valid(ticket) || !_store.hasLocalOptIn) return null;
        return _readDeclaredMeals();
      });

  Future<void> _refresh(int ticket, {String? requested, void Function()? select}) async {
    if (!_valid(ticket)) return;
    _timer?.cancel();
    _timer = null;
    _set(MealHabitsPhase.checking);
    try {
      final declared = await _readVerified(ticket).timeout(_operationTimeout);
      if (!_valid(ticket)) return;
      if (declared == null) {
        _failClosed();
        return;
      }
      var published = false;
      final verified = await _store.commitVerifiedHabits(() {
        if (!_valid(ticket)) return;
        // Derivation and publication happen synchronously only after the
        // final durable check, while holding the shared revocation lock.
        final visible = deriveFrequentFoods(declared, _excludedIds());
        // No stale selection: rederive from current declared records and
        // perform only the explicit requested action within the final gate.
        if (requested != null && visible.contains(requested)) {
          select?.call();
        }
        if (!_valid(ticket)) return;
        _set(MealHabitsPhase.on, visible);
        published = true;
      }).timeout(_operationTimeout);
      if (!_valid(ticket)) return;
      if (!verified || !published) {
        _failClosed();
        return;
      }
      _timer = Timer(_refreshInterval, () {
        if (_valid(ticket)) unawaited(_refresh(ticket));
      });
    } catch (_) {
      if (_valid(ticket)) _failClosed();
    }
  }

  Future<void> select(String id, void Function() action) async {
    if (!_canRun || _phase != MealHabitsPhase.on || !items.contains(id)) return;
    final ticket = ++_ticket;
    await _refresh(ticket, requested: id, select: action);
  }

  Future<void> stop() async {
    if (!_canRun || !{
      MealHabitsPhase.on, MealHabitsPhase.enabling, MealHabitsPhase.checking,
      MealHabitsPhase.stopUnconfirmed,
    }.contains(_phase)) {
      return;
    }
    _cancelWork();
    final ticket = _ticket;
    _set(MealHabitsPhase.stopping);
    try {
      await _store.revoke().timeout(_operationTimeout);
      if (!_validStop(ticket)) return;
      if (_store.withdrawalUnconfirmed) {
        _set(MealHabitsPhase.stopUnconfirmed);
        return;
      }
      _set(MealHabitsPhase.off);
      if (_canRun) await _prepare();
    } catch (_) {
      if (_validStop(ticket)) _set(MealHabitsPhase.stopUnconfirmed);
    }
  }

  /// Conservative policy: leaving the visible route or foreground ends the
  /// local grant. Resume never reactivates. Pending durable stop may finish.
  void setForeground(bool value) {
    if (_disposed || _foreground == value) return;
    _foreground = value;
    if (!value) {
      if (_phase == MealHabitsPhase.stopping ||
          _phase == MealHabitsPhase.stopUnconfirmed) {
        _items = const [];
        notifyListeners();
        return;
      }
      _cancelWork();
      _invalidateGrant();
      _set(MealHabitsPhase.off);
    } else if (_phase == MealHabitsPhase.stopping ||
        (_phase == MealHabitsPhase.stopUnconfirmed && _store.withdrawalUnconfirmed)) {
      notifyListeners();
    } else if (_canRun) {
      unawaited(_prepare());
    }
  }

  @override
  void dispose() {
    _cancelWork();
    _disposed = true;
    _store.removeListener(_storeChanged);
    _invalidateGrant();
    super.dispose();
  }
}

/// Count one occurrence per declared record, not repeated IDs within a record.
/// Keep the last six unique direct recent foods distinct. No clinical inference.
List<String> deriveFrequentFoods(List<String?> declared, Set<String> excluded) {
  final counts = <String, int>{};
  final recent = <String>{};
  for (final raw in declared.take(100)) {
    for (final id in decodeMealItemIds(raw).toSet()) {
      if (recent.length < 6) recent.add(id);
      counts.update(id, (n) => n + 1, ifAbsent: () => 1);
    }
  }
  final ranked = counts.keys.where((id) => counts[id]! >= 2 &&
      !recent.contains(id) && !excluded.contains(id)).toList();
  final order = {for (final (i, id) in counts.keys.indexed) id: i};
  ranked.sort((a, b) {
    final count = counts[b]!.compareTo(counts[a]!);
    return count != 0 ? count : order[a]!.compareTo(order[b]!);
  });
  return List.unmodifiable(ranked.take(5));
}
