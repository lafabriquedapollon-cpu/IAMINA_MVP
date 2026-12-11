part of 'reports_screen.dart';

class _ReportView extends StatelessWidget {
  final _Stats stats;
  final int days;
  final ValueChanged<int> onDaysChanged;

  const _ReportView({
    required this.stats,
    required this.days,
    required this.onDaysChanged,
  });

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final isWide = constraints.maxWidth >= 900;
        final horizontalPadding = constraints.maxWidth >= 1200
            ? 36.0
            : constraints.maxWidth >= 700
                ? 26.0
                : 18.0;

        return SingleChildScrollView(
          padding: EdgeInsetsDirectional.fromSTEB(
            horizontalPadding,
            22,
            horizontalPadding,
            96,
          ),
          child: Align(
            alignment: AlignmentDirectional.topCenter,
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 1180),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  _Header(days: days, onDaysChanged: onDaysChanged),
                  const SizedBox(height: 18),
                  if (stats.logs.isEmpty)
                    _EmptyReport(days: days)
                  else ...[
                    _Metrics(stats: stats),
                    const SizedBox(height: 18),
                    if (isWide)
                      Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Expanded(
                            flex: 7,
                            child: _Distribution(stats: stats),
                          ),
                          const SizedBox(width: 18),
                          Expanded(flex: 5, child: _Latest(stats: stats)),
                        ],
                      )
                    else ...[
                      _Distribution(stats: stats),
                      const SizedBox(height: 18),
                      _Latest(stats: stats),
                    ],
                    const SizedBox(height: 18),
                    _TruthBoundary(count: stats.logs.length),
                  ],
                ],
              ),
            ),
          ),
        );
      },
    );
  }
}

class _Header extends StatelessWidget {
  final int days;
  final ValueChanged<int> onDaysChanged;

  const _Header({required this.days, required this.onDaysChanged});

  @override
  Widget build(BuildContext context) {
    return _Surface(
      child: LayoutBuilder(
        builder: (context, constraints) {
          final compact = constraints.maxWidth < 720;
          final copy = Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                _t(
                  context,
                  'Rapport de vos mesures',
                  'Measurement report',
                  'تقرير قياساتك',
                ),
                style: TextStyle(
                  fontFamily: 'Georgia',
                  fontSize: compact ? 27 : 32,
                  height: 1.05,
                  fontWeight: FontWeight.w700,
                  letterSpacing: -.6,
                  color: AminaVisualLanguage.primaryText(context),
                ),
              ),
              const SizedBox(height: 7),
              Text(
                _t(
                  context,
                  'Résumé de vos mesures enregistrées.',
                  'Summary of your recorded measurements.',
                  'ملخص لقياساتك المسجلة.',
                ),
                style: TextStyle(
                  fontSize: 13,
                  height: 1.45,
                  color: AminaVisualLanguage.secondary(context),
                ),
              ),
            ],
          );

          final selector = _PeriodSelector(
            days: days,
            onChanged: onDaysChanged,
          );

          if (compact) {
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [copy, const SizedBox(height: 18), selector],
            );
          }

          return Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Expanded(child: copy),
              const SizedBox(width: 24),
              selector,
            ],
          );
        },
      ),
    );
  }
}

class _PeriodSelector extends StatelessWidget {
  final int days;
  final ValueChanged<int> onChanged;

  const _PeriodSelector({required this.days, required this.onChanged});

  @override
  Widget build(BuildContext context) {
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [7, 21, 90].map((value) {
        final active = value == days;
        return InkWell(
          onTap: () => onChanged(value),
          borderRadius: BorderRadius.circular(999),
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 160),
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 9),
            decoration: BoxDecoration(
              color: active
                  ? AminaVisualLanguage.forestDeep
                  : AminaVisualLanguage.controlSurface(context),
              borderRadius: BorderRadius.circular(999),
              border: Border.all(
                color: active
                    ? AminaVisualLanguage.forestDeep
                    : AminaVisualLanguage.controlBorder(context),
              ),
            ),
            child: Text(
              '$value j',
              style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w800,
                color: active
                    ? Colors.white
                    : AminaVisualLanguage.secondary(context),
              ),
            ),
          ),
        );
      }).toList(growable: false),
    );
  }
}

