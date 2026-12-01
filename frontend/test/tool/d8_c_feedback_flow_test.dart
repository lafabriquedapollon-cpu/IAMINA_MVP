import 'package:flutter_test/flutter_test.dart';
import 'd8_c/feedback_flow.dart';

void main() {
  late FeedbackContext a;
  late FeedbackFlow flow;
  setUp(() {
    a = FeedbackContext(FixtureOwner.a, FixtureLanguage.fr, 1);
    flow = FeedbackFlow(a);
  });
  FeedbackPreview prepare({String text = 'Navigation confuse'}) {
    expect(flow.edit(category: FeedbackCategory.usability, comment: text), isTrue);
    return flow.review()!;
  }
  Confirmation confirm(FeedbackPreview p, {bool agreed = true, FeedbackContext? context}) =>
      flow.confirm(p, currentContext: context ?? a, explicitlyConfirmed: agreed);
  void cleared() {
    expect(flow.category, isNull);
    expect(flow.comment, '');
    expect(flow.pending, isNull);
  }

  test('invalid fixture epoch rejected', () {
    expect(() => FeedbackFlow(const FeedbackContext(FixtureOwner.a, FixtureLanguage.fr, 0)),
      throwsArgumentError);
  });
  test('default empty and no review', () {
    cleared();
    expect(flow.stage, FeedbackStage.editing);
    expect(flow.canReview, isFalse);
    expect(flow.review(), isNull);
  });
  test('category required; no implicit consent', () {
    expect(flow.edit(category: null, comment: 'test'), isTrue);
    expect(flow.review(), isNull);
  });
  test('category only permitted', () {
    final p = prepare(text: '');
    expect(p.category, FeedbackCategory.usability);
    expect(p.comment, '');
  });
  test('exact Unicode and whitespace preview', () {
    const text = '  اقتراح بسيط\nÉcran  ';
    final p = prepare(text: text);
    expect(p.comment, text);
    expect(p.category, FeedbackCategory.usability);
    expect(flow.pending, same(p));
    expect(flow.stage, FeedbackStage.reviewing);
  });
  test('no confirm without explicit action', () {
    final p = prepare();
    expect(confirm(p, agreed:false), Confirmation.denied);
    expect(flow.stage, FeedbackStage.reviewing);
  });
  test('single local simulation, no retained draft or replay', () {
    final p = prepare();
    expect(confirm(p), Confirmation.simulated);
    cleared();
    expect(flow.stage, FeedbackStage.simulated);
    expect(confirm(p), Confirmation.denied);
    expect(flow.review(), isNull);
    expect(flow.edit(category: FeedbackCategory.other,comment:'x'), isFalse);
  });
  test('all four categories exact', () {
    for(final c in FeedbackCategory.values) {
      flow.discard();
      expect(flow.edit(category:c,comment:'x'), isTrue);
      expect(flow.review()!.category,c);
    }
  });
  test('editing invalidates previous snapshot even same values', () {
    final old = prepare();
    final next = prepare();
    expect(confirm(old), Confirmation.denied);
    expect(confirm(next), Confirmation.simulated);
  });
  test('cancel review invalidates snapshot; draft remains editable', () {
    final p = prepare();
    flow.cancelReview();
    expect(flow.stage,FeedbackStage.editing);
    expect(flow.comment,'Navigation confuse');
    expect(confirm(p), Confirmation.denied);
    expect(confirm(flow.review()!), Confirmation.simulated);
  });
  test('discard clears all content and old confirmation', () {
    final p = prepare();
    flow.discard();
    cleared();
    expect(confirm(p), Confirmation.denied);
    expect(flow.review(),isNull);
  });
  test('owner transition clears all content', () {
    final p = prepare();
    final b = FeedbackContext(FixtureOwner.b,FixtureLanguage.fr,2);
    flow.changeContext(b);
    cleared();
    expect(confirm(p,context:b),Confirmation.denied);
    expect(flow.stage,FeedbackStage.editing);
  });
  test('A to B to A never restores earlier draft', () {
    final p=prepare();
    flow.changeContext(const FeedbackContext(FixtureOwner.b,FixtureLanguage.fr,2));
    final a2=FeedbackContext(FixtureOwner.a,FixtureLanguage.fr,3);
    flow.changeContext(a2);
    cleared();
    expect(confirm(p,context:a2),Confirmation.denied);
    expect(confirm(prepare(),context:a2),Confirmation.simulated);
  });
  test('locale change clears reviewed consent', () {
    final p=prepare();
    final ar=FeedbackContext(FixtureOwner.a,FixtureLanguage.ar,2);
    flow.changeContext(ar);
    cleared();
    expect(confirm(p,context:ar),Confirmation.denied);
  });
  test('same context values are not same authority', () {
    final p=prepare();
    final forged=FeedbackContext(FixtureOwner.a,FixtureLanguage.fr,1);
    expect(confirm(p,context:forged),Confirmation.denied);
    cleared();
    expect(flow.stage,FeedbackStage.retired);
  });
  test('stale context transition retires flow', () {
    prepare();
    flow.changeContext(const FeedbackContext(FixtureOwner.b,FixtureLanguage.fr,2));
    flow.changeContext(a);
    expect(flow.stage,FeedbackStage.retired);
    cleared();
  });
  test('old confirmation in new context fails closed', () {
    final p=prepare();
    flow.changeContext(const FeedbackContext(FixtureOwner.b,FixtureLanguage.fr,2));
    expect(confirm(p),Confirmation.denied);
    expect(flow.stage,FeedbackStage.retired);
    cleared();
  });
  test('snapshot from another flow rejected', () {
    final p=prepare();
    final other=FeedbackFlow(a);
    other.edit(category:FeedbackCategory.other,comment:'different');
    final q=other.review()!;
    expect(confirm(q),Confirmation.denied);
    expect(confirm(p),Confirmation.simulated);
  });
  test('500 Unicode scalars accepted without truncation', () {
    final text=List.filled(500,'😀').join();
    expect(prepare(text:text).comment,text);
  });
  test('501 scalars rejected and no old draft retained', () {
    final p=prepare();
    expect(flow.edit(category:FeedbackCategory.bug,comment:List.filled(501,'é').join()),isFalse);
    cleared();
    expect(flow.review(),isNull);
    expect(confirm(p),Confirmation.denied);
  });
  test('control and bidi hygiene rejects input without echo', () {
    for(final text in ['x\u0000','x\r','x\t','x\u202E','x\u2067','x\uFFFD']) {
      expect(flow.edit(category:FeedbackCategory.bug,comment:text),isFalse);
      cleared();
    }
  });
  test('retirement cannot be reopened', () {
    final p=prepare();
    flow.retire();
    cleared();
    flow.discard();
    flow.changeContext(const FeedbackContext(FixtureOwner.b,FixtureLanguage.ar,2));
    expect(flow.edit(category:FeedbackCategory.other,comment:'x'),isFalse);
    expect(confirm(p),Confirmation.denied);
    expect(flow.stage,FeedbackStage.retired);
  });
  test('fresh feedback after simulated result requires new action', () {
    expect(confirm(prepare()),Confirmation.simulated);
    flow.discard();
    cleared();
    expect(flow.review(),isNull);
    expect(confirm(prepare()),Confirmation.simulated);
  });
}
