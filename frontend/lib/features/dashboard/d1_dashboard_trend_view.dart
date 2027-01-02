import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:intl/intl.dart' show DateFormat;

import '../../core/domain/glucose_quantity_evidence.dart' show GlucoseConversionContract;
import '../../core/localization/dashboard_trend_localized_copy.dart';
import '../../core/theme/amina_visual_language.dart';
import '../../services/d1_journal_runtime_contract.dart';
import 'd1_dashboard_measure_snapshot_v1.dart';
import 'widgets/dashboard_trend_painter.dart';
import 'widgets/dashboard_trend_view.dart';

String _t(BuildContext context, String fr, String en, String ar) =>
    switch (Localizations.localeOf(context).languageCode) {
      'ar' => ar,
      'en' => en,
      _ => fr,
    };

String _exactAxisLabel(double mgDl, String unit) {
  // Axis ticks are nonnegative integers or exact quarter steps.
  final parts = mgDl.toString().split('.');
  final ten = BigInt.from(10);
  var n = BigInt.parse(parts.join());
  var d = ten.pow(parts.length == 2 ? parts.last.length : 0);
  final decimals = unit == 'mmol/L' ? 1 : 0;
  if (decimals == 1) {
    final factor = GlucoseConversionContract.mgDlPerMmolL.toString().split('.');
    n *= ten.pow(factor.last.length);
    d *= BigInt.parse(factor.join());
  }
  n *= ten.pow(decimals);
  final rounded = n ~/ d + ((n % d) * BigInt.two >= d ? BigInt.one : BigInt.zero);
  final digits = rounded.toString().padLeft(decimals + 1,'0');
  return decimals == 0 ? digits : '${digits.substring(0,digits.length-1)}.${digits.substring(digits.length-1)}';
}

/// The existing visual trend shell with a strictly descriptive point plot.
/// No Drift row, integer ID, targets, medication events or remote service.
class D1DashboardTrendView extends StatefulWidget {
  const D1DashboardTrendView({super.key, required this.snapshot});
  final D1DashboardMeasureSnapshotV1 snapshot;

  @override
  State<D1DashboardTrendView> createState() => _D1DashboardTrendViewState();
}

class _D1DashboardTrendViewState extends State<D1DashboardTrendView> {
  D1DashboardRangeV1 _range = D1DashboardRangeV1.last7Days;
  String? _selectedUuid;

