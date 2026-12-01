// D9-A candidate vocabulary and explicit observation contract, QA only.
// Reuses existing nutrition types. No nutrients, clinical recommendation,
// profile inference, conversion, storage, transport, or production routing.
import 'package:amina/core/data/meal_food_catalog.dart';
import 'package:amina/core/data/nutrition_catalog.dart';

const candidateProfiles = <MealNutritionProfile>[
  MealNutritionProfile(foodId: 'fries', portions: [
    NutritionPortion(id: 'half_portion', label: LocalizedPortionLabel(
      fr: '½ portion', en: '½ portion', ar: 'نصف حصة')),
    NutritionPortion(id: 'one_portion', label: LocalizedPortionLabel(
      fr: '1 portion', en: '1 portion', ar: 'حصة واحدة')),
    NutritionPortion(id: 'two_portions', label: LocalizedPortionLabel(
      fr: '2 portions', en: '2 portions', ar: 'حصتان')),
    NutritionPortion(id: 'small_portion', label: LocalizedPortionLabel(
      fr: 'Petite portion', en: 'Small portion', ar: 'حصة صغيرة')),
    NutritionPortion(id: 'medium_portion', label: LocalizedPortionLabel(
      fr: 'Portion moyenne', en: 'Medium portion', ar: 'حصة متوسطة')),
    NutritionPortion(id: 'large_portion', label: LocalizedPortionLabel(
      fr: 'Grande portion', en: 'Large portion', ar: 'حصة كبيرة')),
  ]),
  MealNutritionProfile(foodId: 'rice', portions: [
    NutritionPortion(id: 'half_plate', label: LocalizedPortionLabel(
      fr: '½ assiette', en: '½ plate', ar: 'نصف طبق')),
    NutritionPortion(id: 'one_plate', label: LocalizedPortionLabel(
      fr: '1 assiette', en: '1 plate', ar: 'طبق واحد')),
    NutritionPortion(id: 'two_plates', label: LocalizedPortionLabel(
      fr: '2 assiettes', en: '2 plates', ar: 'طبقان')),
    NutritionPortion(id: 'small_plate', label: LocalizedPortionLabel(
      fr: 'Petite assiette', en: 'Small plate', ar: 'طبق صغير')),
    NutritionPortion(id: 'medium_plate', label: LocalizedPortionLabel(
      fr: 'Assiette moyenne', en: 'Medium plate', ar: 'طبق متوسط')),
    NutritionPortion(id: 'large_plate', label: LocalizedPortionLabel(
      fr: 'Grande assiette', en: 'Large plate', ar: 'طبق كبير')),
    NutritionPortion(id: 'half_bowl', label: LocalizedPortionLabel(
      fr: '½ bol', en: '½ bowl', ar: 'نصف زلافة')),
    NutritionPortion(id: 'one_bowl', label: LocalizedPortionLabel(
      fr: '1 bol', en: '1 bowl', ar: 'زلافة واحدة')),
    NutritionPortion(id: 'two_bowls', label: LocalizedPortionLabel(
      fr: '2 bols', en: '2 bowls', ar: 'زلافتان')),
  ]),
  MealNutritionProfile(foodId: 'mint_tea', portions: [
    NutritionPortion(id: 'half_glass', label: LocalizedPortionLabel(
      fr: '½ verre', en: '½ glass', ar: 'نصف كأس')),
    NutritionPortion(id: 'one_glass', label: LocalizedPortionLabel(
      fr: '1 verre', en: '1 glass', ar: 'كأس واحد')),
    NutritionPortion(id: 'two_glasses', label: LocalizedPortionLabel(
      fr: '2 verres', en: '2 glasses', ar: 'كأسان')),
    NutritionPortion(id: 'small_glass', label: LocalizedPortionLabel(
      fr: 'Petit verre', en: 'Small glass', ar: 'كأس صغير')),
    NutritionPortion(id: 'medium_glass', label: LocalizedPortionLabel(
      fr: 'Verre moyen', en: 'Medium glass', ar: 'كأس متوسط')),
    NutritionPortion(id: 'large_glass', label: LocalizedPortionLabel(
      fr: 'Grand verre', en: 'Large glass', ar: 'كأس كبير')),
  ]),
];

MealNutritionProfile? candidateFor(String id) {
  if (mealFoodById(id) == null || nutritionProfileFor(id) != null) {
    return null;
  }
  for (final profile in candidateProfiles) {
    if (profile.foodId == id) return profile;
  }
  return null;
}

enum ObservedUnit { natural, grams, millilitres }
enum PortionStage { editing, reviewing, simulated, retired }
enum FixtureOwner { a, b }

// Identity is deliberately non-const; no demographics or patient identifiers.
final class PortionContext {
  PortionContext(this.owner, this.epoch);
  final FixtureOwner owner;
  final int epoch;
}

