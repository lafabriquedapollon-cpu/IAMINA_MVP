import 'dart:async';

import 'package:amina/l10n/app_localizations.dart';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import 'package:provider/provider.dart';

import '../../core/domain/glucose_quantity_evidence.dart';
import '../../core/localization/dashboard_localized_copy.dart';
import '../../core/theme/amina_visual_language.dart';
import '../../core/theme/app_theme.dart';
import '../../data/drift/database.dart';
import '../../data/drift/d5_reading_set.dart';
import '../../services/companion_service.dart';
import '../../services/d1_journal_runtime_contract.dart';
import '../journal/d1_journal_measure_read_port.dart';
import 'd1_dashboard_measure_snapshot_v1.dart';
import 'd1_dashboard_trend_view.dart';
import 'widgets/dashboard_my_reminders_card.dart';
import 'widgets/dashboard_responsive_sections.dart';
import 'widgets/dashboard_today_section.dart';

String _t(BuildContext context, String fr, String en, String ar) {
  final code = Localizations.localeOf(context).languageCode;
  if (code == 'ar') return ar;
  if (code == 'en') return en;
  return fr;
}

String _dashboardDateLocale(BuildContext context) {
  final locale = Localizations.localeOf(context);
  return switch (locale.languageCode) {
    'fr' => 'fr-FR',
    'ar' => 'ar-MA',
    'en' => 'en-US',
    _ => locale.toLanguageTag(),
  };
}

const _futureTimestampTolerance = Duration(minutes: 5);

bool _readingTimestampNeedsReview(DateTime latestAt) =>
    latestAt.isAfter(DateTime.now().add(_futureTimestampTolerance));

Duration _safeReadingAge(DateTime latestAt) {
  final age = DateTime.now().difference(latestAt);
  return age.isNegative ? Duration.zero : age;
}

String _latestReadingFreshnessLabel(BuildContext context, DateTime latestAt) {
  final l10n = AppLocalizations.of(context)!;
  if (_readingTimestampNeedsReview(latestAt)) {
    return l10n.dashboardTimestampNeedsReview;
  }
  final age = _safeReadingAge(latestAt);
  if (age.inMinutes < 1) return l10n.dashboardFreshNow;
  if (age.inMinutes < 60) return l10n.dashboardFreshMinutes(age.inMinutes);
  if (age.inHours < 24) return l10n.dashboardFreshHours(age.inHours);
  return l10n.dashboardFreshDays(age.inDays);
}

bool _sameCalendarDay(DateTime a, DateTime b) =>
    a.year == b.year && a.month == b.month && a.day == b.day;

String _latestReadingTimestampLabel(
  BuildContext context,
  DateTime latestAt,
  String locale,
) {
  final now = DateTime.now();
  final time = DateFormat('HH:mm', locale).format(latestAt);
  final l10n = AppLocalizations.of(context)!;
  if (_sameCalendarDay(now, latestAt)) return l10n.dashboardTodayAt(time);
  final yesterday = now.subtract(const Duration(days: 1));
  if (_sameCalendarDay(yesterday, latestAt)) {
    return l10n.dashboardYesterdayAt(time);
  }
  return DateFormat('d MMM · HH:mm', locale).format(latestAt);
}

/// Presentation only, supplied by the existing admitted owner session.
final class D1DashboardPremiumInput {
  const D1DashboardPremiumInput({
    required this.readPort,
    required this.displayUnit,
    required this.onLock,
    required this.onFailure,
    this.onAddReading,
  });

  final D1JournalMeasureReadPort readPort;
  final GlucoseSourceUnit? displayUnit;
  final Future<void> Function() onLock;
  final Future<void> Function(Object error) onFailure;
  final VoidCallback? onAddReading;
}

class DashboardPremiumScreen extends StatelessWidget {
  final CompanionService? companionService;
  final ScrollController? scrollController;
  final D1DashboardPremiumInput? _d1Input;

  const DashboardPremiumScreen({
    super.key,
    this.companionService,
    this.scrollController,
  }) : _d1Input = null;

  const DashboardPremiumScreen.d1({
    super.key,
    required D1DashboardPremiumInput input,
    this.scrollController,
  }) : _d1Input = input,
       companionService = null;

