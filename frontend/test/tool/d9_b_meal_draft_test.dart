import 'package:amina/core/data/meal_food_catalog.dart';
import 'package:flutter_test/flutter_test.dart';
import 'd9_a/portion_observation.dart';
import 'd9_b/meal_draft.dart';

void main() {
  late MealLab lab;
  late MealSession a;
  setUp(() {
    lab = MealLab();
    a = lab.open(FixtureOwner.a);
  });
  int known([String id = 'fries']) => lab.addKnown(a, id)!;
  int unknown([String name = 'Plat maison']) => lab.addUnknown(a, name)!;
  bool natural(int id, [String portion = 'half_portion']) =>
      lab.setQuantity(a, id, QuantityKind.natural, portionId: portion);
  bool missing(int id) => lab.setQuantity(a, id, QuantityKind.unknown);
  MealReview ready() {
    final id = known();
    expect(natural(id), isTrue);
    return lab.beginReview(a)!;
  }
  test('new session starts empty and cannot review', () {
    expect(lab.rows(a), isEmpty);
    expect(lab.favorites(a), isEmpty);
    expect(lab.beginReview(a), isNull);
  });
  test('all known catalogue identities supported without duplicate known rows', () {
    expect(mealFoodById('rice'), isNotNull);
    expect(known('rice'), greaterThan(0));
    expect(lab.addKnown(a, 'rice'), isNull);
    expect(lab.addKnown(a, 'missing_fixture_food'), isNull);
    expect(lab.rows(a).single.foodId, 'rice');
  });
  test('multi-food order, independent choices and review', () {
    final f = known();
    final r = known('rice');
    final t = known('mint_tea');
    expect(natural(f), isTrue);
    expect(natural(r, 'one_bowl'), isTrue);
    expect(lab.setQuantity(a,t,QuantityKind.millilitres,raw:'125,5'), isTrue);
    final s = lab.beginReview(a)!;
    expect(s.rows.map((x)=>x.foodId), ['fries','rice','mint_tea']);
    expect(s.rows.map((x)=>x.portionId), ['half_portion','one_bowl',null]);
    expect(s.rows.last.thousandths,125500);
    expect(lab.confirm(a,s,explicitlyConfirmed:true),same(s));
    expect(lab.rows(a),isEmpty);
  });
  test('no implicit amount or review for partially completed meal', () {
    final f = known();
    known('rice');
    expect(natural(f),isTrue);
    expect(lab.beginReview(a),isNull);
  });
  test('quantity unknown must be explicitly chosen', () {
    final id=known();
    expect(lab.rows(a).single.kind,QuantityKind.unset);
    expect(missing(id),isTrue);
    expect(lab.beginReview(a)!.rows.single.kind,QuantityKind.unknown);
  });
  test('unknown name is separate from catalogue even if it resembles food', () {
    unknown('Frites');
    expect(lab.rows(a).single.foodId,isNull);
    expect(lab.rows(a).single.unknownName,'Frites');
    expect(lab.favorites(a),isEmpty);
  });
  test('French and Arabic unknown names, spaces normalized, no fuzzy matching', () {
    expect(unknownFoodName('  Salade  maison  '),'Salade maison');
    expect(unknownFoodName('طبق مغربي'),'طبق مغربي');
    expect(unknownFoodName('Crème d’orge'),'Crème d’orge');
    expect(unknownFoodName('١٢٣'),isNull);
  });
  test('unknown names reject controls, markup, bidi and oversized input', () {
    for(final raw in ['',' ','<b>riz</b>','riz\nthé','riz\tthé',
      'riz\u202Ethé','riz\u0000','https://example.com',
      List.filled(81,'a').join()]) {
      expect(unknownFoodName(raw),isNull,reason:raw);
      expect(lab.addUnknown(a,raw),isNull);
    }
  });
  test('unknown name dedup normalizes case and spaces', () {
    unknown('Plat maison');
    expect(lab.addUnknown(a,'  PLAT  maison '),isNull);
    expect(lab.rows(a),hasLength(1));
  });
  test('unknown can explicitly have no known quantity or measured g/mL', () {
    final id=unknown();
    expect(missing(id),isTrue);
    expect(lab.beginReview(a)!.rows.single.thousandths,isNull);
    expect(lab.setQuantity(a,id,QuantityKind.grams,raw:'45,25'),isTrue);
    expect(lab.rows(a).single.thousandths,45250);
    expect(lab.setQuantity(a,id,QuantityKind.millilitres,raw:'١٢٥٫٥'),isTrue);
    expect(lab.rows(a).single.thousandths,125500);
    expect(lab.setQuantity(a,id,QuantityKind.natural,portionId:'one_bowl'),isFalse);
    expect(lab.beginReview(a),isNull);
  });
  test('unknown rename invalidates quantity and prior review', () {
    final id=unknown();
    expect(missing(id),isTrue);
    final s=lab.beginReview(a)!;
    expect(lab.renameUnknown(a,id,'Autre plat'),isTrue);
    expect(lab.rows(a).single.kind,QuantityKind.unset);
    expect(lab.confirm(a,s,explicitlyConfirmed:true),isNull);
  });
  test('invalid unknown rename removes old name, blocks review and supports repair', () {
    final id=unknown();
    expect(missing(id),isTrue);
    expect(lab.renameUnknown(a,id,'<invalid>'),isFalse);
    expect(lab.rows(a).single.unknownName,isNull);
    expect(missing(id),isFalse);
    expect(lab.beginReview(a),isNull);
    expect(lab.renameUnknown(a,id,'Plat corrigé'),isTrue);
    expect(missing(id),isTrue);
    expect(lab.beginReview(a),isNotNull);
  });
  test('duplicate rename fails closed', () {
    final first=unknown();
    final second=unknown('Autre');
    expect(lab.renameUnknown(a,second,'PLAT MAISON'),isFalse);
    expect(lab.rows(a).first.id,first);
    expect(lab.rows(a).last.unknownName,isNull);
  });
  test('cross-food natural portion rejected and old choice cleared', () {
    final f=known();
    expect(natural(f),isTrue);
    final s=lab.beginReview(a)!;
    expect(natural(f,'one_bowl'),isFalse);
    expect(lab.rows(a).single.kind,QuantityKind.unset);
    expect(lab.confirm(a,s,explicitlyConfirmed:true),isNull);
  });
  test('unit mismatch D9-A preserved and no implicit conversion', () {
    final f=known();
    final t=known('mint_tea');
    expect(lab.setQuantity(a,f,QuantityKind.millilitres,raw:'100'),isFalse);
    expect(lab.setQuantity(a,t,QuantityKind.grams,raw:'100'),isFalse);
    expect(lab.rows(a).every((x)=>x.kind==QuantityKind.unset),isTrue);
  });
  test('decimal grouping ambiguity rejected, explicit exact values supported', () {
    for (final raw in ['1,000','12.345','١٢,٣٤٥','۱,۰۰۰','1,000.1',
        '١٬٢٣٤','NaN','Infinity','-1','0','1e2']) {
      expect(explicitMealMeasure(raw,QuantityKind.grams),isNull,reason:raw);
    }
    expect(explicitMealMeasure('0.125',QuantityKind.grams),125);
    expect(explicitMealMeasure('١٫١٢٥',QuantityKind.grams),1125);
    expect(explicitMealMeasure('125,25',QuantityKind.grams),125250);
    expect(explicitMealMeasure('1000',QuantityKind.grams),1000000);
    expect(explicitMealMeasure('3000.01',QuantityKind.grams),isNull);
  });
  test('mixed quantity payload rejected; stale valid amount removed', () {
    final id=known();
    expect(natural(id),isTrue);
    expect(lab.setQuantity(a,id,QuantityKind.grams,raw:'100',
      portionId:'half_portion'),isFalse);
    expect(lab.rows(a).single.kind,QuantityKind.unset);
    expect(lab.setQuantity(a,id,QuantityKind.unknown,raw:'100'),isFalse);
  });
  test('invalid edit of one line preserves independent other line', () {
    final f=known();
    final r=known('rice');
    expect(natural(f),isTrue);
    expect(natural(r,'one_bowl'),isTrue);
    expect(lab.setQuantity(a,f,QuantityKind.grams,raw:'NaN'),isFalse);
    expect(lab.rows(a).last.portionId,'one_bowl');
    expect(lab.beginReview(a),isNull);
  });
  test('remove row invalidates review and does not reuse row identity', () {
    final f=known();
    expect(natural(f),isTrue);
    final s=lab.beginReview(a)!;
    expect(lab.remove(a,f),isTrue);
    final next=known();
    expect(next,isNot(f));
    expect(lab.setQuantity(a,f,QuantityKind.unknown),isFalse);
    expect(lab.confirm(a,s,explicitlyConfirmed:true),isNull);
  });
  test('review immutable and explicit confirmation only once', () {
    final s=ready();
    expect(()=>s.rows.clear(),throwsUnsupportedError);
    expect(()=>lab.rows(a).clear(),throwsUnsupportedError);
    expect(lab.confirm(a,s,explicitlyConfirmed:false),isNull);
    expect(lab.review(a),same(s));
    expect(lab.confirm(a,s,explicitlyConfirmed:true),same(s));
    expect(lab.confirm(a,s,explicitlyConfirmed:true),isNull);
  });
  test('second review replaces first even without edits', () {
    final s=ready();
    final next=lab.beginReview(a)!;
    expect(lab.confirm(a,s,explicitlyConfirmed:true),isNull);
    expect(lab.confirm(a,next,explicitlyConfirmed:true),same(next));
  });
  test('cancel keeps draft and requires new review', () {
    final s=ready();
    expect(lab.cancelReview(a),isTrue);
    expect(lab.rows(a),hasLength(1));
    expect(lab.confirm(a,s,explicitlyConfirmed:true),isNull);
    expect(lab.beginReview(a),isNotNull);
  });
  test('discard clears draft and review but not explicit favorites', () {
    final s=ready();
    expect(lab.setFavorite(a,'rice',true),isTrue);
    expect(lab.discard(a),isTrue);
    expect(lab.confirm(a,s,explicitlyConfirmed:true),isNull);
    expect(lab.rows(a),isEmpty);
    expect(lab.favorites(a),{'rice'});
  });
  test('favorites never auto-select or accept unknown names', () {
    expect(lab.setFavorite(a,'rice',true),isTrue);
    expect(lab.setFavorite(a,'Plat maison',true),isFalse);
    expect(lab.rows(a),isEmpty);
    expect(lab.setFavorite(a,'rice',false),isTrue);
    expect(lab.favorites(a),isEmpty);
  });
  test('favorites are immutable snapshots', () {
    expect(lab.setFavorite(a,'rice',true),isTrue);
    final snapshot=lab.favorites(a);
    expect(()=>snapshot.clear(),throwsUnsupportedError);
    expect(lab.setFavorite(a,'fries',true),isTrue);
    expect(snapshot,{'rice'});
  });
  test('owner A B A: favorites separate, draft never restored', () {
    final s=ready();
    expect(lab.setFavorite(a,'rice',true),isTrue);
    final b=lab.open(FixtureOwner.b);
    expect(lab.rows(b),isEmpty);
    expect(lab.favorites(b),isEmpty);
    expect(lab.setFavorite(b,'fries',true),isTrue);
    final a2=lab.open(FixtureOwner.a);
    expect(lab.favorites(a2),{'rice'});
    expect(lab.rows(a2),isEmpty);
    expect(lab.confirm(a2,s,explicitlyConfirmed:true),isNull);
    final b2=lab.open(FixtureOwner.b);
    expect(lab.favorites(b2),{'fries'});
  });
  test('stale session cannot read, write, review, remove or discard active state', () {
    final old=ready();
    final b=lab.open(FixtureOwner.b);
    final id=lab.addKnown(b,'rice')!;
    expect(lab.rows(a),isEmpty);
    expect(lab.favorites(a),isEmpty);
    expect(lab.review(a),isNull);
    expect(lab.addKnown(a,'fries'),isNull);
    expect(lab.addUnknown(a,'Plat maison'),isNull);
    expect(lab.setFavorite(a,'rice',true),isFalse);
    expect(lab.setQuantity(a,id,QuantityKind.unknown),isFalse);
    expect(lab.renameUnknown(a,id,'Autre'),isFalse);
    expect(lab.remove(a,id),isFalse);
    expect(lab.discard(a),isFalse);
    expect(lab.cancelReview(a),isFalse);
    expect(lab.beginReview(a),isNull);
    expect(lab.confirm(a,old,explicitlyConfirmed:true),isNull);
    expect(lab.rows(b).single.id,id);
  });
  test('same owner new session invalidates prior capability', () {
    final old=ready();
    final next=lab.open(FixtureOwner.a);
    expect(lab.rows(next),isEmpty);
    expect(lab.confirm(a,old,explicitlyConfirmed:true),isNull);
    expect(lab.addKnown(a,'rice'),isNull);
  });
  test('lock prevents all old session actions', () {
    final s=ready();
    lab.lock();
    expect(lab.rows(a),isEmpty);
    expect(lab.favorites(a),isEmpty);
    expect(lab.addKnown(a,'rice'),isNull);
    expect(lab.setFavorite(a,'rice',true),isFalse);
    expect(lab.confirm(a,s,explicitlyConfirmed:true),isNull);
  });
  test('foreign lab session and snapshot rejected', () {
    final other=MealLab();
    final foreign=other.open(FixtureOwner.a);
    final s=ready();
    expect(other.rows(a),isEmpty);
    expect(lab.addKnown(foreign,'rice'),isNull);
    expect(other.confirm(foreign,s,explicitlyConfirmed:true),isNull);
    expect(lab.review(a),same(s));
  });
  test('new lab has no persistence, even for same owner', () {
    expect(lab.setFavorite(a,'rice',true),isTrue);
    ready();
    final other=MealLab();
    final next=other.open(FixtureOwner.a);
    expect(other.rows(next),isEmpty);
    expect(other.favorites(next),isEmpty);
  });
  test('bounded lines and stable IDs, removal permits another explicit entry', () {
    for(var i=0;i<MealLab.maxLines;i++) {
      expect(lab.addUnknown(a,'Plat $i'),isNotNull);
    }
    expect(lab.addUnknown(a,'Plat supplémentaire'),isNull);
    final last=lab.rows(a).last.id;
    expect(lab.remove(a,lab.rows(a).first.id),isTrue);
    expect(lab.addUnknown(a,'Plat supplémentaire'),greaterThan(last));
  });
  test('favorites bound and idempotent explicit selection', () {
    final ids=mealFoodCatalog.map((x)=>x.id).toSet().take(MealLab.maxFavorites+1).toList();
    expect(ids,hasLength(MealLab.maxFavorites+1));
    for(final id in ids.take(MealLab.maxFavorites)) {
      expect(lab.setFavorite(a,id,true),isTrue);
    }
    expect(lab.setFavorite(a,ids.first,true),isTrue);
    expect(lab.setFavorite(a,ids.last,true),isFalse);
    expect(lab.favorites(a),hasLength(MealLab.maxFavorites));
    expect(lab.setFavorite(a,ids.first,false),isTrue);
    expect(lab.setFavorite(a,ids.last,true),isTrue);
  });
}