  @override
  void didUpdateWidget(covariant D1DashboardTrendView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.snapshot, widget.snapshot)) {
      _selectedUuid = null;
    }
  }

  String _label(AppLocalizations l10n, D1DashboardRangeV1 value) =>
      switch (value) {
        D1DashboardRangeV1.last24Hours => l10n.dashboardTrendRangeHours(24),
        D1DashboardRangeV1.last7Days => l10n.dashboardTrendRangeDays(7),
        D1DashboardRangeV1.last14Days => l10n.dashboardTrendRangeDays(14),
        D1DashboardRangeV1.last30Days => l10n.dashboardTrendRangeDays(30),
      };

  void _selectRange(D1DashboardRangeV1 range) => setState(() {
    _range = range;
    _selectedUuid = null;
  });

  @override
  Widget build(BuildContext context) {
    final snapshot = widget.snapshot;
    final selection = snapshot.select(_range);
    final points = selection.points;
    final summary = selection.summary;
    final l10n = AppLocalizations.of(context)!;
    final rangeLabel = _label(l10n, _range);
    D1DashboardPointV1? selected;
    for (final point in points) {
      if (point.row.clientUuid == _selectedUuid) selected = point;
    }
    final unit = snapshot.displayUnit?.ucumCode;
    final locale = Localizations.localeOf(context).languageCode;
    final dateLocale = switch (locale) {
      'ar' => 'ar-MA',
      'en' => 'en-US',
      _ => 'fr-FR',
    };
    return DashboardTrendShell(
      count: points.isEmpty ? null : points.length,
      subtitle: _t(context,
        'Mesures observées · $rangeLabel',
        'Observed readings · $rangeLabel',
        'القياسات المسجلة · $rangeLabel'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          DashboardTrendRangeSelector(
            labels: D1DashboardRangeV1.values.map((r) => _label(l10n, r)).toList(),
            selectedIndex: D1DashboardRangeV1.values.indexOf(_range),
            onChanged: (index) => _selectRange(D1DashboardRangeV1.values[index]),
          ),
          const SizedBox(height: 14),
          if (points.isEmpty)
            DashboardTrendState(
              icon: Icons.insights_outlined,
              text: l10n.dashboardTrendEmpty,
            )
          else if (summary == null || unit == null)
            DashboardTrendState(
              icon: Icons.info_outline_rounded,
              text: _t(context, 'Graphique et résumé indisponibles pour cette plage.',
                'Chart and summary unavailable for this range.',
                'الرسم البياني والملخص غير متاحين لهذه الفترة.'),
            )
          else ...[
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: AminaVisualLanguage.cardDecoration(context, radius: 14),
              child: Text(
                '${_t(context, 'Moyenne observée', 'Observed average', 'المتوسط المسجل')}: ${summary.averageDisplay} $unit',
                key: const ValueKey('d1-dashboard-observed-average'),
                style: TextStyle(
                  fontWeight: FontWeight.w700,
                  color: AminaVisualLanguage.primaryText(context),
                ),
              ),
            ),
            const SizedBox(height: 12),
            Container(
              width: double.infinity,
              padding: const EdgeInsetsDirectional.fromSTEB(10, 12, 10, 10),
              decoration: BoxDecoration(
                color: AminaVisualLanguage.controlSurface(context),
                borderRadius: BorderRadius.circular(18),
                border: Border.all(color: AminaVisualLanguage.controlBorder(context)),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(unit, style: TextStyle(
                    fontSize: 11,
                    color: AminaVisualLanguage.secondary(context),
                  )),
                  SizedBox(
                    height: 250,
                    child: LayoutBuilder(builder: (context, constraints) {
                      final start = snapshot.asOf.subtract(_range.duration);
                      final axis = DashboardTrendTimeAxis(
                        start: start, end: snapshot.asOf,
                        left: DashboardTrendPainter.leftInset,
                        right: constraints.maxWidth - DashboardTrendPainter.rightInset,
                      );
                      return Semantics(
                        label: l10n.dashboardTrendPointCount(points.length),
                        child: GestureDetector(
                          behavior: HitTestBehavior.opaque,
                          onTapDown: (details) {
                            final at = axis.timeAt(details.localPosition.dx);
                            if (at == null) return;
                            D1DashboardPointV1? nearest;
                            int? distance;
                            for (final point in points) {
                              final delta = point.row.effectiveAt.difference(at).inMicroseconds.abs();
                              if (distance == null || delta < distance ||
                                  (delta == distance && point.row.clientUuid.compareTo(
                                    nearest!.row.clientUuid) < 0)) {
                                nearest = point;
                                distance = delta;
                              }
                            }
                            if (nearest != null) {
                              setState(() => _selectedUuid = nearest!.row.clientUuid);
                            }
                          },
                          child: CustomPaint(
                            key: const ValueKey('d1-dashboard-observed-plot'),
                            painter: _ObservedPointPainter(
                              axis: axis, points: points, unit: unit,
                              selectedUuid: _selectedUuid, dateLocale: dateLocale,
                              dark: Theme.of(context).brightness == Brightness.dark,
                            ),
                            child: const SizedBox.expand(),
                          ),
                        ),
                      );
                    }),
                  ),
                  Text(_t(context,
                    'Points observés, sans interpolation. Objectifs non vérifiés.',
                    'Observed points, without interpolation. Targets unverified.',
                    'نقاط مسجلة دون استيفاء. الأهداف غير مؤكدة.'),
                    style: TextStyle(fontSize: 11,
                      color: AminaVisualLanguage.secondary(context))),
                ],
              ),
            ),
            if (selected != null) ...[
              const SizedBox(height: 12),
              Text(
                '${selected.display?.numericText ?? "—"} ${selected.display?.unit.ucumCode ?? ""} · '
                '${DateFormat("d MMM · HH:mm", dateLocale).format(selected.row.effectiveAt.toLocal())}',
                key: const ValueKey('d1-dashboard-selected-point'),
              ),
              if (selected.row.format == D1JournalMeasureFormatV1.partialSource)
                Text(_t(context, 'Mesure historique : contexte indisponible.',
                  'Historical measure: context unavailable.', 'قياس سابق: السياق غير متاح.')),
            ],
          ],
        ],
      ),
    );
  }
}