  @override
  Widget build(BuildContext context) {
    final d1 = _d1Input;
    if (d1 != null) {
      return _D1DashboardBody(input: d1, scrollController: scrollController);
    }
    final db = context.read<AppDatabase>();

    return StreamBuilder<PatientProfileData?>(
      stream: db.watchProfile(),
      builder: (context, profileSnap) {
        final profile = profileSnap.data;
        final unit = profile?.unitPreference ?? 'mg/dL';
        // v12 numeric bounds do not establish patient target authority.
        const double? low = null;
        const double? high = null;

        return StreamBuilder<D5ReadingSet>(
          stream: db.watchRecentLogs(limit: 1).asyncMap((rows) => D5ReadingSet.load(db,rows)),
          builder: (context, logsSnap) {
            if (profileSnap.hasError || logsSnap.hasError) {
              return _PremiumState(
                icon: Icons.cloud_off_rounded,
                title: _t(
                  context,
                  'Données indisponibles',
                  'Data unavailable',
                  'البيانات غير متاحة',
                ),
                body: _t(
                  context,
                  'IAmina ne peut pas lire vos données locales pour le moment.',
                  'IAmina cannot read your local data right now.',
                  'يتعذر على IAmina قراءة بياناتك المحلية حالياً.',
                ),
              );
            }

            if (profileSnap.connectionState == ConnectionState.waiting ||
                logsSnap.connectionState == ConnectionState.waiting) {
              return _PremiumState(
                loading: true,
                title: _t(context, 'Préparation', 'Preparing', 'جارٍ التحضير'),
                body: _t(
                  context,
                  'IAmina prépare votre espace santé.',
                  'IAmina is preparing your health space.',
                  'تقوم IAmina بإعداد مساحتك الصحية.',
                ),
              );
            }

            final logs = [...?logsSnap.data?.logs]
              ..sort(
                (a, b) => (b.loggedAt ?? b.createdAt).compareTo(
                  a.loggedAt ?? a.createdAt,
                ),
              );

            return _DashboardBody(
              logs: logs,
              readings: logsSnap.data,
              unit: unit,
              low: low,
              high: high,
              companionService: companionService,
              scrollController: scrollController,
            );
          },
        );
      },
    );
  }
}

/// The D1 view holds only one ephemeral projection. A new admission or
/// changed unit must remount a new view; never retain a previous result.
class _D1DashboardBody extends StatefulWidget {
  const _D1DashboardBody({required this.input, this.scrollController});

  final D1DashboardPremiumInput input;
  final ScrollController? scrollController;

  @override
  State<_D1DashboardBody> createState() => _D1DashboardBodyState();
}

class _D1DashboardBodyState extends State<_D1DashboardBody> {
  late final D1DashboardPremiumInput _input;
  D1DashboardMeasureSnapshotV1? _snapshot;
  bool _retired = false;
  bool _failed = false;

  bool get _sameContext => mounted &&
      identical(widget.input.readPort, _input.readPort) &&
      widget.input.displayUnit == _input.displayUnit;
  bool get _current =>
      _sameContext && !_retired && !_failed && _input.readPort.isActive;

  @override
  void initState() {
    super.initState();
    _input = widget.input;
    unawaited(_watchRetirement());
    unawaited(_load());
  }