// Fixed-point thousandths in the explicitly chosen measured unit.
// Technical representation only, never a clinical range or a conversion.
// Arabic-Indic/Persian numerals and a single decimal separator are accepted.
// Grouping, exponents, signs, whitespace inside, non-finite and zero rejected.
int? parseMeasured(String input, ObservedUnit unit) {
  if (unit == ObservedUnit.natural || input.length > 32) return null;
  final b = StringBuffer();
  for (final code in input.trim().runes) {
    if (code >= 0x0660 && code <= 0x0669) {
      b.writeCharCode(48 + code - 0x0660);
    } else if (code >= 0x06F0 && code <= 0x06F9) {
      b.writeCharCode(48 + code - 0x06F0);
    } else if (code == 0x066B || code == 44) {
      b.write('.');
    } else {
      b.writeCharCode(code);
    }
  }
  final text = b.toString();
  if (!RegExp(r'^[0-9]{1,6}(\.[0-9]{1,3})?$').hasMatch(text)) return null;
  final parts = text.split('.');
  final value = int.parse(parts.first) * 1000 +
      (parts.length == 2 ? int.parse(parts.last.padRight(3, '0')) : 0);
  if (value <= 0) return null;
  // Match the existing grams serializer technical storage bound, not a
  // recommended amount. mL has no runtime storage contract yet.
  if (unit == ObservedUnit.grams && value > 3000000) return null;
  return value;
}

final class ObservedPortion {
  ObservedPortion._(this.foodId, this.unit, this.portionId, this.thousandths);
  final String foodId;
  final ObservedUnit unit;
  final String? portionId;
  final int? thousandths;
}

final class PortionFlow {
  PortionFlow(PortionContext context) : _context = context {
    if (context.epoch <= 0) throw ArgumentError('invalid fixture epoch');
  }
  PortionContext _context;
  PortionStage _stage = PortionStage.editing;
  String? _foodId;
  ObservedPortion? _draft;
  ObservedPortion? _review;
  PortionStage get stage => _stage;
  String? get foodId => _foodId;
  ObservedPortion? get draft => _draft;
  ObservedPortion? get review => _review;

  bool selectFood(String foodId) {
    if (_stage != PortionStage.editing && _stage != PortionStage.reviewing) {
      return false;
    }
    _resetChoice();
    _foodId = null;
    if (candidateFor(foodId) == null) return false;
    _foodId = foodId;
    return true;
  }

  bool selectNatural(String portionId) {
    if (!_editable) return false;
    _resetChoice();
    final food = _foodId;
    if (food == null) return false;
    final profile = candidateFor(food);
    if (profile == null || !profile.portions.any((p) => p.id == portionId)) {
      return false;
    }
    _draft = ObservedPortion._(food, ObservedUnit.natural, portionId, null);
    return true;
  }

  bool enterMeasured(String input, ObservedUnit unit) {
    if (!_editable) return false;
    _resetChoice();
    final food = _foodId;
    if (food == null) return false;
    final expected = food == 'mint_tea' ? ObservedUnit.millilitres : ObservedUnit.grams;
    if (unit != expected) return false;
    final amount = parseMeasured(input, unit);
    if (amount == null) return false;
    _draft = ObservedPortion._(food, unit, null, amount);
    return true;
  }

  bool get _editable => _stage == PortionStage.editing || _stage == PortionStage.reviewing;
  ObservedPortion? beginReview() {
    if (_stage != PortionStage.editing || _draft == null) return null;
    final value = _draft!;
    final snapshot = ObservedPortion._(value.foodId, value.unit,
      value.portionId, value.thousandths);
    _review = snapshot;
    _stage = PortionStage.reviewing;
    return snapshot;
  }

  // A local simulated receipt only. Never writes a journal entry.
  ObservedPortion? confirm(ObservedPortion snapshot, {
    required PortionContext currentContext, required bool explicitlyConfirmed,
  }) {
    if (!identical(currentContext, _context)) {
      retire();
      return null;
    }
    if (!explicitlyConfirmed || _stage != PortionStage.reviewing ||
        !identical(snapshot, _review)) {
      return null;
    }
    _clear();
    _stage = PortionStage.simulated;
    return snapshot;
  }

  void cancelReview() {
    if (_stage != PortionStage.reviewing) return;
    _review = null;
    _stage = PortionStage.editing;
  }

  void discard() {
    if (_stage == PortionStage.retired) return;
    _clear();
    _stage = PortionStage.editing;
  }

  void changeContext(PortionContext next) {
    if (_stage == PortionStage.retired || identical(next, _context)) return;
    if (next.epoch <= _context.epoch) {
      retire();
      return;
    }
    _clear();
    _context = next;
    _stage = PortionStage.editing;
  }

  void retire() {
    _clear();
    _stage = PortionStage.retired;
  }

  void _resetChoice() {
    _draft = null;
    _review = null;
    _stage = PortionStage.editing;
  }

  void _clear() {
    _foodId = null;
    _draft = null;
    _review = null;
  }
}
