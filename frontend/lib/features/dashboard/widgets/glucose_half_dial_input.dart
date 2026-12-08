import 'dart:math' as math;

import 'package:flutter/foundation.dart';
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
/// Shared eligibility/step rule; canonical value is supplied at event time.
double? d22AdjustedGlucose(double? reading, String unit, int direction) {
  if (direction != -1 && direction != 1) return null;
  if (unit != 'mg/dL' && unit != 'mmol/L') return null;
  if (reading == null || !reading.isFinite ||
      reading < GlucoseHalfDialInput.minScale ||
      reading > GlucoseHalfDialInput.maxScale) return null;
  final next = reading + direction * (unit == 'mmol/L' ? 1.8 : 1.0);
  if (next < GlucoseHalfDialInput.minScale ||
      next > GlucoseHalfDialInput.maxScale) return null;
  return next;
}

/// AURA: a single numeric editor above an illustrative arc, with step buttons.
/// Web offers a pointer-only arc; the numeric editor remains the keyboard
/// stop and exact step buttons remain available to assistive technology.
class GlucoseHalfDialInput extends StatelessWidget {
  const GlucoseHalfDialInput({
    super.key,
    required this.controller,
    required this.unit,
    required this.valueMgdl,
    required this.onTextChanged,
    required this.onValueSelected,
    required this.onToggleUnit,
    this.onStep,
  });

  final TextEditingController controller;
  final String unit;
  final double? valueMgdl;
  final ValueChanged<String> onTextChanged;
  final ValueChanged<double> onValueSelected;
  final VoidCallback? onToggleUnit;
  // Direction only: the form owns the live canonical reading.
  final ValueChanged<int>? onStep;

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
          ? (mg / 18.0).toStringAsFixed(1)
          : mg.round().toString();

  // Web ownership is limited to the visible track plus 8px margin.
  // Use the same geometry for the initial hit and subsequent moves.
  static bool _webArcContains(Offset point, Size size) {
    final center = Offset(size.width / 2, size.height - 18);
    final radius = math.min(size.width / 2 - 30, size.height - 35);
    final rel = point - center;
    return radius > 0 && rel.dy <= 16 &&
        (rel.distance - radius).abs() <= 24;
  }

