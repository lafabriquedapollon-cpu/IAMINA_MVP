import 'package:flutter_test/flutter_test.dart';
import '../../tool/d8_b/weight_change.dart';

WeightObservation row(String id, String date, int grams, {String owner = 'fixture-a'}) =>
    WeightObservation(owner: owner, id: id, date: date, grams: grams,
        source: WeightSource.syntheticFixture);

WeightChange run(Iterable<WeightObservation> rows,
        {String owner = 'fixture-a', String asOf = '2026-12-01'}) =>
    describeWeightChange(expectedOwner: owner, asOfDate: asOf, observations: rows);

void refused(WeightChange result, WeightChangeStatus status) {
  expect(result.status, status);
  expect(result.deltaGrams, isNull);
  expect(result.first, isNull);
  expect(result.last, isNull);
  expect(result.count, 0);
}

void main() {
  final a = row('a', '2026-11-01', 80500);
  final b = row('b', '2026-11-15', 79125);
  final c = row('c', '2026-12-01', 80000);
  test('empty', () => refused(run([]), WeightChangeStatus.insufficient));
  test('single', () => refused(run([a]), WeightChangeStatus.insufficient));
  test('replay alone is insufficient', () => refused(run([a, a]), WeightChangeStatus.insufficient));
  test('negative exact endpoint difference', () {
    final result = run([b, a]);
    expect(result.status, WeightChangeStatus.available);
    expect(result.deltaGrams, -1375);
    expect(result.first, same(a));
    expect(result.last, same(b));
    expect(result.count, 2);
  });
  test('positive exact endpoint difference', () {
    final result = run([b, c]);
    expect(result.status, WeightChangeStatus.available);
    expect(result.deltaGrams, 875);
  });
  test('flat measured difference, not normality', () {
    final result = run([a, row('z', '2026-11-02', 80500)]);
    expect(result.status, WeightChangeStatus.available);
    expect(result.deltaGrams, 0);
  });
  test('all orders, replay and middle reading preserve endpoints', () {
    for (final items in [[a,b,c], [a,c,b], [b,a,c], [b,c,a], [c,a,b], [c,b,a], [c,a,b,c,a]]) {
      final result = run(items);
      expect(result.status, WeightChangeStatus.available);
      expect(result.deltaGrams, -500);
      expect(result.count, 3);
      expect(result.first, same(a));
      expect(result.last, same(c));
    }
  });
  test('replay by equal value, not identity', () {
    final result = run([a,b,row('a','2026-11-01',80500)]);
    expect(result.deltaGrams, -1375);
    expect(result.count, 2);
  });
  test('same id, different date or value conflicts', () {
    for (final other in [row('a','2026-11-02',80500), row('a','2026-11-01',80501)]) {
      refused(run([a,b,other]), WeightChangeStatus.conflict);
    }
  });
  test('same date, distinct id is ambiguous even with equal value', () {
    for (final grams in [80500,80501]) {
      refused(run([a,b,row('z','2026-11-01',grams)]), WeightChangeStatus.conflict);
    }
  });
  test('invalid or future date invalidates full result', () {
    for (final date in ['2026-02-29','2026-04-31','2026-00-01','2026-01-00',
        '2026-1-01','2026-01-01T00:00:00Z','0000-01-01','2026-12-02','2026-11-01\n']) {
      refused(run([a,b,row('z',date,80000)]), WeightChangeStatus.invalid);
    }
  });
  test('leap day accepted', () {
    expect(run([row('l','2024-02-29',80000),a]).deltaGrams,500);
  });
  test('invalid as-of date and scope', () {
    refused(run([a,b],asOf:'2026-13-01'),WeightChangeStatus.invalid);
    refused(run([a,b],owner:' '),WeightChangeStatus.invalid);
  });
  test('invalid mass or id fails closed', () {
    for (final grams in [0,-1,9007199254740992]) {
      refused(run([a,b,row('z','2026-11-20',grams)]),WeightChangeStatus.invalid);
    }
    for (final id in ['', ' ', ' z']) {
      refused(run([a,b,row(id,'2026-11-20',80000)]),WeightChangeStatus.invalid);
    }
  });
  test('integer arithmetic at Web representation edge', () {
    final result=run([row('lo','2026-11-01',1),row('hi','2026-11-02',9007199254740991)]);
    expect(result.deltaGrams,9007199254740990);
  });
  test('mixed owner denies entire result independent of order', () {
    final other=row('a','2026-11-01',80500,owner:'fixture-b');
    refused(run([a,b,other]),WeightChangeStatus.scopeMismatch);
    refused(run([other,a,b]),WeightChangeStatus.scopeMismatch);
    refused(run([a,b],owner:'fixture-b'),WeightChangeStatus.scopeMismatch);
  });
  test('separate owner and repeated execution cannot inherit prior result', () {
    expect(run([a,b]).deltaGrams,-1375);
    final other=row('a','2026-11-01',80500,owner:'fixture-b');
    refused(run([other],owner:'fixture-b'),WeightChangeStatus.insufficient);
    refused(run([]),WeightChangeStatus.insufficient);
    expect(run([a,b]).deltaGrams,-1375);
  });
  test('invalid beats conflict independently of input order', () {
    final bad=row('z','2026-11-20',0);
    final duplicate=row('a','2026-11-02',80500);
    refused(run([a,duplicate,bad]),WeightChangeStatus.invalid);
    refused(run([bad,a,duplicate]),WeightChangeStatus.invalid);
  });
}
