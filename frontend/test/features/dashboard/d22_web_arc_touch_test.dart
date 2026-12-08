import 'dart:math' as math;

import 'package:amina/features/dashboard/widgets/glucose_half_dial_input.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('Web arc: pointer selection, rapid return and outside scroll', (tester) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final controller = TextEditingController(text: '125');
    addTearDown(controller.dispose);
    final scroll = ScrollController();
    addTearDown(scroll.dispose);
    final calls = <double>[];
    double reading = 125;
    await tester.pumpWidget(MaterialApp(home: Scaffold(body:
      SingleChildScrollView(controller: scroll, child: Column(children: [
        StatefulBuilder(builder: (context, set) => GlucoseHalfDialInput(
          controller: controller, unit: 'mg/dL', valueMgdl: reading,
          onTextChanged: (_) {}, onToggleUnit: () {},
          onValueSelected: (mg) {
            calls.add(mg);
            set(() { reading = mg; controller.text = mg.round().toString(); });
          },
        )),
        const SizedBox(height: 1200),
      ])),
    )));
    final arc = find.byKey(const Key('glucose-half-dial-arc'));
    await tester.ensureVisible(arc);
    await tester.pumpAndSettle();
    final b = tester.getRect(arc);
    final center = Offset(b.center.dx, b.bottom - 18);
    final radius = math.min(b.width / 2 - 30, b.height - 35);
    final left = center - Offset(radius, 0);
    final right = center + Offset(radius, 0);
    final top = center - Offset(0, radius);
    final before = scroll.offset;
    await tester.tapAt(left);
    await tester.pump();
    expect(reading, 40);
    await tester.tapAt(right);
    await tester.pump();
    expect(reading, 320);
    await tester.tapAt(top);
    await tester.pump();
    expect(reading, 125);
    final gesture = await tester.startGesture(top, kind: PointerDeviceKind.touch);
    await gesture.moveTo(right);
    await gesture.moveTo(top);
    await gesture.up();
    await tester.pump();
    expect(calls.sublist(calls.length-3), [125,320,125]);
    expect(reading, 125);
    expect(scroll.offset, closeTo(before, .1));
    final savedCalls = calls.length;
    await tester.tapAt(center - const Offset(0, 10));
    await tester.pump();
    expect(calls.length, savedCalls);
    await tester.dragFrom(center - const Offset(0, 10), const Offset(0, -90));
    await tester.pumpAndSettle();
    expect(scroll.offset, greaterThan(before+10));
    expect(calls.length, savedCalls);
    expect(tester.takeException(), isNull);
  }, skip: !kIsWeb);
}