/// Reuse the real elapsed-time axis/insets and exact axis tick-label policy.
/// Double conversion is for screen geometry only, not an aggregate or unit.
class _ObservedPointPainter extends CustomPainter {
  const _ObservedPointPainter({
    required this.axis, required this.points, required this.unit,
    required this.selectedUuid, required this.dateLocale, required this.dark,
  });

  final DashboardTrendTimeAxis axis;
  final List<D1DashboardPointV1> points;
  final String unit;
  final String? selectedUuid;
  final String dateLocale;
  final bool dark;

  @override
  void paint(Canvas canvas, Size size) {
    if (!axis.valid || points.isEmpty || size.height <= 42) return;
    // The parent only supplies a complete representable selected group.
    if (points.any((point) => point.canonicalMgDl == null)) return;
    final values = points.map((point) => double.parse(point.canonicalMgDl!));
    final maxY = math.max(300.0, (values.reduce(math.max) / 50).ceil() * 50.0);
    final rect = Rect.fromLTRB(axis.left, 12, axis.right, size.height - 30);
    final labelStyle = TextStyle(fontSize: 10.5,
      color: dark ? Colors.white : const Color(0xFF23483E));
    final grid = Paint()..color = (dark ? Colors.white : const Color(0xFF123E35))
        .withValues(alpha: .08);
    double y(double value) => rect.bottom - value / maxY * rect.height;
    for (var i = 0; i <= 4; i++) {
      final tick = maxY * i / 4;
      final cy = y(tick);
      canvas.drawLine(Offset(rect.left, cy), Offset(rect.right, cy), grid);
      final text = TextPainter(
        text: TextSpan(text: _exactAxisLabel(tick, unit),
          style: labelStyle),
        textDirection: TextDirection.ltr,
      )..layout(maxWidth: axis.left - 5);
      text.paint(canvas, Offset(axis.left - text.width - 5, cy - text.height / 2));
    }
    final labelFormat = DateFormat('d MMM · HH:mm', dateLocale);
    for (final at in [axis.start, axis.end]) {
      final label = TextPainter(
        text: TextSpan(text: labelFormat.format(at.toLocal()), style: labelStyle),
        textDirection: TextDirection.ltr,
      )..layout(maxWidth: rect.width / 2);
      final x = at == axis.start ? rect.left : rect.right - label.width;
      label.paint(canvas, Offset(x, rect.bottom + 8));
    }
    canvas.save();
    canvas.clipRect(rect.inflate(5));
    for (final point in points) {
      final at = point.row.effectiveAt;
      if (!axis.includes(at)) continue;
      final selected = point.row.clientUuid == selectedUuid;
      final position = Offset(axis.xFor(at),
        y(double.parse(point.canonicalMgDl!)));
      canvas.drawCircle(position, selected ? 5.0 : 3.0,
        Paint()..color = AminaVisualLanguage.forestDeep);
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _ObservedPointPainter oldDelegate) =>
      oldDelegate.axis.start != axis.start || oldDelegate.axis.end != axis.end ||
      oldDelegate.axis.left != axis.left || oldDelegate.axis.right != axis.right ||
      !identical(oldDelegate.points, points) || oldDelegate.unit != unit ||
      oldDelegate.selectedUuid != selectedUuid || oldDelegate.dark != dark ||
      oldDelegate.dateLocale != dateLocale;
}