  void _selectArc(Offset localPoint, Size size) {
    if (kIsWeb && !_webArcContains(localPoint, size)) return;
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
    // The Web parent checks the live value, so a rapid return to the
    // build-captured reading cannot be dropped.
    if (kIsWeb || mg != valueMgdl) onValueSelected(mg);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final reading = valueMgdl;
    final selected = reading != null && reading.isFinite
        ? reading.clamp(minScale, maxScale).toDouble() : null;
    final displayed = selected ?? 140.0;
    final lower = d22AdjustedGlucose(reading, unit, -1);
    final upper = d22AdjustedGlucose(reading, unit, 1);
    void stepBy(int direction) {
      final live = onStep;
      if (live != null) {
        live(direction);
      } else {
        final next = d22AdjustedGlucose(reading, unit, direction);
        if (next != null) onValueSelected(next);
      }
    }

    Widget button(bool increase) {
      final next = increase ? upper : lower;
      final label = increase
          ? _copy(context, 'Augmenter la glycémie', 'Increase glucose', 'زيادة قيمة الغلوكوز')
          : _copy(context, 'Diminuer la glycémie', 'Decrease glucose', 'خفض قيمة الغلوكوز');
      final control = Semantics(
        label: label,
        child: IconButton.outlined(
        key: Key(increase ? 'glucose-half-dial-plus' : 'glucose-half-dial-minus'),
        onPressed: next == null ? null : () => stepBy(increase ? 1 : -1),
        icon: Icon(increase ? Icons.add_rounded : Icons.remove_rounded),
        style: IconButton.styleFrom(
          minimumSize: const Size(48, 48),
          tapTargetSize: MaterialTapTargetSize.padded,
          backgroundColor: colors.surface.withValues(alpha: .90),
          side: BorderSide(color: colors.outlineVariant),
        ),
      ));
      // Web: the editor is the composite's single tab stop. Pointer and
      // assistive-technology button activation remain available; Up/Down
      // in the editor provide the same exact step without a focus transfer.
      return kIsWeb ? ExcludeFocusTraversal(child: control) : control;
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
                          color: colors.outlineVariant.withValues(alpha: .75),
                        ),
                        boxShadow: [BoxShadow(
                          color: d22GlucoseDialAmbientColor(reading).withValues(alpha: .13),
                          blurRadius: 15, offset: const Offset(0, 5),
                        )],
                      ),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          CallbackShortcuts(
                            bindings: kIsWeb ? <ShortcutActivator, VoidCallback>{
                              const SingleActivator(LogicalKeyboardKey.arrowUp): () {
                                stepBy(1);
                              },
                              const SingleActivator(LogicalKeyboardKey.arrowDown): () {
                                stepBy(-1);
                              },
                            } : const <ShortcutActivator, VoidCallback>{},
                            child: Semantics(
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
                          )),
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
          final painter = CustomPaint(
            key: const Key('glucose-half-dial-arc'),
            painter: _PremiumGlucoseArcPainter(
              hitSize: size,
              fraction: d22DialFractionForMgdl(displayed),
              hasValue: selected != null,
              outline: colors.outlineVariant,
              accent: d22GlucoseDialAmbientColor(valueMgdl),
              dark: theme.brightness == Brightness.dark,
            ),
          );
          if (kIsWeb) {
            // Pointer-only: no additional focus or semantics node.
            // Outside the annulus, the enclosing ScrollView owns gestures.
            return Center(child: SizedBox(
              key: const Key('glucose-half-dial-gesture'),
              width: size.width, height: size.height,
              child: _DialPointerSurface(
                key: const Key('glucose-half-dial-touch-surface'),
                onPoint: (point) => _selectArc(point, size),
                child: ExcludeSemantics(child: painter),
              ),
            ));
          }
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
                        onIncrease: upper == null ? null : () => stepBy(1),
                        onDecrease: lower == null ? null : () => stepBy(-1),
                        child: painter,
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
          kIsWeb ? _copy(context,
            'Touche ou glisse sur l’arc, saisis le nombre ou utilise −/+ et ↑/↓.',
            'Tap or drag the arc, enter the number, or use −/+ and ↑/↓.',
            'المس القوس أو حرّك المؤشر عليه، أو أدخل الرقم أو استخدم −/+ والسهمين ↑/↓.',
          ) : _copy(context,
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

class _PremiumGlucoseArcPainter extends CustomPainter {
  const _PremiumGlucoseArcPainter({
    required this.hitSize,
    required this.fraction,
    required this.hasValue,
    required this.outline,
    required this.accent,
    required this.dark,
  });

  final Size hitSize;
  final double fraction;
  final bool hasValue;
  final Color outline;
  final Color accent;
  final bool dark;

  @override
  bool hitTest(Offset position) {
    if (kIsWeb) return GlucoseHalfDialInput._webArcContains(position, hitSize);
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
    // AURA: five exact bands, a thicker continuous arc, and restrained
    // color-matched halo. No per-pixel or 210-segment painting loop.
    const thickness = 32.0;
    for (var i = 0; i < _d22ArcKnots.length - 1; i++) {
      final begin = _d22ArcKnots[i];
      final end = _d22ArcKnots[i + 1];
      final bandColor = d22IllustrativeGlucoseArcColor(
        (_d22MgKnots[i] + _d22MgKnots[i + 1]) / 2,
      );
      canvas.drawArc(rect, math.pi + begin * math.pi,
        (end - begin) * math.pi, false, Paint()
          ..color = bandColor.withValues(alpha: dark ? .30 : .24)
          ..style = PaintingStyle.stroke
          ..strokeWidth = thickness + 8
          ..strokeCap = StrokeCap.butt
          ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 8));
    }
    for (var i = 0; i < _d22ArcKnots.length - 1; i++) {
      final begin = _d22ArcKnots[i];
      final end = _d22ArcKnots[i + 1];
      final bandColor = d22IllustrativeGlucoseArcColor(
        (_d22MgKnots[i] + _d22MgKnots[i + 1]) / 2,
      );
      canvas.drawArc(rect, math.pi + begin * math.pi,
        (end - begin) * math.pi + (i < _d22ArcKnots.length - 2 ? .003 : 0),
        false, Paint()
          ..color = bandColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = thickness
          ..strokeCap = StrokeCap.butt);
    }
    for (final endValue in [40.0, 320.0]) {
      final theta = math.pi + d22DialFractionForMgdl(endValue) * math.pi;
      final pos = Offset(center.dx + radius * math.cos(theta),
        center.dy + radius * math.sin(theta));
      canvas.drawCircle(pos, thickness / 2,
        Paint()..color = d22IllustrativeGlucoseArcColor(endValue));
    }
    // Thin inner light edge, without changing the clinical palette.
    canvas.drawArc(Rect.fromCircle(center: center, radius: radius - 11),
      math.pi + .02, math.pi - .04, false, Paint()
        ..color = Colors.white.withValues(alpha: dark ? .16 : .27)
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2.0
        ..strokeCap = StrokeCap.round);

    // Fine radial separators, aligned to real reference boundaries.
    final separator = Paint()
      ..color = Colors.white.withValues(alpha: .75)
      ..strokeWidth = 2.4
      ..strokeCap = StrokeCap.round;
    for (final mg in [70.0, 90.0, 160.0, 180.0]) {
      final angle = math.pi + d22DialFractionForMgdl(mg) * math.pi;
      canvas.drawLine(
        Offset(
          center.dx + (radius - 14) * math.cos(angle),
          center.dy + (radius - 14) * math.sin(angle),
        ),
        Offset(
          center.dx + (radius + 14) * math.cos(angle),
          center.dy + (radius + 14) * math.sin(angle),
        ),
        separator,
      );
    }

    if (!hasValue) return;
    final theta = math.pi + fraction * math.pi;
    final cursor = Offset(
      center.dx + radius * math.cos(theta),
      center.dy + radius * math.sin(theta),
    );
    final haloColor = Color.lerp(
      accent, Colors.black, dark ? 0.23 : 0.30,
    )!;
    canvas.drawCircle(cursor, 23, Paint()
      ..color = haloColor.withValues(alpha: .30)
      ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 8));
    canvas.drawCircle(cursor, 17, Paint()..color = Colors.white);
    canvas.drawCircle(cursor, 13, Paint()..color = haloColor);
    canvas.drawCircle(cursor, 4.4, Paint()..color = Colors.white);
  }

  @override
  bool shouldRepaint(covariant _PremiumGlucoseArcPainter old) =>
      hitSize != old.hitSize || fraction != old.fraction || hasValue != old.hasValue ||
      outline != old.outline || accent != old.accent || dark != old.dark;
}
