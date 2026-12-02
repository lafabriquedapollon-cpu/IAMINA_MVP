import 'dart:convert';
import 'package:amina/core/data/meal_food_catalog.dart';
import 'package:amina/core/data/nutrition_catalog.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'd9_a/portion_observation.dart';
import 'd9_b/meal_draft.dart';
import 'd9_c/catalogue_contract.dart';

void main() {
  test('complete pinned catalogue identity inventory', () {
    expect(mealFoodCatalogVersion,'3.19.0-palestine-core-b33');
    final ids = mealFoodCatalog.map((f)=>f.id).toList();
    expect(ids,hasLength(401));
    expect(ids.toSet(),hasLength(401));
    for (final f in mealFoodCatalog) {
      expect(mealFoodById(f.id),same(f));
      expect(f.fr.trim(),isNotEmpty);
      expect(f.en.trim(),isNotEmpty);
      expect(f.ar.trim(),isNotEmpty);
    }
  });
  test('region tags measured rather than guessed from geography', () {
    expect(mealFoodsForRegion(MealFoodRegion.morocco),hasLength(66));
    expect(mealFoodsForRegion(MealFoodRegion.gulf),hasLength(106));
    expect(mealFoodsForRegion(MealFoodRegion.universal),hasLength(251));
  });
  test('all existing profiles retained exactly', () {
    expect(mealNutritionProfiles,hasLength(7));
    for (final p in mealNutritionProfiles) {
      expect(mealFoodById(p.foodId),isNotNull);
      expect(catalogueProfile(p.foodId),same(p));
    }
    for (final p in candidateProfiles) {
      expect(catalogueProfile(p.foodId),same(p));
    }
  });
  test('no candidate duplicates or orphan identities', () {
    final ids=extensionProfiles.map((p)=>p.foodId).toSet();
    expect(ids,{'baghrir','harcha','batbout','krachel','bissara','chebakia'});
    expect(ids.length,extensionProfiles.length);
    for(final p in extensionProfiles) {
      expect(mealFoodById(p.foodId),isNotNull);
      expect(nutritionProfileFor(p.foodId),isNull);
      expect(candidateFor(p.foodId),isNull);
      expect(catalogueProfile(p.foodId),same(p));
    }
  });
  test('new choices contain no numeric equivalence or nutrient claim', () {
    for(final p in extensionProfiles) {
      expect(p.carbohydrate,isNull);
      expect(p.portions,hasLength(6));
      expect(p.portions.map((x)=>x.id).toSet(),hasLength(6));
      for(final x in p.portions) {
        expect(x.grams,isNull);
        expect(x.gramsLow,isNull);
        expect(x.gramsHigh,isNull);
        for(final lang in ['fr','en','ar']) {
          expect(x.label.forLocale(Locale(lang)).trim(),isNotEmpty);
        }
        expect(estimateCarbsForPortion(p.foodId,x),isNull);
      }
    }
  });
  test('explicit natural units not inferred for other foods', () {
    expect(catalogueProfile('bissara')!.portions,same(bowlChoices));
    expect(catalogueProfile('baghrir')!.portions,same(pieceChoices));
    expect(catalogueProfile('tajine')!.portions,isEmpty);
    expect(catalogueProfile('apple')!.portions,isEmpty);
    expect(catalogueProfile('not-a-food'),isNull);
    expect(catalogueProfile(' BAGHRIR '),isNull);
  });
  test('global coverage exact and report aggregate only', () {
    final counts=coverageCounts();
    expect(counts,{
      'foods':401,'runtimePortions':5,'baselinePortions':8,
      'candidatePortions':14,'withoutCandidatePortions':387,
    });
    expect(()=>counts.clear(),throwsUnsupportedError);
    final categories=<String,Map<String,int>>{};
    for(final cat in MealFoodCategory.values) {
      final foods=mealFoodsForCategory(cat);
      categories[cat.name]={
        'foods':foods.length,
        'covered':foods.where((f)=>catalogueProfile(f.id)?.portions.isNotEmpty==true).length,
      };
    }
    final regions=<String,Map<String,int>>{};
    for(final reg in MealFoodRegion.values) {
      final foods=mealFoodsForRegion(reg);
      regions[reg.name]={
        'foods':foods.length,
        'covered':foods.where((f)=>catalogueProfile(f.id)?.portions.isNotEmpty==true).length,
      };
    }
    // Synthetic catalogue metadata only; no patient identifiers or observations.
    debugPrint('D9C_COVERAGE ${jsonEncode({
      'version':mealFoodCatalogVersion,'counts':counts,
      'categories':categories,'regions':regions,
    })}');
  });
  test('French exact integers and one or two fractional digits', () {
    expect(exactMeasureText(1000,QuantityKind.grams,arabic:false),'1');
    expect(exactMeasureText(125500,QuantityKind.grams,arabic:false),'125,5');
    expect(exactMeasureText(125250,QuantityKind.grams,arabic:false),'125,25');
    expect(exactMeasureText(10,QuantityKind.grams,arabic:false),'0,01');
  });
  test('three decimal digits always have a non-grouping separator', () {
    for(final n in [1,125,1001,1125,12345,999999,1000125]) {
      final text=exactMeasureText(n,QuantityKind.millilitres,arabic:false)!;
      expect(text,contains('٫'));
      expect(explicitMealMeasure(text,QuantityKind.millilitres),n);
      expect(text, isNot(contains(',')));
    }
  });
  test('Arabic rendering uses the same unambiguous decimal delimiter', () {
    expect(exactMeasureText(125500,QuantityKind.millilitres,arabic:true),'125٫5');
    expect(exactMeasureText(1125,QuantityKind.grams,arabic:true),'1٫125');
    expect(exactMeasureText(1000,QuantityKind.grams,arabic:true),'1');
  });
  test('measured unit boundaries fail closed', () {
    for(final ar in [false,true]) {
      for(final n in [-1,0,1000000000]) {
        for(final kind in [QuantityKind.grams,QuantityKind.millilitres]) {
          expect(exactMeasureText(n,kind,arabic:ar),isNull);
        }
      }
      expect(exactMeasureText(3000000,QuantityKind.grams,arabic:ar),'3000');
      expect(exactMeasureText(3000001,QuantityKind.grams,arabic:ar),isNull);
      expect(exactMeasureText(999999999,QuantityKind.millilitres,arabic:ar),'999999٫999');
      for(final k in [QuantityKind.unset,QuantityKind.unknown,QuantityKind.natural]) {
        expect(exactMeasureText(1000,k,arabic:ar),isNull);
      }
    }
  });
  test('all fractional thousandths round trip at representative boundaries', () {
    for(final ar in [false,true]) {
      for(final kind in [QuantityKind.grams,QuantityKind.millilitres]) {
        final bases=kind==QuantityKind.grams ? [0,1,999,1000,2999] :
          [0,1,999,1000,999999];
        for(final base in bases) {
          for(var fraction=0;fraction<1000;fraction++) {
            final n=base*1000+fraction;
            if(n==0) continue;
            final text=exactMeasureText(n,kind,arabic:ar);
            expect(text,isNotNull,reason:'$kind $n $ar');
            expect(explicitMealMeasure(text!,kind),n);
          }
        }
      }
    }
  });
  test('ambiguous grouping remains rejected; no relaxation of parser', () {
    for(final raw in ['1,000','1.125','١٢,٣٤٥','١٬٢٣٤','1 000','NaN','1e3']) {
      expect(explicitMealMeasure(raw,QuantityKind.grams),isNull);
      expect(explicitMealMeasure(raw,QuantityKind.millilitres),isNull);
    }
    expect(explicitMealMeasure('١٫١٢٥',QuantityKind.millilitres),1125);
  });
}
