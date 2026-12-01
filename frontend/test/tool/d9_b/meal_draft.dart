// Synthetic D9-B contract. No storage, API, clinical inference or journal Save.
import 'package:amina/core/data/meal_food_catalog.dart';
import 'package:amina/core/data/nutrition_catalog.dart';
import '../d9_a/portion_observation.dart';

enum QuantityKind { unset, unknown, natural, grams, millilitres }

final class MealSession {
  MealSession._(this.owner);
  final FixtureOwner owner;
}

final class MealLine {
  const MealLine._(this.id, this.foodId, this.unknownName, this.kind,
    this.portionId, this.thousandths);
  final int id;
  final String? foodId;
  final String? unknownName;
  final QuantityKind kind;
  final String? portionId;
  final int? thousandths;
  bool get ready => (foodId != null || unknownName != null) &&
      kind != QuantityKind.unset;
}

final class MealReview {
  MealReview._(Iterable<MealLine> rows) : rows = List.unmodifiable(rows);
  final List<MealLine> rows;
}

// Deliberately narrow FR/AR fixture input. Reject controls, bidi overrides,
// markup, line breaks and unsupported scripts; do not fuzzy-match food names.
String? unknownFoodName(String raw) {
  if (raw.length > 160 || raw.runes.length > 80) return null;
  final name = raw.replaceAll(RegExp(r' +'), ' ').trim();
  if (!RegExp(r"^[A-Za-zÀ-ÖØ-öø-ÿŒœ\u0621-\u063A\u0641-\u064A\u0671-\u06D3 0-9\u0660-\u0669\u06F0-\u06F9'’-]+$").hasMatch(raw)) {
    return null;
  }
  if (!RegExp(r'[A-Za-zÀ-ÖØ-öø-ÿŒœ\u0621-\u063A\u0641-\u064A\u0671-\u06D3]').hasMatch(name)) {
    return null;
  }
  return name;
}

int? explicitMealMeasure(String raw, QuantityKind kind) {
  if (kind != QuantityKind.grams && kind != QuantityKind.millilitres) return null;
  // A single Western dot/comma with three trailing digits can be a grouping
  // separator. Reject ambiguity rather than guess. Arabic decimal U+066B
  // is distinct from the Arabic thousands separator U+066C.
  final normalized = StringBuffer();
  for (final code in raw.trim().runes) {
    if (code >= 0x0660 && code <= 0x0669) {
      normalized.writeCharCode(48 + code - 0x0660);
    } else if (code >= 0x06F0 && code <= 0x06F9) {
      normalized.writeCharCode(48 + code - 0x06F0);
    } else {
      normalized.writeCharCode(code);
    }
  }
  if (RegExp(r'^[1-9][0-9]{0,2}[,.][0-9]{3}$').hasMatch(normalized.toString())) {
    return null;
  }
  return parseMeasured(raw, kind == QuantityKind.grams
      ? ObservedUnit.grams : ObservedUnit.millilitres);
}

// One in-memory laboratory only, not a persistence implementation.
// All reads/writes require the currently issued unforgeable session identity.
final class MealLab {
  static const maxLines = 20;
  static const maxFavorites = 100;
  MealSession? _active;
  int _nextId = 0;
  final _rows = <MealLine>[];
  final _favorites = <FixtureOwner, Set<String>>{};
  MealReview? _review;

  bool _allowed(MealSession session) => identical(session, _active);

  MealSession open(FixtureOwner owner) {
    lock();
    return _active = MealSession._(owner);
  }

  void lock() {
    _active = null;
    _rows.clear();
    _review = null;
  }

  List<MealLine> rows(MealSession session) =>
      _allowed(session) ? List.unmodifiable(_rows) : const [];
  Set<String> favorites(MealSession session) => _allowed(session)
      ? Set.unmodifiable(_favorites[session.owner] ?? const <String>{})
      : const {};
  MealReview? review(MealSession session) => _allowed(session) ? _review : null;

  bool setFavorite(MealSession session, String foodId, bool selected) {
    if (!_allowed(session) || mealFoodById(foodId) == null) return false;
    final ids = _favorites.putIfAbsent(session.owner, () => <String>{});
    if (selected) {
      if (!ids.contains(foodId) && ids.length >= maxFavorites) return false;
      ids.add(foodId);
    } else {
      ids.remove(foodId);
    }
    return true;
  }