  @override
  void didUpdateWidget(covariant _D1DashboardBody oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!_sameContext) {
      _retired = true;
      _snapshot = null;
    }
  }

  Future<void> _watchRetirement() async {
    try {
      await _input.readPort.locallyRetired;
    } catch (error) {
      _fail(error);
      return;
    }
    if (_sameContext && !_retired) {
      setState(() {
        _retired = true;
        _snapshot = null;
      });
    }
  }

  Future<void> _load() async {
    try {
      if (!_current) throw StateError('Dashboard unavailable');
      final snapshot = await D1DashboardMeasureSnapshotV1.read(
        _input.readPort,
        now: DateTime.now(),
        displayUnit: _input.displayUnit,
      );
      if (!_current) return;
      setState(() => _snapshot = snapshot);
    } catch (error) {
      _fail(error);
    }
  }

  Future<void> _notifyFailure(Object error) async {
    try {
      await _input.onFailure(error);
    } catch (_) {
      // The local presentation stays closed; do not claim durable lock.
    }
  }

  void _fail(Object error) {
    if (!_sameContext || _retired || _failed) return;
    setState(() {
      _failed = true;
      _snapshot = null;
    });
    unawaited(_notifyFailure(error));
  }

  Future<void> _lock() async {
    if (!_current) return;
    // Close the local view immediately; the real host owns durable retirement.
    setState(() {
      _retired = true;
      _snapshot = null;
    });
    try {
      await _input.onLock();
    } catch (error) {
      if (_sameContext) await _notifyFailure(error);
    }
  }

  void _addReading() {
    if (!_current) return;
    try {
      _input.onAddReading?.call();
    } catch (error) {
      _fail(error);
    }
  }

  Widget _closed(BuildContext context) => _PremiumState(
    notificationsAvailable: false,
    icon: Icons.cloud_off_rounded,
    title: _t(context, 'Données indisponibles', 'Data unavailable',
      'البيانات غير متاحة'),
    body: _t(context, 'Accès interrompu. Aucune donnée affichée.',
      'Access interrupted. No data displayed.',
      'توقف الوصول. لا تُعرض أي بيانات.'),
  );

  Widget _lockAction(BuildContext context) => TextButton.icon(
    key: const ValueKey('d1-dashboard-lock'),
    onPressed: () => unawaited(_lock()),
    icon: const Icon(Icons.lock_outline),
    label: Text(_t(context, 'Verrouiller', 'Lock', 'قفل')),
  );

  @override
  Widget build(BuildContext context) {
    if (!_current) return _closed(context);
    final data = _snapshot;
    if (data == null) {
      return _PremiumState(
        notificationsAvailable: false,
        loading: true,
        title: _t(context, 'Préparation', 'Preparing', 'جارٍ التحضير'),
        body: _t(context, 'Lecture de vos mesures locales.',
          'Reading your local measurements.', 'جارٍ قراءة قياساتك المحلية.'),
        action: _lockAction(context),
      );
    }

    final latest = data.latest;
    final add = _input.onAddReading == null ? null : _addReading;
    if (latest == null && data.futureCount == 0) {
      return _EmptyPremiumDashboard(
        scrollController: widget.scrollController,
        d1: true,
        onD1AddReading: add,
        d1Action: _lockAction(context),
      );
    }

    final locale = _dashboardDateLocale(context);
    return Scaffold(
      backgroundColor: AminaTheme.isDark(context)
          ? AminaTheme.bg(context)
          : const Color(0xFFF4FBF9),
      body: Stack(
        children: [
          const Positioned.fill(child: _AmbientBackground()),
          SafeArea(
            bottom: false,
            child: LayoutBuilder(
              builder: (context, constraints) {
                final width = constraints.maxWidth;
                final padding = width >= 1200
                    ? (width - 1120) / 2
                    : width >= 700 ? 32.0 : 20.0;
                return CustomScrollView(
                  controller: widget.scrollController,
                  physics: const BouncingScrollPhysics(),
                  slivers: [
                    SliverPadding(
                      padding: EdgeInsetsDirectional.fromSTEB(
                        padding, 16, padding, 128,
                      ),
                      sliver: SliverList(
                        delegate: SliverChildListDelegate([
                          const PremiumDashboardBrandHeader(
                            notificationsAvailable: false,
                          ),
                          _lockAction(context),
                          const SizedBox(height: 12),
                          Text(
                            _t(context, 'Bonjour', 'Welcome back', 'مرحباً'),
                            style: TextStyle(
                              fontFamily: 'Georgia',
                              fontSize: 31,
                              height: 1.02,
                              fontWeight: FontWeight.w700,
                              letterSpacing: -.8,
                              color: AminaVisualLanguage.primaryText(context),
                            ),
                          ),
                          const SizedBox(height: 18),
                          if (latest != null)
                            _LatestReadingCard(
                              hasReading: true,
                              latestAt: latest.row.effectiveAt.toLocal(),
                              display: latest.display?.numericText ?? '—',
                              unit: latest.display?.unit.ucumCode ?? '',
                              showUnit: latest.display != null,
                              status: AppLocalizations.of(context)!
                                  .dashboardTargetNotConfigured,
                              inRange: false,
                              targetConfigured: false,
                              locale: locale,
                              onAddReading: add,
                            )
                          else
                            Text(_t(context,
                              'Aucune mesure datée au plus tard à cet instant.',
                              'No measurement dated at or before this time.',
                              'لا يوجد قياس مؤرخ حتى هذه اللحظة.')),
                          if (latest?.row.format == D1JournalMeasureFormatV1.partialSource)
                            Text(_t(context, 'Mesure historique : contexte indisponible.',
                              'Historical measure: context unavailable.',
                              'قياس سابق: السياق غير متاح.')),
                          if (latest != null && latest.display == null)
                            Text(_t(context, 'Affichage de la mesure indisponible.',
                              'Measurement display unavailable.',
                              'عرض القياس غير متاح.')),
                          if (data.futureCount > 0)
                            Padding(
                              padding: const EdgeInsets.only(top: 10),
                              child: Text(_t(context,
                                'Dates futures à vérifier : ${data.futureCount}.',
                                'Future dates to review: ${data.futureCount}.',
                                'تواريخ مستقبلية للمراجعة: ${data.futureCount}.'),
                                key: const ValueKey('d1-dashboard-future-count')),
                            ),
                          const SizedBox(height: 18),
                          D1DashboardTrendView(snapshot: data),
                          const SizedBox(height: 18),
                          const _D1DashboardUnavailableNotice(),
                        ]),
                      ),
                    ),
                  ],
                );
              },
            ),
          ),
        ],
      ),
    );
  }

  @override
  void dispose() {
    _retired = true;
    _snapshot = null;
    super.dispose();
  }
}

