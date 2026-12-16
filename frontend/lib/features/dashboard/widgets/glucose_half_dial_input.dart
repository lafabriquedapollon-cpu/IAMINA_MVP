import 'dart:math' as math;

import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

/// Visual reference only, NOT the patient's prescribed glucose targets.
/// The five bands always show: red / amber / green / amber / red.
Color d22IllustrativeGlucoseArcColor(double mg) {
  if (mg < 70 || mg > 180) return const Color(0xFFCF475A);
  if (mg < 90 || mg > 160) return const Color(0xFFF0A447);
  return const Color(0xFF18A781);
}

/// Smooth ambient accent for the surrounding entry card, distinct from
/// medical safety classification. The five zones are illustrative only.
///
/// Use paired symmetric anchors so the background smoothly transitions
/// RED -> AMBER -> GREEN -> AMBER -> RED as the finger moves.
Color d22GlucoseDialAmbientColor(double? mgdl) {
  if (mgdl == null || !mgdl.isFinite) return const Color(0xFF198C78);
  const stops = <double>[40, 67, 82, 105, 145, 168, 187, 230];
  const accents = <Color>[
    Color(0xFFE36462),
    Color(0xFFE36462),
    Color(0xFFE9A348),
    Color(0xFF23A881),
    Color(0xFF23A881),
    Color(0xFFE9A348),
    Color(0xFFE36462),
    Color(0xFFE36462),
  ];
  final value = mgdl.clamp(stops.first, stops.last).toDouble();
  for (var i = 0; i < stops.length - 1; i++) {
    if (value <= stops[i + 1]) {
      final fraction =
          (value - stops[i]) / (stops[i + 1] - stops[i]);
      return Color.lerp(accents[i], accents[i + 1], fraction)!;
    }
  }
  return accents.last;
}

/// A visually descriptive zone; it NEVER substitutes for the separate
/// low-glucose safety warning or patient-specific glycemic targets.
enum D22GlucoseDialVisualZone {
  lowRed,
  lowAmber,
  centerGreen,
  highAmber,
  highRed,
}

D22GlucoseDialVisualZone? d22GlucoseDialVisualZone(double? mgdl) {
  if (mgdl == null || !mgdl.isFinite) return null;
  if (mgdl < 70) return D22GlucoseDialVisualZone.lowRed;
  if (mgdl < 90) return D22GlucoseDialVisualZone.lowAmber;
  if (mgdl <= 160) return D22GlucoseDialVisualZone.centerGreen;
  if (mgdl <= 180) return D22GlucoseDialVisualZone.highAmber;
  return D22GlucoseDialVisualZone.highRed;
}

/// A segmented dial deliberately gives more touch space to the central band.
/// Values remain physically expressed in mg/dL; this is presentation only.
/// Inverse and forward functions share the same breakpoints to avoid drift.
const _d22MgKnots = <double>[40, 70, 90, 160, 180, 320];
const _d22ArcKnots = <double>[0, .15, .29, .71, .85, 1];

double d22DialFractionForMgdl(double mg) {
  final value = mg.clamp(_d22MgKnots.first, _d22MgKnots.last).toDouble();
  for (var i = 0; i < _d22MgKnots.length - 1; i++) {
    if (value <= _d22MgKnots[i + 1]) {
      final t = (value - _d22MgKnots[i]) /
          (_d22MgKnots[i + 1] - _d22MgKnots[i]);
      return _d22ArcKnots[i] +
          t * (_d22ArcKnots[i + 1] - _d22ArcKnots[i]);
    }
  }
  return 1;
}

double d22DialMgdlForFraction(double fraction) {
  final value = fraction.clamp(0.0, 1.0).toDouble();
  for (var i = 0; i < _d22ArcKnots.length - 1; i++) {
    if (value <= _d22ArcKnots[i + 1]) {
      final t = (value - _d22ArcKnots[i]) /
          (_d22ArcKnots[i + 1] - _d22ArcKnots[i]);
      return _d22MgKnots[i] +
          t * (_d22MgKnots[i + 1] - _d22MgKnots[i]);
    }
  }
  return _d22MgKnots.last;
}

/// Actual reading input — keeps the existing journal save pipeline intact.
/// Touch/drag the half-ring, edit the number above it, or adjust by one
/// visible unit increment. The number and buttons are outside the track.
class GlucoseHalfDialInput extends StatelessWidget {
  const GlucoseHalfDialInput({
    super.key,
    required this.controller,
    required this.unit,
    required this.valueMgdl,
    required this.onTextChanged,
    required this.onValueSelected,
    required this.onToggleUnit,
    this.conversionFactor = 18.0,
  });

