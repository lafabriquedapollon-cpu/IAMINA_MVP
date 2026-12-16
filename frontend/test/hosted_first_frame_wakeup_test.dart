import 'dart:async';
import 'package:flutter_test/flutter_test.dart';
import '../tool/hosted_first_frame_wakeup.dart';

void main() {
  testWidgets('D22 wakes only after 200 ms and cancels after true raster',
      (tester) async {
    final raster = Completer<void>();
    final attempts = <int>[];
    var done = false;
    final pending = awaitHostedFirstFrame(
      rasterized: raster.future, requestFrame: attempts.add,
    ).then((_) { done = true; });
    await tester.pump(const Duration(milliseconds: 199));
    expect(attempts, isEmpty);
    expect(done, isFalse);
    await tester.pump(const Duration(milliseconds: 1));
    expect(attempts, [1]);
    expect(done, isFalse);
    raster.complete();
    await tester.pump();
    await pending;
    await tester.pump(const Duration(seconds: 3));
    expect(attempts, [1]);
    expect(done, isTrue);
  });

  testWidgets('D22 bounds requests at five without inventing readiness',
      (tester) async {
    final raster = Completer<void>();
    final attempts = <int>[];
    var done = false;
    final pending = awaitHostedFirstFrame(
      rasterized: raster.future, requestFrame: attempts.add,
    ).then((_) { done = true; });
    await tester.pump(const Duration(seconds: 3));
    expect(attempts, [1, 2, 3, 4, 5]);
    expect(done, isFalse);
    raster.complete();
    await tester.pump();
    await pending;
    expect(done, isTrue);
  });

  testWidgets('D22 already complete raster does not request extra frames',
      (tester) async {
    final attempts = <int>[];
    final pending = awaitHostedFirstFrame(
      rasterized: Future<void>.value(), requestFrame: attempts.add,
    );
    await tester.pump();
    await pending;
    await tester.pump(const Duration(seconds: 2));
    expect(attempts, isEmpty);
  });
}