class _D1DashboardUnavailableNotice extends StatelessWidget {
  const _D1DashboardUnavailableNotice();

  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    padding: const EdgeInsets.all(14),
    decoration: AminaVisualLanguage.cardDecoration(context, radius: 18),
    child: Text(_t(context,
      'Contexte, médicaments, rappels, notifications, IA, import et CGM : indisponibles dans cette vue locale.',
      'Context, medicines, reminders, notifications, AI, import and CGM: unavailable in this local view.',
      'السياق والأدوية والتذكيرات والإشعارات والذكاء الاصطناعي والاستيراد وأجهزة CGM غير متاحة في هذا العرض المحلي.',
    ), key: const ValueKey('d1-dashboard-unavailable-modules')),
  );
}

class _DashboardBody extends StatelessWidget {
  final List<LogEntryData> logs;
  final D5ReadingSet? readings;
  final String unit;
  final double? low;
  final double? high;
  final CompanionService? companionService;
  final ScrollController? scrollController;

  const _DashboardBody({
    required this.logs,
    required this.readings,
    required this.unit,
    required this.low,
    required this.high,
    required this.companionService,
    required this.scrollController,
  });

  String _display(double mg) =>
      unit == 'mmol/L' ? (mg / 18.0).toStringAsFixed(1) : mg.toStringAsFixed(0);

  @override
  Widget build(BuildContext context) {
    final latest = logs.isEmpty ? null : logs.first;
    if (latest == null) {
      return _EmptyPremiumDashboard(scrollController: scrollController);
    }
    final latestAt = latest.loggedAt ?? latest.createdAt;
    final hasTarget = low != null && high != null && low! < high!;
    final inRange =
        hasTarget &&
        latest.bloodSugar >= low! &&
        latest.bloodSugar <= high!;
    final highValue = hasTarget && latest.bloodSugar > high!;
    final locale = _dashboardDateLocale(context);

    return Scaffold(
      backgroundColor: AminaTheme.isDark(context)
          ? AminaTheme.bg(context)
          : const Color(0xFFF4FBF9),
      body: Stack(
        children: [
          const Positioned.fill(child: _AmbientBackground()),
          SafeArea(
            bottom: false,
            child: LayoutBuilder(
              builder: (context, constraints) {
                final width = constraints.maxWidth;
                final horizontalPadding = width >= 1200
                    ? (width - 1120) / 2
                    : width >= 700
                    ? 32.0
                    : 20.0;
                return CustomScrollView(
                  controller: scrollController,
                  physics: const BouncingScrollPhysics(),
                  slivers: [
                    SliverPadding(
                      padding: EdgeInsetsDirectional.fromSTEB(
                        horizontalPadding,
                        16,
                        horizontalPadding,
                        128,
                      ),
                      sliver: SliverList(
                        delegate: SliverChildListDelegate([
                          const PremiumDashboardBrandHeader(),
                          const SizedBox(height: 22),
                          Text(
                            _t(context, 'Bonjour', 'Welcome back', 'مرحباً'),
                            style: TextStyle(
                              fontFamily: 'Georgia',
                              fontSize: 31,
                              height: 1.02,
                              fontWeight: FontWeight.w700,
                              letterSpacing: -.8,
                              color: AminaVisualLanguage.primaryText(context),
                            ),
                          ),
                          const SizedBox(height: 18),
                          _LatestReadingCard(
                            hasReading: true,
                            latestAt: latestAt,
                            onAddReading: () => context.go('/ajouter'),
                            display: readings?.display(latest,unit) ?? _display(latest.bloodSugar),
                            unit: unit,
                            status: !hasTarget
                                ? AppLocalizations.of(
                                    context,
                                  )!.dashboardTargetNotConfigured
                                : inRange
                                ? _t(
                                    context,
                                    'Dans votre cible',
                                    'In your range',
                                    'ضمن نطاقك',
                                  )
                                : highValue
                                ? _t(
                                    context,
                                    'Au-dessus de la cible',
                                    'Above range',
                                    'فوق النطاق',
                                  )
                                : _t(
                                    context,
                                    'Sous la cible',
                                    'Below range',
                                    'تحت النطاق',
                                  ),
                            inRange: inRange,
                            targetConfigured: hasTarget,
                            locale: locale,
                          ),
                          const SizedBox(height: 18),
                          DashboardTodaySection(
                            targetConfigured: hasTarget,
                            service: companionService,
                          ),
                          const SizedBox(height: 18),
                          DashboardResponsiveSections(
                            unit: unit,
                            low: low,
                            high: high,
                            companionService: companionService,
                          ),
                          const SizedBox(height: 22),
                          const _DataTools(),
                        ]),
                      ),
                    ),
                  ],
                );
              },
            ),
          ),
        ],
      ),
    );
  }
}

