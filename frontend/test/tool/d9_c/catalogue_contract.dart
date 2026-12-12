// D9-C1 isolated vocabulary and fixed-point display contract.
// No new nutrient evidence, conversion, recommendation, storage or network.
import 'package:amina/core/data/meal_food_catalog.dart';
import 'package:amina/core/data/nutrition_catalog.dart';
import '../d9_a/portion_observation.dart';
import '../d9_b/meal_draft.dart';

const pieceChoices = <NutritionPortion>[
  NutritionPortion(id:'half_piece',label:LocalizedPortionLabel(
    fr:'½ pièce',en:'½ piece',ar:'نصف قطعة')),
  NutritionPortion(id:'one_piece',label:LocalizedPortionLabel(
    fr:'1 pièce',en:'1 piece',ar:'قطعة واحدة')),
  NutritionPortion(id:'two_pieces',label:LocalizedPortionLabel(
    fr:'2 pièces',en:'2 pieces',ar:'قطعتان')),
  NutritionPortion(id:'small_piece',label:LocalizedPortionLabel(
    fr:'Petite pièce',en:'Small piece',ar:'قطعة صغيرة')),
  NutritionPortion(id:'medium_piece',label:LocalizedPortionLabel(
    fr:'Pièce moyenne',en:'Medium piece',ar:'قطعة متوسطة')),
  NutritionPortion(id:'large_piece',label:LocalizedPortionLabel(
    fr:'Grande pièce',en:'Large piece',ar:'قطعة كبيرة')),
];

const bowlChoices = <NutritionPortion>[
  NutritionPortion(id:'half_bowl',label:LocalizedPortionLabel(
    fr:'½ bol',en:'½ bowl',ar:'نصف زلافة')),
  NutritionPortion(id:'one_bowl',label:LocalizedPortionLabel(
    fr:'1 bol',en:'1 bowl',ar:'زلافة واحدة')),
  NutritionPortion(id:'two_bowls',label:LocalizedPortionLabel(
    fr:'2 bols',en:'2 bowls',ar:'زلافتان')),
  NutritionPortion(id:'small_bowl',label:LocalizedPortionLabel(
    fr:'Petit bol',en:'Small bowl',ar:'زلافة صغيرة')),
  NutritionPortion(id:'medium_bowl',label:LocalizedPortionLabel(
    fr:'Bol moyen',en:'Medium bowl',ar:'زلافة متوسطة')),
  NutritionPortion(id:'large_bowl',label:LocalizedPortionLabel(
    fr:'Grand bol',en:'Large bowl',ar:'زلافة كبيرة')),
];

// Explicit identity allowlist, not a category-based inference. Shared labels
// describe an observed unit, never a shared weight or nutritional equivalence.
const extensionProfiles = <MealNutritionProfile>[
  MealNutritionProfile(foodId:'baghrir',portions:pieceChoices),
  MealNutritionProfile(foodId:'harcha',portions:pieceChoices),
  MealNutritionProfile(foodId:'batbout',portions:pieceChoices),
  MealNutritionProfile(foodId:'krachel',portions:pieceChoices),
  MealNutritionProfile(foodId:'bissara',portions:bowlChoices),
  MealNutritionProfile(foodId:'chebakia',portions:pieceChoices),
];

MealNutritionProfile? catalogueProfile(String id) {
  if (mealFoodById(id) == null) return null;
  final existing = nutritionProfileFor(id) ?? candidateFor(id);
  if (existing != null) return existing;
  for (final p in extensionProfiles) {
    if (p.foodId == id) return p;
  }
  return null;
}

// One exact string for display and re-edit. U+066B is deliberately used for
// three fractional digits: a Western comma or dot may mean thousands.
// A visible input hint and separator control are required in the later UI.
String? exactMeasureText(int thousandths, QuantityKind kind,
    {required bool arabic}) {
  if (thousandths <= 0 || thousandths > 999999999) return null;
  if (kind != QuantityKind.grams && kind != QuantityKind.millilitres) {
    return null;
  }
  final whole = thousandths ~/ 1000;
  final tail = (thousandths % 1000).toString().padLeft(3,'0')
      .replaceFirst(RegExp(r'0+$'),'');
  final separator = arabic || tail.length == 3 ? '٫' : ',';
  final text = tail.isEmpty ? '$whole' : '$whole$separator$tail';
  // Fail closed on any future drift in the inherited input contract.
  return explicitMealMeasure(text,kind) == thousandths ? text : null;
}

Map<String,int> coverageCounts() {
  final result = <String,int>{
    'foods':mealFoodCatalog.length,
    'runtimePortions':0,
    'baselinePortions':0,
    'candidatePortions':0,
    'withoutCandidatePortions':0,
  };
  for (final item in mealFoodCatalog) {
    final runtime = nutritionProfileFor(item.id);
    final baseline = runtime ?? candidateFor(item.id);
    final candidate = catalogueProfile(item.id);
    if (runtime != null && runtime.portions.isNotEmpty) {
      result['runtimePortions'] = result['runtimePortions']! + 1;
    }
    if (baseline != null && baseline.portions.isNotEmpty) {
      result['baselinePortions'] = result['baselinePortions']! + 1;
    }
    final key = candidate != null && candidate.portions.isNotEmpty
        ? 'candidatePortions' : 'withoutCandidatePortions';
    result[key] = result[key]! + 1;
  }
  return Map.unmodifiable(result);
}