class _Metrics extends StatelessWidget {
  final _Stats stats;

  const _Metrics({required this.stats});

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        // Two compact columns on a standard phone, but preserve one
        // readable column at narrow widths or enlarged text settings.
        final useCompactPhone = constraints.maxWidth >= 330 &&
            constraints.maxWidth < 560 &&
            MediaQuery.textScalerOf(context).scale(12) <= 15.5;
        final columns = constraints.maxWidth >= 980
            ? 4
            : constraints.maxWidth >= 560 || useCompactPhone
                ? 2
                : 1;
        const gap = 12.0;
        final itemWidth =
            (constraints.maxWidth - gap * (columns - 1)) / columns;

        final items = <Widget>[
          _Metric(
            compact: useCompactPhone,
            icon: Icons.fact_check_outlined,
            value: '${stats.logs.length}',
            label: _t(
              context,
              'Mesures enregistrées',
              'Recorded measurements',
              'القياسات المسجلة',
            ),
          ),
          _Metric(
            compact: useCompactPhone,
            icon: Icons.analytics_outlined,
            value: '${stats.averageText} ${stats.unit}',
            label: _t(
              context,
              'Moyenne enregistrée',
              'Recorded average',
              'المتوسط المسجل',
            ),
          ),
          _Metric(
            compact: useCompactPhone,
            icon: Icons.calendar_month_outlined,
            value: '${stats.daysCovered}',
            label: _t(
              context,
              'Jours renseignés',
              'Days with data',
              'أيام بها بيانات',
            ),
          ),
          _Metric(
            compact: useCompactPhone,
            icon: Icons.adjust_rounded,
            value: stats.hasTarget
                ? '${stats.inside}/${stats.logs.length}'
                : '—',
            label: stats.hasTarget
                ? _t(
                    context,
                    'Mesures dans la cible',
                    'Measurements in range',
                    'قياسات ضمن النطاق',
                  )
                : _t(
                    context,
                    'Objectifs non vérifiés',
                    'Targets unverified',
                    'الأهداف غير مؤكدة',
                  ),
          ),
        ];

        return Wrap(
          spacing: gap,
          runSpacing: gap,
          children: items
              .map((item) => SizedBox(width: itemWidth, child: item))
              .toList(growable: false),
        );
      },
    );
  }
}

class _Metric extends StatelessWidget {
  final IconData icon;
  final String value;
  final String label;
  final bool compact;

  const _Metric({
    required this.icon,
    required this.value,
    required this.label,
    this.compact = false,
  });

  @override
  Widget build(BuildContext context) {
    return _Surface(
      padding: compact ? 12 : 18,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(
            icon,
            size: compact ? 18 : 20,
            color: AminaVisualLanguage.actionGreen,
          ),
          SizedBox(height: compact ? 7 : 10),
          Text(
            value,
            // Allow the recorded unit and numbers to wrap instead of
            // silently truncating medical measurement information.
            softWrap: true,
            style: TextStyle(
              fontFamily: 'Georgia',
              fontSize: compact ? 21 : 25,
              height: 1.1,
              fontWeight: FontWeight.w700,
              color: AminaVisualLanguage.primaryText(context),
            ),
          ),
          SizedBox(height: compact ? 4 : 6),
          Text(
            label,
            softWrap: true,
            style: TextStyle(
              fontSize: 11.5,
              height: 1.3,
              fontWeight: FontWeight.w600,
              color: AminaVisualLanguage.secondary(context),
            ),
          ),
        ],
      ),
    );
  }
}