class _DataTools extends StatelessWidget {
  const _DataTools();

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: AminaVisualLanguage.cardDecoration(context, radius: 18),
      child: Wrap(
        spacing: 10,
        runSpacing: 10,
        children: [
          OutlinedButton.icon(
            key: const ValueKey('dashboard-data-import'),
            onPressed: () => context.go('/importer'),
            icon: const Icon(Icons.upload_file_outlined, size: 17),
            label: Text(
              _t(
                context,
                'Importer un document',
                'Import a document',
                'استيراد مستند',
              ),
            ),
          ),
          OutlinedButton.icon(
            key: const ValueKey('dashboard-data-cgm'),
            onPressed: () => context.go('/cgm'),
            icon: const Icon(Icons.sensors_outlined, size: 17),
            label: Text(
              _t(
                context,
                'Connecter un CGM',
                'Connect a CGM',
                'ربط جهاز CGM',
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// The real dashboard brand header and D2 bell; testable without patient data.
class PremiumDashboardBrandHeader extends StatelessWidget {
  const PremiumDashboardBrandHeader({super.key, this.notificationsAvailable = true});

  final bool notificationsAvailable;

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.center,
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Semantics(
                label: 'IAMINA',
                image: true,
                child: Image.asset(
                  'assets/images/iamina_logo_horizontal.png',
                  width: 198,
                  height: 52,
                  alignment: AlignmentDirectional.centerStart,
                  fit: BoxFit.contain,
                  filterQuality: FilterQuality.high,
                  color: AminaTheme.isDark(context) ? Colors.white : null,
                  colorBlendMode: BlendMode.srcIn,
                ),
              ),
              Padding(
                padding: const EdgeInsetsDirectional.only(start: 53),
                child: Text(
                  _t(
                    context,
                    'Votre compagnon du diabète',
                    'Your diabetes companion',
                    'رفيقك لمرض السكري',
                  ),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 12,
                    color: AminaVisualLanguage.secondary(context),
                  ),
                ),
              ),
            ],
          ),
        ),
        IconButton(
          key: const ValueKey('dashboard-notifications-action'),
          tooltip: _t(context, 'Notifications', 'Notifications', 'الإشعارات'),
          onPressed: notificationsAvailable ? () => context.go('/notifications') : null,
          icon: const Icon(Icons.notifications_none_rounded),
          style: IconButton.styleFrom(
            minimumSize: const Size(48, 48),
            backgroundColor: AminaVisualLanguage.controlSurface(context),
            foregroundColor: AminaVisualLanguage.forestDeep,
            side: BorderSide(color: AminaVisualLanguage.controlBorder(context)),
          ),
        ),
      ],
    );
  }
}

class _LatestReadingCard extends StatelessWidget {
  final bool hasReading;
  final DateTime? latestAt;
  final VoidCallback? onAddReading;
  final bool showUnit;
  final String display;
  final String unit;
  final String status;
  final bool inRange;
  final bool targetConfigured;
  final String locale;

  const _LatestReadingCard({
    required this.hasReading,
    required this.latestAt,
    required this.onAddReading,
    this.showUnit = true,
    required this.display,
    required this.unit,
    required this.status,
    required this.inRange,
    required this.targetConfigured,
    required this.locale,
  });