  int? addKnown(MealSession session, String foodId) {
    if (!_allowed(session) || _rows.length >= maxLines ||
        mealFoodById(foodId) == null ||
        _rows.any((r) => r.foodId == foodId)) {
      return null;
    }
    _review = null;
    final id = ++_nextId;
    _rows.add(MealLine._(id, foodId, null, QuantityKind.unset, null, null));
    return id;
  }

  bool _duplicateName(String name, {int? except}) => _rows.any((r) =>
      r.id != except && r.unknownName?.toLowerCase() == name.toLowerCase());

  int? addUnknown(MealSession session, String raw) {
    if (!_allowed(session) || _rows.length >= maxLines) return null;
    final name = unknownFoodName(raw);
    if (name == null || _duplicateName(name)) return null;
    _review = null;
    final id = ++_nextId;
    _rows.add(MealLine._(id, null, name, QuantityKind.unset, null, null));
    return id;
  }

  int _index(MealSession session, int id) =>
      _allowed(session) ? _rows.indexWhere((r) => r.id == id) : -1;

  bool renameUnknown(MealSession session, int id, String raw) {
    final i = _index(session, id);
    if (i < 0 || _rows[i].foodId != null) return false;
    final name = unknownFoodName(raw);
    final valid = name != null && !_duplicateName(name, except: id);
    _review = null;
    // Identity changed or invalidated: prior quantity cannot be carried over.
    _rows[i] = MealLine._(id, null, valid ? name : null,
        QuantityKind.unset, null, null);
    return valid;
  }

  bool remove(MealSession session, int id) {
    final i = _index(session, id);
    if (i < 0) return false;
    _review = null;
    _rows.removeAt(i);
    return true;
  }

  bool setQuantity(MealSession session, int id, QuantityKind kind,
      {String? portionId, String? raw}) {
    final i = _index(session, id);
    if (i < 0) return false;
    final line = _rows[i];
    _review = null;
    // Invalid edit removes previous quantity, never silently preserves it.
    _rows[i] = MealLine._(id, line.foodId, line.unknownName,
        QuantityKind.unset, null, null);
    if (line.foodId == null && line.unknownName == null) return false;
    int? amount;
    switch (kind) {
      case QuantityKind.unset:
        return portionId == null && raw == null;
      case QuantityKind.unknown:
        if (portionId != null || raw != null) return false;
      case QuantityKind.natural:
        final food = line.foodId;
        if (food == null || raw != null || portionId == null) return false;
        final profile = candidateFor(food) ?? nutritionProfileFor(food);
        if (profile == null || !profile.portions.any((p) => p.id == portionId)) {
          return false;
        }
      case QuantityKind.grams:
      case QuantityKind.millilitres:
        if (portionId != null || raw == null) return false;
        // Preserve the D9-A explicit unit boundary for its three foods.
        if (line.foodId == 'mint_tea' && kind != QuantityKind.millilitres) return false;
        if ((line.foodId == 'rice' || line.foodId == 'fries') &&
            kind != QuantityKind.grams) {
          return false;
        }
        amount = explicitMealMeasure(raw, kind);
        if (amount == null) return false;
    }
    _rows[i] = MealLine._(id, line.foodId, line.unknownName, kind,
        portionId, amount);
    return true;
  }

  MealReview? beginReview(MealSession session) {
    if (!_allowed(session) || _rows.isEmpty || !_rows.every((r) => r.ready)) {
      return null;
    }
    return _review = MealReview._(_rows);
  }

  bool cancelReview(MealSession session) {
    if (!_allowed(session) || _review == null) return false;
    _review = null;
    return true;
  }

  MealReview? confirm(MealSession session, MealReview snapshot,
      {required bool explicitlyConfirmed}) {
    if (!_allowed(session) || !explicitlyConfirmed ||
        !identical(snapshot, _review)) {
      return null;
    }
    _rows.clear();
    _review = null;
    return snapshot; // Synthetic receipt, never journal persistence.
  }

  bool discard(MealSession session) {
    if (!_allowed(session)) return false;
    _rows.clear();
    _review = null;
    return true;
  }
}