class _Distribution extends StatelessWidget {
  final _Stats stats;

  const _Distribution({required this.stats});

  @override
  Widget build(BuildContext context) {
    final ratio = stats.hasTarget && stats.logs.isNotEmpty
        ? stats.inside / stats.logs.length
        : 0.0;

    return _Surface(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _SectionTitle(
            text: _t(
              context,
              'Répartition des mesures',
              'Measurement distribution',
              'توزيع القياسات',
            ),
          ),
          const SizedBox(height: 7),
          Text(
            stats.hasTarget
                ? _t(
                    context,
                    'Lecture descriptive par rapport à votre cible configurée.',
                    'Descriptive view against your configured target range.',
                    'عرض وصفي مقارنة بالنطاق المحدد لديك.',
                  )
                : _t(
                    context,
                    'Objectifs non vérifiés : répartition indisponible.',
                    'Targets unverified: distribution unavailable.',
                    'الأهداف غير مؤكدة: لا يمكن عرض التوزيع.',
                  ),
            style: TextStyle(
              fontSize: 12.5,
              height: 1.4,
              color: AminaVisualLanguage.secondary(context),
            ),
          ),
          const SizedBox(height: 20),
          if (stats.hasTarget) ...[
            Wrap(
              crossAxisAlignment: WrapCrossAlignment.end,
              spacing: 9,
              runSpacing: 5,
              children: [
                Text(
                  '${(ratio * 100).round()}%',
                  style: TextStyle(
                    fontFamily: 'Georgia',
                    fontSize: 40,
                    height: .95,
                    fontWeight: FontWeight.w700,
                    color: AminaVisualLanguage.primaryText(context),
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: Text(
                    _t(context, 'dans la cible', 'in range', 'ضمن النطاق'),
                    style: TextStyle(
                      fontSize: 12.5,
                      fontWeight: FontWeight.w700,
                      color: AminaVisualLanguage.secondary(context),
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 14),
            ClipRRect(
              borderRadius: BorderRadius.circular(999),
              child: LinearProgressIndicator(
                value: ratio.clamp(0.0, 1.0).toDouble(),
                minHeight: 11,
                backgroundColor: AminaVisualLanguage.controlSurface(context),
                valueColor: const AlwaysStoppedAnimation<Color>(
                  AminaVisualLanguage.actionGreen,
                ),
              ),
            ),
            const SizedBox(height: 18),
            Row(
              children: [
                Expanded(
                  child: _SmallStat(
                    label: _t(context, 'Sous', 'Below', 'أدنى'),
                    value: stats.below,
                  ),
                ),
                Expanded(
                  child: _SmallStat(
                    label: _t(context, 'Dans cible', 'In range', 'ضمن النطاق'),
                    value: stats.inside,
                  ),
                ),
                Expanded(
                  child: _SmallStat(
                    label: _t(context, 'Au-dessus', 'Above', 'أعلى'),
                    value: stats.above,
                  ),
                ),
              ],
            ),
          ] else
            Text(
              _t(
                context,
                'Aucune classification n’est inventée tant que votre cible personnelle n’est pas configurée.',
                'No classification is invented until your personal target range is configured.',
                'لا يتم اختراع أي تصنيف قبل ضبط نطاقك الشخصي.',
              ),
              style: TextStyle(
                fontSize: 12.5,
                height: 1.4,
                color: AminaVisualLanguage.secondary(context),
              ),
            ),
        ],
      ),
    );
  }
}

class _Latest extends StatelessWidget {
  final _Stats stats;

  const _Latest({required this.stats});

  @override
  Widget build(BuildContext context) {
    final latest = stats.logs.last;
    final at = latest.loggedAt ?? latest.createdAt;

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(22),
      decoration: BoxDecoration(
        gradient: AminaVisualLanguage.primaryGradient,
        borderRadius: BorderRadius.circular(24),
        border: Border.all(color: Colors.white.withValues(alpha: .16)),
        boxShadow: AminaVisualLanguage.cardShadow(context),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            _t(
              context,
              'Dernière mesure enregistrée',
              'Latest recorded measurement',
              'آخر قياس مسجل',
            ),
            style: TextStyle(
              fontSize: 12.5,
              fontWeight: FontWeight.w700,
              color: Colors.white.withValues(alpha: .78),
            ),
          ),
          const SizedBox(height: 18),
          Wrap(
            crossAxisAlignment: WrapCrossAlignment.end,
            spacing: 7,
            runSpacing: 5,
            children: [
              Text(
                stats.readingText(latest),
                style: const TextStyle(
                  fontFamily: 'Georgia',
                  fontSize: 46,
                  height: .9,
                  fontWeight: FontWeight.w700,
                  color: Colors.white,
                ),
              ),
              Padding(
                padding: const EdgeInsets.only(bottom: 3),
                child: Text(
                  stats.unit,
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: Colors.white.withValues(alpha: .75),
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Text(
            DateFormat('d MMM · HH:mm').format(at),
            style: TextStyle(
              fontSize: 12.5,
              color: Colors.white.withValues(alpha: .78),
            ),
          ),
        ],
      ),
    );
  }
}

class _TruthBoundary extends StatelessWidget {
  final int count;

  const _TruthBoundary({required this.count});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        color: AminaVisualLanguage.mintSurface,
        borderRadius: BorderRadius.circular(22),
        border: Border.all(color: AminaVisualLanguage.mintBorder),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(
            Icons.verified_user_outlined,
            size: 22,
            color: AminaVisualLanguage.actionGreen,
          ),
          const SizedBox(width: 13),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  _t(
                    context,
                    'Ce rapport reste descriptif',
                    'This report stays descriptive',
                    'هذا التقرير وصفي فقط',
                  ),
                  style: const TextStyle(
                    color: AminaVisualLanguage.forestDeep,
                    fontSize: 14,
                    fontWeight: FontWeight.w800,
                  ),
                ),
                const SizedBox(height: 5),
                Text(
                  _t(
                    context,
                    '$count mesures utilisées. Statistiques descriptives uniquement : aucun diagnostic ni conseil de traitement.',
                    '$count measurements used. Descriptive statistics only: no diagnosis or treatment advice.',
                    'تم استخدام $count قياساً. إحصاءات وصفية فقط: لا تشخيص ولا نصيحة علاجية.',
                  ),
                  style: const TextStyle(
                    color: AminaVisualLanguage.forestDeep,
                    fontSize: 12.5,
                    height: 1.45,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _EmptyReport extends StatelessWidget {
  final int days;

  const _EmptyReport({required this.days});

  @override
  Widget build(BuildContext context) {
    return _Surface(
      padding: 36,
      child: Column(
        children: [
          const Icon(
            Icons.analytics_outlined,
            size: 38,
            color: AminaVisualLanguage.actionGreen,
          ),
          const SizedBox(height: 14),
          Text(
            _t(
              context,
              'Aucune mesure sur $days jours',
              'No measurements in the last $days days',
              'لا توجد قياسات خلال آخر $days يوماً',
            ),
            textAlign: TextAlign.center,
            style: TextStyle(
              fontFamily: 'Georgia',
              fontSize: 22,
              fontWeight: FontWeight.w700,
              color: AminaVisualLanguage.primaryText(context),
            ),
          ),
        ],
      ),
    );
  }
}

class _StatePanel extends StatelessWidget {
  final IconData? icon;
  final bool loading;
  final String title;
  final String body;

  const _StatePanel({
    this.icon,
    this.loading = false,
    required this.title,
    required this.body,
  });

  @override
  Widget build(BuildContext context) {
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 520),
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (loading)
                const CircularProgressIndicator()
              else
                Icon(
                  icon ?? Icons.info_outline,
                  size: 40,
                  color: AminaVisualLanguage.actionGreen,
                ),
              const SizedBox(height: 16),
              Text(
                title,
                textAlign: TextAlign.center,
                style: TextStyle(
                  fontFamily: 'Georgia',
                  fontSize: 22,
                  fontWeight: FontWeight.w700,
                  color: AminaVisualLanguage.primaryText(context),
                ),
              ),
              const SizedBox(height: 7),
              Text(
                body,
                textAlign: TextAlign.center,
                style: TextStyle(
                  fontSize: 12.5,
                  height: 1.4,
                  color: AminaVisualLanguage.secondary(context),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _Surface extends StatelessWidget {
  final Widget child;
  final double padding;

  const _Surface({required this.child, this.padding = 22});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: EdgeInsets.all(padding),
      decoration: AminaVisualLanguage.cardDecoration(context, radius: 24),
      child: child,
    );
  }
}

class _SectionTitle extends StatelessWidget {
  final String text;

  const _SectionTitle({required this.text});

  @override
  Widget build(BuildContext context) {
    return Text(
      text,
      style: TextStyle(
        fontFamily: 'Georgia',
        fontSize: 21,
        fontWeight: FontWeight.w700,
        color: AminaVisualLanguage.primaryText(context),
      ),
    );
  }
}

class _SmallStat extends StatelessWidget {
  final String label;
  final int value;

  const _SmallStat({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '$value',
          style: TextStyle(
            fontSize: 20,
            fontWeight: FontWeight.w800,
            color: AminaVisualLanguage.primaryText(context),
          ),
        ),
        const SizedBox(height: 3),
        Text(
          label,
          style: TextStyle(
            fontSize: 11.5,
            color: AminaVisualLanguage.secondary(context),
          ),
        ),
      ],
    );
  }
}

class _Stats {
  final List<LogEntryData> logs;
  final String unit;
  final double average;
  final D5ReadingSet? readings;
  final int daysCovered;
  final double? low;
  final double? high;
  final int below;
  final int inside;
  final int above;

  const _Stats({
    required this.logs,
    required this.unit,
    required this.average,
    required this.readings,
    required this.daysCovered,
    required this.low,
    required this.high,
    required this.below,
    required this.inside,
    required this.above,
  });

  bool get hasTarget => low != null && high != null && low! < high!;

  String display(double mgDl) => unit == 'mmol/L'
      ? (mgDl / 18.0).toStringAsFixed(1)
      : mgDl.toStringAsFixed(0);

  String get averageText => readings?.hasVersioned == true ? readings!.averageDisplay(unit) : display(average);
  String readingText(LogEntryData row) => readings?.display(row,unit) ?? display(row.bloodSugar);

  factory _Stats.from(
    List<LogEntryData> logs,
    PatientProfileData? profile,
    D5ReadingSet? readings,
  ) {
    final unit = profile?.unitPreference ?? 'mg/dL';
    // Legacy goals lack documented owner, source unit and clinical
    // approval. Keep historical values stored; never classify them.
    const double? low = null;
    const double? high = null;
    final average = logs.isEmpty
        ? 0.0
        : logs.fold<double>(0.0, (sum, log) => sum + log.bloodSugar) /
            logs.length;
    final daysCovered = logs.map((log) {
      final at = log.loggedAt ?? log.createdAt;
      return '${at.year}-${at.month}-${at.day}';
    }).toSet().length;

    var below = 0;
    var inside = 0;
    var above = 0;

    if (low != null && high != null && low < high) {
      for (final log in logs) {
        if (log.bloodSugar < low) {
          below++;
        } else if (log.bloodSugar > high) {
          above++;
        } else {
          inside++;
        }
      }
    }

    return _Stats(
      logs: logs,
      unit: unit,
      average: average,
      readings: readings,
      daysCovered: daysCovered,
      low: low,
      high: high,
      below: below,
      inside: inside,
      above: above,
    );
  }
}