  final TextEditingController controller;
  final String unit;
  final double? valueMgdl;
  final ValueChanged<String> onTextChanged;
  final ValueChanged<double> onValueSelected;
  final VoidCallback? onToggleUnit;
  final double conversionFactor;

  static const double minScale = 40;
  static const double maxScale = 320;

  String _copy(BuildContext context, String fr, String en, String ar) =>
      switch (Localizations.localeOf(context).languageCode) {
        'fr' => fr,
        'ar' => ar,
        _ => en,
      };

  String _display(double mg) =>
      unit == 'mmol/L'
          ? (mg / conversionFactor).toStringAsFixed(1)
          : mg.round().toString();

  void _selectArc(Offset localPoint, Size size) {
    final center = Offset(size.width / 2, size.height - 18);
    final rel = localPoint - center;
    final radius = math.min(size.width / 2 - 30, size.height - 35);
    // Larger ~60px touch target around the track. Project a finger placed
    // slightly inside/outside the ring onto the real semicircle, so fast
    // drags remain responsive and never jump to the opposite end.
    if (rel.dy > 25 || rel.distance < radius * 0.38 ||
        rel.distance > radius + 76) return;
    final projectedY = math.min(rel.dy, 0.0);
    var radians = math.atan2(projectedY, rel.dx);
    if (radians <= 0) radians += math.pi * 2;
    final fraction = ((radians - math.pi) / math.pi).clamp(0.0, 1.0);
    final mg = d22DialMgdlForFraction(fraction).roundToDouble();
    // Update just the reading. Firing a platform haptic on *every* pixel
    // move slows iOS Safari down and can break finger tracking.
    if (mg != valueMgdl) onValueSelected(mg);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final reading = valueMgdl;
    final selected = reading != null && reading.isFinite
        ? reading.clamp(minScale, maxScale).toDouble() : null;
    final displayed = selected ?? 140.0;
    final step = unit == 'mmol/L' ? conversionFactor / 10 : 1.0;

    double? adjusted(int direction) {
      // No implicit default, and no silent clamp of a directly typed reading.
      if (reading == null || !reading.isFinite ||
          reading < minScale || reading > maxScale) return null;
      final next = reading + direction * step;
      if (next < minScale || next > maxScale) return null;
      return next;
    }
    final lower = adjusted(-1);
    final upper = adjusted(1);
    void adjust(double value) => onValueSelected(value);

    Widget button(bool increase) {
      final next = increase ? upper : lower;
      final label = increase
          ? _copy(context, 'Augmenter la glycémie', 'Increase glucose', 'زيادة قيمة الغلوكوز')
          : _copy(context, 'Diminuer la glycémie', 'Decrease glucose', 'خفض قيمة الغلوكوز');
      return Semantics(
        label: label,
        child: IconButton.outlined(
        key: Key(increase ? 'glucose-half-dial-plus' : 'glucose-half-dial-minus'),
        onPressed: next == null ? null : () => adjust(next),
        icon: Icon(increase ? Icons.add_rounded : Icons.remove_rounded),
        style: IconButton.styleFrom(
          minimumSize: const Size(48, 48),
          tapTargetSize: MaterialTapTargetSize.padded,
        ),
      ));
    }

    return Column(
      key: const Key('glucose-half-dial-input'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                _copy(context, 'SAISIE DIRECTE', 'DIRECT INPUT', 'إدخال مباشر'),
                style: theme.textTheme.labelSmall?.copyWith(
                  color: colors.onSurfaceVariant,
                  fontWeight: FontWeight.w800,
                  letterSpacing: 1,
                ),
              ),
            ),
            OutlinedButton(
              key: const Key('glucose-half-dial-unit-toggle'),
              onPressed: onToggleUnit,
              style: OutlinedButton.styleFrom(
                minimumSize: const Size(0, 46),
                padding: const EdgeInsets.symmetric(horizontal: 12),
                side: BorderSide(color: colors.outlineVariant),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(13),
                ),
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(unit, style: const TextStyle(
                    fontWeight: FontWeight.w800, fontSize: 13,
                  )),
                  const SizedBox(width: 7),
                  const Icon(Icons.swap_horiz_rounded, size: 19),
                  Text(unit == 'mg/dL' ? 'mmol/L' : 'mg/dL',
                      style: const TextStyle(fontSize: 12)),
                ],
              ),
            ),
          ],
        ),
        const SizedBox(height: 14),
        Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 354),
            child: LayoutBuilder(builder: (context, constraints) {
              final editor = Container(
                      key: const Key('glucose-half-dial-edit-center'),
                      padding: const EdgeInsets.fromLTRB(14, 7, 14, 10),
                      decoration: BoxDecoration(
                        color: colors.surface.withValues(alpha: .92),
                        borderRadius: BorderRadius.circular(19),
                        border: Border.all(
                          color: colors.outlineVariant.withValues(alpha: .55),
                        ),
                      ),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Semantics(
                            container: true,
                            label: _copy(context, 'Glycémie, saisie numérique',
                              'Glucose, numeric input', 'قياس الغلوكوز، إدخال رقمي'),
                            child: TextField(
                            key: const Key('glucose-input'),
                            controller: controller,
                            textAlign: TextAlign.center,
                            textDirection: TextDirection.ltr,
                            keyboardType: const TextInputType.numberWithOptions(
                              decimal: true,
                            ),
                            inputFormatters: [
                              FilteringTextInputFormatter.allow(RegExp(r'[0-9,.]')),
                            ],
                            style: TextStyle(
                              fontSize: 39,
                              height: 1.05,
                              letterSpacing: -1.5,
                              fontWeight: FontWeight.w800,
                              color: colors.onSurface,
                            ),
                            decoration: InputDecoration(
                              hintText: '—',
                              isDense: true,
                              contentPadding: EdgeInsets.zero,
                              border: InputBorder.none,
                              hintStyle: TextStyle(color: colors.onSurfaceVariant),
                            ),
                            onChanged: onTextChanged,
                            ),
                          ),
                          const SizedBox(height: 5),
                          Row(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Text(
                                unit,
                                style: theme.textTheme.labelSmall?.copyWith(
                                  color: colors.onSurfaceVariant,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                              const SizedBox(width: 6),
                              Icon(Icons.edit_rounded,
                                  color: colors.onSurfaceVariant, size: 13),
                            ],
                          ),
                        ],
                      ),
                    );
              // Keep the full text scaling: give the editor its own row when
              // the side-by-side layout would squeeze the numeric field.
              final stacked = constraints.maxWidth < 260 ||
                  MediaQuery.textScalerOf(context).scale(39) > 58;
              return FocusTraversalGroup(
                policy: WidgetOrderTraversalPolicy(),
                child: Directionality(
                textDirection: TextDirection.ltr,
                child: stacked
                    ? Column(children: [
                        editor,
                        const SizedBox(height: 8),
                        Row(mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                            children: [button(false), button(true)]),
                      ])
                    : Row(children: [
                        button(false),
                        const SizedBox(width: 8),
                        Expanded(child: editor),
                        const SizedBox(width: 8),
                        button(true),
                      ]),
              ));
            }),
          ),
        ),
        const SizedBox(height: 8),
        LayoutBuilder(builder: (context, limits) {
          final width = math.min(limits.maxWidth, 354.0);
          final size = Size(width, width * .59);
          return Center(
            child: SizedBox(
              key: const Key('glucose-half-dial-gesture'),
              width: size.width,
              height: size.height,
              child: Stack(
                alignment: Alignment.center,
                children: [
                  Positioned.fill(
                    // Only the painted annulus claims the gesture arena.
                    // The empty interior and the area outside the ring remain
                    // available to the enclosing ScrollView.
                    child: _DialPointerSurface(
                      key: const Key('glucose-half-dial-touch-surface'),
                      onPoint: (point) => _selectArc(point, size),
                      child: Semantics(
                        container: true,
                        label: _copy(context,
                          'Sélecteur de glycémie par demi-cercle',
                          'Semicircle glucose input',
                          'محدد الغلوكوز نصف الدائري',
                        ),
                        value: reading == null || !reading.isFinite
                            ? _copy(context, 'Aucune valeur', 'No value', 'لا قيمة')
                            : _display(valueMgdl!) + ' ' + unit,
                        increasedValue: upper == null ? null : '${_display(upper)} $unit',
                        decreasedValue: lower == null ? null : '${_display(lower)} $unit',
                        onIncrease: upper == null ? null : () => adjust(upper),
                        onDecrease: lower == null ? null : () => adjust(lower),
                        child: Stack(
                          fit: StackFit.expand,
                          children: [
                            // The ring owns the existing annular hit test.
                            // Retain its layer while the cursor moves.
                            RepaintBoundary(
                              key: const Key('glucose-half-dial-static-layer'),
                              child: CustomPaint(
                                key: const Key('glucose-half-dial-arc'),
                                painter: _GlucoseArcTrackPainter(
                                  hitSize: size,
                                  dark: theme.brightness == Brightness.dark,
                                ),
                              ),
                            ),
                            // Decorative cursor must never claim the gesture
                            // arena or alter the ring's hit-test geometry.
                            IgnorePointer(
                              child: RepaintBoundary(
                                key: const Key('glucose-half-dial-cursor-layer'),
                                child: CustomPaint(
                                  key: const Key('glucose-half-dial-cursor'),
                                  painter: _GlucoseArcCursorPainter(
                                    fraction: d22DialFractionForMgdl(displayed),
                                    hasValue: selected != null,
                                    accent: d22GlucoseDialAmbientColor(valueMgdl),
                                    dark: theme.brightness == Brightness.dark,
                                  ),
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          );
        }),
        const SizedBox(height: 10),
        // The physical dial increases left to right in every locale.
        // Keep the Arabic copy RTL, but anchor each guide to its actual end.
        Row(
          textDirection: TextDirection.ltr,
          children: [
            Expanded(
              child: Align(
                alignment: Alignment.centerLeft,
                child: _boundaryLabel(
                  context, colors,
                  _copy(context, 'Repère bas', 'Lower guide', 'الحد المرجعي الأدنى'),
                  _display(70), false,
                ),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Align(
                alignment: Alignment.centerRight,
                child: _boundaryLabel(
                  context, colors,
                  _copy(context, 'Repère haut', 'Upper guide', 'الحد المرجعي الأعلى'),
                  _display(180), true,
                ),
              ),
            ),
          ],
        ),
        const SizedBox(height: 13),
        Text(
          _copy(context,
            'Glisse sur l’arc, utilise −/+ ou touche le nombre.',
            'Drag the arc, use −/+ or tap the number.',
            'حرّك المؤشر على القوس أو استخدم −/+ أو المس الرقم.',
          ),
          key: const Key('glucose-half-dial-instruction'),
          textAlign: TextAlign.center,
          style: theme.textTheme.bodySmall?.copyWith(
            fontWeight: FontWeight.w600,
            color: colors.onSurface,
          ),
        ),
        const SizedBox(height: 6),
        Text(
          _copy(context,
            'Rouge hors repères · orange aux limites · vert au centre. Repères généraux, pas ta cible personnelle.',
            'Red outside guides · amber at boundaries · green between. General guides, not your personal target.',
            'الأحمر خارج الحدود والبرتقالي قربها والأخضر بينهما. مؤشرات عامة وليست هدفك الشخصي.',
          ),
          key: const Key('glucose-half-dial-guide-note'),
          textAlign: TextAlign.center,
          style: theme.textTheme.bodySmall?.copyWith(
            fontSize: 11,
            height: 1.4,
            color: colors.onSurfaceVariant,
          ),
        ),
      ],
    );
  }

  Widget _boundaryLabel(BuildContext context, ColorScheme colors,
      String label, String value, bool high) {
    final rtl = Directionality.of(context) == TextDirection.rtl;
    final alignRight = high;
    return Column(
      crossAxisAlignment: alignRight == rtl
          ? CrossAxisAlignment.start : CrossAxisAlignment.end,
      children: [
        Text(label,
          textAlign: high ? TextAlign.right : TextAlign.left,
          style: Theme.of(context).textTheme.labelSmall?.copyWith(
            color: colors.onSurfaceVariant, fontSize: 10,
          ),
        ),
        Text(value + ' ' + unit,
          key: Key(high ? 'glucose-half-dial-high-guide' : 'glucose-half-dial-low-guide'),
          textDirection: TextDirection.ltr,
          textAlign: high ? TextAlign.right : TextAlign.left,
          style: Theme.of(context).textTheme.labelMedium?.copyWith(
            color: colors.onSurface,
            fontWeight: FontWeight.w800,
          ),
        ),
      ],
    );
  }

}

class _DialPointerSurface extends StatefulWidget {
  const _DialPointerSurface({super.key, required this.onPoint, required this.child});
  final ValueChanged<Offset> onPoint;
  final Widget child;

  @override
  State<_DialPointerSurface> createState() => _DialPointerSurfaceState();
}

class _DialPointerSurfaceState extends State<_DialPointerSurface> {
  int? _pointer;

  @override
  Widget build(BuildContext context) => RawGestureDetector(
    behavior: HitTestBehavior.deferToChild,
    gestures: <Type, GestureRecognizerFactory>{
      EagerGestureRecognizer:
          GestureRecognizerFactoryWithHandlers<EagerGestureRecognizer>(
            EagerGestureRecognizer.new, (_) {},
          ),
    },
    child: Listener(
      behavior: HitTestBehavior.deferToChild,
      onPointerDown: (event) {
        if (_pointer != null || (event.buttons & kPrimaryButton) == 0) return;
        _pointer = event.pointer;
        widget.onPoint(event.localPosition);
      },
      onPointerMove: (event) {
        if (event.pointer == _pointer) widget.onPoint(event.localPosition);
      },
      onPointerUp: (event) {
        if (event.pointer == _pointer) _pointer = null;
      },
      onPointerCancel: (event) {
        if (event.pointer == _pointer) _pointer = null;
      },
      child: widget.child,
    ),
  );
}

class _GlucoseArcTrackPainter extends CustomPainter {
  const _GlucoseArcTrackPainter({
    required this.hitSize,
    required this.dark,
  });

  final Size hitSize;
  final bool dark;

  @override
  bool hitTest(Offset position) {
    final center = Offset(hitSize.width / 2, hitSize.height - 18);
    final radius = math.min(hitSize.width / 2 - 30, hitSize.height - 35);
    final rel = position - center;
    return rel.dy <= 25 &&
        rel.distance >= math.max(radius * .38, radius - 56) &&
        rel.distance <= radius + 36;
  }

  @override
  void paint(Canvas canvas, Size size) {
    final center = Offset(size.width / 2, size.height - 18);
    final radius = math.min(size.width / 2 - 30, size.height - 35);
    final rect = Rect.fromCircle(center: center, radius: radius);
    const segments = 210;

    // A subtle shadow + continuous arc. Round only the TWO outside ends;
    // overlapping rounded caps on every segment would create color bumps.
    canvas.drawArc(rect, math.pi, math.pi, false, Paint()
      ..color = Colors.black.withValues(alpha: dark ? .15 : .07)
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round
      ..strokeWidth = 31
      ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 7));

    final band = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 26
      ..strokeCap = StrokeCap.butt;
    for (var i = 0; i < segments; i++) {
      final f = (i + .5) / segments;
      band.color = d22IllustrativeGlucoseArcColor(
        d22DialMgdlForFraction(f),
      );
      canvas.drawArc(
        rect,
        math.pi + i * math.pi / segments,
        math.pi / segments + .004,
        false,
        band,
      );
    }

    for (final endValue in [40.0, 320.0]) {
      final theta = math.pi + d22DialFractionForMgdl(endValue) * math.pi;
      final pos = Offset(
        center.dx + radius * math.cos(theta),
        center.dy + radius * math.sin(theta),
      );
      canvas.drawCircle(
        pos, 13, Paint()..color = d22IllustrativeGlucoseArcColor(endValue),
      );
    }

    // Fine radial separators, aligned to real reference boundaries.
    final separator = Paint()
      ..color = Colors.white.withValues(alpha: .75)
      ..strokeWidth = 2.4
      ..strokeCap = StrokeCap.round;
    for (final mg in [70.0, 90.0, 160.0, 180.0]) {
      final angle = math.pi + d22DialFractionForMgdl(mg) * math.pi;
      canvas.drawLine(
        Offset(
          center.dx + (radius - 11) * math.cos(angle),
          center.dy + (radius - 11) * math.sin(angle),
        ),
        Offset(
          center.dx + (radius + 11) * math.cos(angle),
          center.dy + (radius + 11) * math.sin(angle),
        ),
        separator,
      );
    }

  }

  @override
  bool shouldRepaint(covariant _GlucoseArcTrackPainter old) =>
      hitSize != old.hitSize || dark != old.dark;
}

class _GlucoseArcCursorPainter extends CustomPainter {
  const _GlucoseArcCursorPainter({
    required this.fraction,
    required this.hasValue,
    required this.accent,
    required this.dark,
  });

  final double fraction;
  final bool hasValue;
  final Color accent;
  final bool dark;

  @override
  void paint(Canvas canvas, Size size) {
    if (!hasValue) return;
    final center = Offset(size.width / 2, size.height - 18);
    final radius = math.min(size.width / 2 - 30, size.height - 35);
    final theta = math.pi + fraction * math.pi;
    final cursor = Offset(
      center.dx + radius * math.cos(theta),
      center.dy + radius * math.sin(theta),
    );
    final haloColor = Color.lerp(
      accent, Colors.black, dark ? 0.23 : 0.30,
    )!;
    canvas.drawCircle(cursor, 23, Paint()
      ..color = haloColor.withValues(alpha: .17)
      ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 8));
    canvas.drawCircle(cursor, 17, Paint()..color = Colors.white);
    canvas.drawCircle(cursor, 13, Paint()..color = haloColor);
    canvas.drawCircle(cursor, 4.4, Paint()..color = Colors.white);
  }

  @override
  bool shouldRepaint(covariant _GlucoseArcCursorPainter old) =>
      fraction != old.fraction || hasValue != old.hasValue ||
      accent != old.accent || dark != old.dark;
}