  @override
  Widget build(BuildContext context) {
    final hasData = hasReading && latestAt != null;
    final timestampNeedsReview =
        latestAt != null && _readingTimestampNeedsReview(latestAt!);
    final freshness = latestAt == null
        ? null
        : _latestReadingFreshnessLabel(context, latestAt!);
    final timestamp = latestAt == null
        ? null
        : _latestReadingTimestampLabel(context, latestAt!, locale);
    final foreground = hasData
        ? Colors.white
        : AminaVisualLanguage.primaryText(context);
    final secondary = hasData
        ? Colors.white.withValues(alpha: .78)
        : AminaVisualLanguage.secondary(context);
    final neutralStatus = hasData && !targetConfigured;
    final statusForeground = hasData && (inRange || neutralStatus)
        ? Colors.white
        : AminaVisualLanguage.primaryText(context);

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(20),
      decoration: hasData
          ? BoxDecoration(
              gradient: AminaVisualLanguage.primaryGradient,
              borderRadius: BorderRadius.circular(26),
              border: Border.all(color: Colors.white.withValues(alpha: .18)),
              boxShadow: AminaVisualLanguage.cardShadow(context),
            )
          : AminaVisualLanguage.cardDecoration(context, radius: 26),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                Icons.water_drop_outlined,
                color: hasData
                    ? Colors.white.withValues(alpha: .9)
                    : AminaVisualLanguage.actionGreen,
                size: 18,
              ),
              const SizedBox(width: 7),
              Expanded(
                child: Text(
                  AppLocalizations.of(context)!.dashboardLatestKnownReading,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 13.5,
                    fontWeight: FontWeight.w700,
                    color: secondary,
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Flexible(
                child: Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 10,
                  vertical: 6,
                ),
                decoration: BoxDecoration(
                  color: hasData
                      ? inRange || neutralStatus
                            ? Colors.white.withValues(alpha: .14)
                            : const Color(0xFFFFF1C7)
                      : const Color(0xFFF4F1E8),
                  borderRadius: BorderRadius.circular(999),
                  border: hasData && (inRange || neutralStatus)
                      ? Border.all(color: Colors.white.withValues(alpha: .16))
                      : null,
                ),
                child: Text(
                  status,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 11.5,
                    fontWeight: FontWeight.w800,
                    color: statusForeground,
                  ),
                ),
              ),
              ),
            ],
          ),
          const SizedBox(height: 17),
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Flexible(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  alignment: AlignmentDirectional.bottomStart,
                  child: Text(
                    display,
                    style: TextStyle(
                      fontFamily: 'Georgia',
                      fontSize: 56,
                      height: .9,
                      fontWeight: FontWeight.w700,
                      letterSpacing: -1.8,
                      color: foreground,
                    ),
                  ),
                ),
              ),
              if (hasReading && showUnit) ...[
                const SizedBox(width: 8),
                Padding(
                  padding: const EdgeInsets.only(bottom: 3),
                  child: Text(
                    unit,
                    style: TextStyle(
                      fontSize: 13,
                      fontWeight: FontWeight.w700,
                      color: secondary,
                    ),
                  ),
                ),
              ],
            ],
          ),
          if (timestamp != null && freshness != null) ...[
            const SizedBox(height: 13),
            Wrap(
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 6,
              runSpacing: 4,
              children: [
                Icon(
                  timestampNeedsReview
                      ? Icons.warning_amber_rounded
                      : Icons.schedule_rounded,
                  size: 14,
                  color: secondary,
                ),
                Text(
                  timestamp,
                  key: const ValueKey('dashboard-latest-reading-timestamp'),
                  style: TextStyle(
                    fontSize: 11.5,
                    fontWeight: FontWeight.w700,
                    color: secondary,
                  ),
                ),
                Text(
                  '·',
                  style: TextStyle(
                    fontSize: 11.5,
                    fontWeight: FontWeight.w800,
                    color: secondary,
                  ),
                ),
                Text(
                  freshness,
                  key: const ValueKey('dashboard-latest-reading-freshness'),
                  style: TextStyle(
                    fontSize: 11.5,
                    fontWeight: FontWeight.w700,
                    color: secondary,
                  ),
                ),
              ],
            ),
          ],
          const SizedBox(height: 18),
          SizedBox(
            width: double.infinity,
            height: 48,
            child: FilledButton.icon(
              onPressed: onAddReading,
              style: FilledButton.styleFrom(
                backgroundColor: hasData
                    ? Colors.white
                    : AminaVisualLanguage.forestDeep,
                foregroundColor: hasData
                    ? AminaVisualLanguage.forestDeep
                    : Colors.white,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(
                    AminaVisualLanguage.controlRadius,
                  ),
                ),
                elevation: 0,
              ),
              icon: const Icon(Icons.add_rounded, size: 20),
              label: Text(
                _t(
                  context,
                  'Ajouter une mesure',
                  'Add a reading',
                  'إضافة قياس',
                ),
                style: const TextStyle(fontWeight: FontWeight.w800),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _AmbientBackground extends StatelessWidget {
  const _AmbientBackground();

  @override
  Widget build(BuildContext context) {
    if (AminaTheme.isDark(context)) return const SizedBox.shrink();
    return IgnorePointer(
      child: Stack(
        children: [
          PositionedDirectional(
            top: -120,
            end: -90,
            child: Container(
              width: 280,
              height: 280,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: AminaVisualLanguage.mintWaveLight.withValues(alpha: .72),
              ),
            ),
          ),
          PositionedDirectional(
            bottom: -150,
            start: -80,
            child: Container(
              width: 330,
              height: 250,
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(180),
                color: AminaVisualLanguage.mintWaveStrong.withValues(
                  alpha: .45,
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _PremiumState extends StatelessWidget {
  final bool loading;
  final IconData? icon;
  final String title;
  final String body;
  final bool notificationsAvailable;
  final Widget? action;

  const _PremiumState({
    this.loading = false,
    this.icon,
    required this.title,
    required this.body,
    this.notificationsAvailable = true,
    this.action,
  });

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AminaTheme.isDark(context)
          ? AminaTheme.bg(context)
          : const Color(0xFFF4FBF9),
      body: Stack(
        children: [
          const Positioned.fill(child: _AmbientBackground()),
          SafeArea(
            child: Padding(
              padding: const EdgeInsets.all(22),
              child: Column(
                children: [
                  PremiumDashboardBrandHeader(
                    notificationsAvailable: notificationsAvailable,
                  ),
                  if (action != null) action!,
                  const Spacer(),
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(26),
                    decoration: AminaVisualLanguage.cardDecoration(context),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        if (loading)
                          const CircularProgressIndicator()
                        else
                          Container(
                            width: 52,
                            height: 52,
                            decoration: AminaVisualLanguage.mintIconDecoration(
                              context,
                            ),
                            child: Icon(
                              icon ?? Icons.info_outline_rounded,
                              color: AminaVisualLanguage.actionGreen,
                            ),
                          ),
                        const SizedBox(height: 18),
                        Text(
                          title,
                          style: TextStyle(
                            fontFamily: 'Georgia',
                            fontSize: 24,
                            fontWeight: FontWeight.w700,
                            color: AminaVisualLanguage.primaryText(context),
                          ),
                        ),
                        const SizedBox(height: 8),
                        Text(
                          body,
                          textAlign: TextAlign.center,
                          style: TextStyle(
                            height: 1.45,
                            color: AminaVisualLanguage.secondary(context),
                          ),
                        ),
                      ],
                    ),
                  ),
                  const Spacer(flex: 2),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}


class _EmptyPremiumDashboard extends StatelessWidget {
  final ScrollController? scrollController;
  final bool d1;
  final VoidCallback? onD1AddReading;
  final Widget? d1Action;

  const _EmptyPremiumDashboard({this.scrollController, this.d1 = false,
    this.onD1AddReading, this.d1Action});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AminaTheme.isDark(context)
          ? AminaTheme.bg(context)
          : const Color(0xFFF4FBF9),
      body: Stack(
        children: [
          const Positioned.fill(child: _AmbientBackground()),
          SafeArea(
            bottom: false,
            child: CustomScrollView(
              controller: scrollController,
              physics: const BouncingScrollPhysics(),
              slivers: [
                SliverPadding(
                  padding: const EdgeInsetsDirectional.fromSTEB(20, 16, 20, 128),
                  sliver: SliverList(
                    delegate: SliverChildListDelegate([
                      PremiumDashboardBrandHeader(notificationsAvailable: !d1),
                      if (d1Action != null) d1Action!,
                      const SizedBox(height: 28),
                      Text(
                        _t(
                          context,
                          'Commencez par une première mesure',
                          'Start with your first reading',
                          'ابدأ بأول قياس',
                        ),
                        style: TextStyle(
                          fontFamily: 'Georgia',
                          fontSize: 30,
                          height: 1.05,
                          fontWeight: FontWeight.w700,
                          letterSpacing: -.7,
                          color: AminaVisualLanguage.primaryText(context),
                        ),
                      ),
                      const SizedBox(height: 10),
                      Text(
                        _t(
                          context,
                          'Votre tableau de bord se construira uniquement à partir de vos données réelles.',
                          'Your dashboard will be built only from your real data.',
                          'سيتم إنشاء لوحة المتابعة فقط من بياناتك الحقيقية.',
                        ),
                        style: TextStyle(
                          fontSize: 14,
                          height: 1.5,
                          color: AminaVisualLanguage.secondary(context),
                        ),
                      ),
                      const SizedBox(height: 22),
                      Container(
                        width: double.infinity,
                        padding: const EdgeInsets.all(20),
                        decoration: AminaVisualLanguage.cardDecoration(
                          context,
                          radius: 24,
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Container(
                              width: 48,
                              height: 48,
                              decoration:
                                  AminaVisualLanguage.mintIconDecoration(context),
                              child: const Icon(
                                Icons.water_drop_outlined,
                                color: AminaVisualLanguage.actionGreen,
                              ),
                            ),
                            const SizedBox(height: 16),
                            Text(
                              _t(
                                context,
                                'Ajoutez une mesure maintenant',
                                'Add a reading now',
                                'أضف قياساً الآن',
                              ),
                              style: TextStyle(
                                fontSize: 18,
                                fontWeight: FontWeight.w800,
                                color:
                                    AminaVisualLanguage.primaryText(context),
                              ),
                            ),
                            const SizedBox(height: 7),
                            Text(
                              _t(
                                context,
                                'Il suffit d’entrer votre glycémie. Le contexte et le repas restent facultatifs.',
                                'Just enter your glucose reading. Context and meal details stay optional.',
                                'يكفي إدخال قراءة السكر. يبقى السياق وتفاصيل الوجبة اختيارية.',
                              ),
                              style: TextStyle(
                                fontSize: 12.5,
                                height: 1.45,
                                color: AminaVisualLanguage.secondary(context),
                              ),
                            ),
                            const SizedBox(height: 18),
                            SizedBox(
                              width: double.infinity,
                              height: 50,
                              child: FilledButton.icon(
                                key: const ValueKey(
                                  'dashboard-first-reading-primary',
                                ),
                                onPressed: d1 ? onD1AddReading : () => context.go('/ajouter'),
                                icon: const Icon(Icons.add_rounded, size: 20),
                                label: Text(
                                  _t(
                                    context,
                                    'Ajouter ma première mesure',
                                    'Add my first reading',
                                    'إضافة أول قياس لي',
                                  ),
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w800,
                                  ),
                                ),
                                style: FilledButton.styleFrom(
                                  backgroundColor:
                                      AminaVisualLanguage.forestDeep,
                                  foregroundColor: Colors.white,
                                  shape: RoundedRectangleBorder(
                                    borderRadius: BorderRadius.circular(
                                      AminaVisualLanguage.controlRadius,
                                    ),
                                  ),
                                  elevation: 0,
                                ),
                              ),
                            ),
                            const SizedBox(height: 10),
                            SizedBox(
                              width: double.infinity,
                              height: 46,
                              child: OutlinedButton.icon(
                                key: const ValueKey(
                                  'dashboard-first-import-secondary',
                                ),
                                onPressed: d1 ? null : () => context.go('/importer'),
                                icon: const Icon(
                                  Icons.upload_file_outlined,
                                  size: 18,
                                ),
                                label: Text(
                                  _t(
                                    context,
                                    'Ou importer un document',
                                    'Or import a document',
                                    'أو استيراد مستند',
                                  ),
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 14),
                      Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Icon(
                            Icons.verified_user_outlined,
                            size: 17,
                            color: AminaVisualLanguage.actionGreen,
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              _t(
                                context,
                                'Aucune tendance ni analyse n’est affichée avant d’avoir suffisamment de données.',
                                'No trend or analysis is shown before there is enough data.',
                                'لا يتم عرض أي اتجاه أو تحليل قبل توفر بيانات كافية.',
                              ),
                              style: TextStyle(
                                fontSize: 11.5,
                                height: 1.4,
                                color: AminaVisualLanguage.secondary(context),
                              ),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 20),
                      if (d1) const _D1DashboardUnavailableNotice()
                      else const DashboardMyRemindersCard(),
                    ]),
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
