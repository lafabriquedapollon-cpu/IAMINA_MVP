import 'package:amina/core/data/meal_food_catalog.dart';
import 'package:amina/core/data/nutrition_catalog.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'd9_a/portion_observation.dart';

void main() {
  late PortionContext scope;
  late PortionFlow flow;
  setUp(() {
    scope = PortionContext(FixtureOwner.a, 1);
    flow = PortionFlow(scope);
  });
  ObservedPortion ready({String food = 'fries', String portion = 'half_portion'}) {
    expect(flow.selectFood(food), isTrue);
    expect(flow.selectNatural(portion), isTrue);
    return flow.beginReview()!;
  }
  ObservedPortion? confirm(ObservedPortion p, {bool agreed = true, PortionContext? context}) =>
      flow.confirm(p, currentContext: context ?? scope, explicitlyConfirmed: agreed);
  void cleared() {
    expect(flow.foodId, isNull);
    expect(flow.draft, isNull);
    expect(flow.review, isNull);
  }

  test('delta uses exactly three actual catalogue IDs and no existing nutrition profile', () {
    expect(candidateProfiles.map((p) => p.foodId), ['fries','rice','mint_tea']);
    for (final profile in candidateProfiles) {
      expect(mealFoodById(profile.foodId), isNotNull);
      expect(nutritionProfileFor(profile.foodId), isNull);
      expect(candidateFor(profile.foodId), same(profile));
    }
  });
  test('no duplicate option IDs, no numeric nutrition or conversion', () {
    for (final profile in candidateProfiles) {
      expect(profile.portions.map((p)=>p.id).toSet().length,profile.portions.length);
      expect(profile.carbohydrate,isNull);
      for (final p in profile.portions) {
        expect([p.grams,p.gramsLow,p.gramsHigh],everyElement(isNull));
        expect(estimateCarbsForPortion(profile.foodId,p),isNull);
        expect(p.label.fr,isNotEmpty);
        expect(p.label.en,isNotEmpty);
        expect(p.label.ar,isNotEmpty);
      }
    }
  });
  test('exact local vocabulary and ordering, no preferred option', () {
    expect(candidateFor('fries')!.portions.map((p)=>p.id),
      ['half_portion','one_portion','two_portions','small_portion','medium_portion','large_portion']);
    expect(candidateFor('rice')!.portions.map((p)=>p.id),
      ['half_plate','one_plate','two_plates','small_plate','medium_plate','large_plate','half_bowl','one_bowl','two_bowls']);
    final tea=candidateFor('mint_tea')!;
    expect(tea.portions.map((p)=>p.id), ['half_glass','one_glass','two_glasses','small_glass','medium_glass','large_glass']);
    expect(tea.portions.first.label.forLocale(const Locale('fr')),'½ verre');
    expect(tea.portions.first.label.forLocale(const Locale('ar')),'نصف كأس');
    expect(tea.portions.first.label.forLocale(const Locale('en')),'½ glass');
    expect(flow.selectFood('mint_tea'),isTrue);
    expect(flow.draft,isNull);
  });
  test('existing catalogue not duplicated or overridden', () {
    for(final id in ['msemen','harira','couscous','moroccan_bread','banana']) {
      expect(nutritionProfileFor(id),isNotNull);
      expect(candidateFor(id),isNull);
    }
    expect(candidateFor('unknown'),isNull);
  });
  test('no default observation or confirmation', () {
    cleared();
    expect(flow.beginReview(),isNull);
    expect(flow.selectFood('rice'),isTrue);
    expect(flow.beginReview(),isNull);
  });
  test('natural observation exact and no numeric amount', () {
    final p=ready(food:'rice',portion:'half_bowl');
    expect(p.foodId,'rice');
    expect(p.unit,ObservedUnit.natural);
    expect(p.portionId,'half_bowl');
    expect(p.thousandths,isNull);
    expect(confirm(p,agreed:false),isNull);
    expect(confirm(p),same(p));
    cleared();
    expect(flow.stage,PortionStage.simulated);
    expect(confirm(p),isNull);
  });
  test('every option is selectable and requires review', () {
    for(final profile in candidateProfiles) {
      for(final option in profile.portions) {
        flow.discard();
        final p=ready(food:profile.foodId,portion:option.id);
        expect(p.portionId,option.id);
        expect(confirm(p),same(p));
      }
    }
  });
  test('unknown option clears prior observation', () {
    final p=ready();
    expect(flow.selectNatural('one_glass'),isFalse);
    expect(flow.draft,isNull);
    expect(confirm(p),isNull);
    expect(flow.beginReview(),isNull);
  });
  test('switching food clears previous choice and review', () {
    final p=ready();
    expect(flow.selectFood('rice'),isTrue);
    expect(flow.draft,isNull);
    expect(flow.review,isNull);
    expect(confirm(p),isNull);
  });
  test('unknown food clears stale state', () {
    final p=ready();
    expect(flow.selectFood('unknown'),isFalse);
    cleared();
    expect(confirm(p),isNull);
  });
  test('explicit gram quantity is exact fixed point, not inferred', () {
    expect(flow.selectFood('fries'),isTrue);
    expect(flow.enterMeasured('125,25',ObservedUnit.grams),isTrue);
    final p=flow.beginReview()!;
    expect(p.thousandths,125250);
    expect(p.unit,ObservedUnit.grams);
    expect(p.portionId,isNull);
    expect(confirm(p),same(p));
  });
  test('explicit Arabic mL quantity is not a gram conversion', () {
    expect(flow.selectFood('mint_tea'),isTrue);
    expect(flow.enterMeasured('١٢٥٫٥',ObservedUnit.millilitres),isTrue);
    final p=flow.beginReview()!;
    expect(p.thousandths,125500);
    expect(p.unit,ObservedUnit.millilitres);
    expect(p.portionId,isNull);
  });
  test('unit mismatch never silently converts', () {
    final p=ready(food:'mint_tea',portion:'one_glass');
    expect(flow.enterMeasured('100',ObservedUnit.grams),isFalse);
    expect(flow.draft,isNull);
    expect(confirm(p),isNull);
    expect(flow.selectFood('rice'),isTrue);
    expect(flow.enterMeasured('100',ObservedUnit.millilitres),isFalse);
    expect(flow.enterMeasured('100',ObservedUnit.natural),isFalse);
  });
  test('exact parser accepts only finite positive decimal observations', () {
    expect(parseMeasured('0.001',ObservedUnit.grams),1);
    expect(parseMeasured('3000',ObservedUnit.grams),3000000);
    expect(parseMeasured('۱۲٫۳۴۵',ObservedUnit.millilitres),12345);
    expect(parseMeasured(' 12,5 ',ObservedUnit.grams),12500);
    expect(parseMeasured('999999.999',ObservedUnit.millilitres),999999999);
    for(final s in ['','0','-1','+1','NaN','Infinity','1e2','1 000','1,000.2',
      '1٫2٫3','12.1234','1٬000','0.000','3000.001','1000000','1\n2','1g','١٢abc']) {
      expect(parseMeasured(s,ObservedUnit.grams),isNull,reason:'invalid syntax or technical bound');
    }
    expect(parseMeasured('1',ObservedUnit.natural),isNull);
  });
  test('invalid number invalidates old natural review', () {
    final p=ready();
    expect(flow.enterMeasured('NaN',ObservedUnit.grams),isFalse);
    expect(flow.draft,isNull);
    expect(flow.review,isNull);
    expect(confirm(p),isNull);
  });
  test('invalid number invalidates old measured review', () {
    flow.selectFood('rice');
    flow.enterMeasured('100',ObservedUnit.grams);
    final p=flow.beginReview()!;
    expect(flow.enterMeasured('0',ObservedUnit.grams),isFalse);
    expect(flow.beginReview(),isNull);
    expect(confirm(p),isNull);
  });
  test('natural replaces measured and measured replaces natural', () {
    ready();
    expect(flow.enterMeasured('50',ObservedUnit.grams),isTrue);
    expect(flow.draft!.portionId,isNull);
    expect(flow.selectNatural('small_portion'),isTrue);
    expect(flow.draft!.thousandths,isNull);
  });
  test('same choice edited after review requires fresh snapshot', () {
    final p=ready();
    flow.selectNatural('half_portion');
    final q=flow.beginReview()!;
    expect(confirm(p),isNull);
    expect(confirm(q),same(q));
  });
  test('cancel review keeps choice but invalidates review identity', () {
    final p=ready();
    flow.cancelReview();
    expect(flow.stage,PortionStage.editing);
    expect(flow.draft!.portionId,'half_portion');
    expect(confirm(p),isNull);
    expect(confirm(flow.beginReview()!),isNotNull);
  });
  test('discard clears and prevents stale confirmation', () {
    final p=ready();
    flow.discard();
    cleared();
    expect(confirm(p),isNull);
  });
  test('A to B to A never restores a draft', () {
    final p=ready();
    final b=PortionContext(FixtureOwner.b,2);
    flow.changeContext(b);
    cleared();
    expect(confirm(p,context:b),isNull);
    final a2=PortionContext(FixtureOwner.a,3);
    flow.changeContext(a2);
    cleared();
    expect(confirm(p,context:a2),isNull);
  });
  test('forged scope with identical values retires flow', () {
    final p=ready();
    expect(confirm(p,context:PortionContext(FixtureOwner.a,1)),isNull);
    expect(flow.stage,PortionStage.retired);
    cleared();
  });
  test('stale scope cannot be restored', () {
    ready();
    flow.changeContext(PortionContext(FixtureOwner.b,2));
    flow.changeContext(scope);
    expect(flow.stage,PortionStage.retired);
    cleared();
  });
  test('other instance snapshot never accepted', () {
    final p=ready();
    final other=PortionFlow(scope);
    other.selectFood('fries');
    other.selectNatural('half_portion');
    final q=other.beginReview()!;
    expect(confirm(q),isNull);
    expect(confirm(p),same(p));
  });
  test('simulated and retired flows refuse editing', () {
    expect(confirm(ready()),isNotNull);
    expect(flow.selectFood('rice'),isFalse);
    expect(flow.selectNatural('half_plate'),isFalse);
    expect(flow.enterMeasured('10',ObservedUnit.grams),isFalse);
    flow.retire();
    flow.discard();
    expect(flow.selectFood('rice'),isFalse);
    cleared();
  });
  test('invalid context epoch rejected', () {
    expect(()=>PortionFlow(PortionContext(FixtureOwner.a,0)),throwsArgumentError);
  });
}
