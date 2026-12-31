import 'dart:async';

import 'package:flutter/material.dart';

import '../../services/d1_first_onboarding_profile_contract.dart';
import '../../services/d1_first_use_routing_observation.dart';
import '../dashboard/dashboard_premium_screen.dart';
import '../journal/d1_journal_measure_read_port.dart';
import 'onboarding_chat_screen.dart';

/// Presentation gate for one already-admitted local product session.
/// The real D1 host alone supplies the same session for both ports. This
/// widget never acquires authority, creates a vault or decides consent.
class D1ProductFirstUseGate extends StatefulWidget {
  const D1ProductFirstUseGate({
    super.key,
    required this.readPort,
    required this.writePort,
    required this.journalBuilder,
    required this.onLock,
    required this.onWriteDispatch,
    required this.onWriteConfirmed,
    required this.onFailure,
    this.measurePort,
    this.presentJournalBuilder,
    this.onDashboardFailure,
  }) : assert((measurePort == null && presentJournalBuilder == null &&
             onDashboardFailure == null) ||
         (measurePort != null && presentJournalBuilder != null &&
             onDashboardFailure != null));

  final D1FirstUseRoutingReadPort readPort;
  final D1FirstOnboardingWritePort writePort;
  final D1JournalMeasureReadPort? measurePort;
  final Widget Function(BuildContext, VoidCallback)? presentJournalBuilder;
  final Future<void> Function(Object)? onDashboardFailure;
  final WidgetBuilder journalBuilder;
  final Future<void> Function() onLock;
  // Presentation uncertainty marker only, never a permission or receipt.
  final ValueChanged<String> onWriteDispatch;
  final ValueChanged<String> onWriteConfirmed;
  final Future<void> Function(String? uncertainOperationId) onFailure;

  @override
  State<D1ProductFirstUseGate> createState() => _D1ProductFirstUseGateState();
}

class _D1ProductFirstUseGateState extends State<D1ProductFirstUseGate> {
  late final D1FirstUseRoutingReadPort _readPort;
  late final D1FirstOnboardingWritePort _writePort;
  late final D1JournalMeasureReadPort? _measurePort;
  bool _journalOpen = false;
  late final D1FirstOnboardingFormCallbacks _formCallbacks;
  D1FirstUseRoutingObservation? _observation;
  D1FirstUseRoutingObservation? _confirmedReadback;
  bool _retired = false;
  bool _failed = false;
  bool _writeStarted = false;
  bool _writeDispatched = false;
  String? _operationId;

  bool get _sameContext => mounted &&
      identical(widget.readPort, _readPort) &&
      identical(widget.writePort, _writePort) &&
      identical(widget.measurePort, _measurePort) &&
      identical(_readPort, _writePort);

  bool get _current => _sameContext && !_retired && !_failed &&
      _readPort.isActive && _writePort.isActive &&
      (_measurePort?.isActive ?? true);

  @override
  void initState() {
    super.initState();
    _readPort = widget.readPort;
    _writePort = widget.writePort;
    _measurePort = widget.measurePort;
    _formCallbacks = D1FirstOnboardingFormCallbacks(
      submit: _submit,
      onCommitted: _afterConfirmed,
      onUnconfirmed: _failedSubmission,
    );
    unawaited(_watchRetirement());
    unawaited(_load());
  }

  @override
  void didUpdateWidget(covariant D1ProductFirstUseGate oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!_sameContext) {
      // The real host keys the whole gate by session. Never reuse a profile
      // or form if a caller changes either port without remounting.
      _retired = true;
      _observation = null;
      _confirmedReadback = null;
    }
  }

  Future<void> _watchRetirement() async {
    try {
      await _readPort.locallyRetired;
    } catch (_) {
      _fail();
      return;
    }
    if (_sameContext && !_retired) {
      setState(() {
        _retired = true;
        _observation = null;
        _confirmedReadback = null;
      });
    }
  }

  Future<void> _load() async {
    try {
      if (!_current) throw StateError('Inactive profile presentation');
      final result = await _readPort.readFirstUseRoutingObservation();
      if (!_current) {
        _fail();
        return;
      }
      setState(() => _observation = result);
    } catch (_) {
      _fail();
    }
  }

  Future<void> _notifyFailure(String? operationId) async {
    try {
      await widget.onFailure(operationId);
    } catch (_) {
      // This presentation remains closed even if retirement is unconfirmed.
    }
  }

  void _fail() {
    if (!_sameContext || _retired || _failed) return;
    setState(() {
      _failed = true;
      _observation = null;
      _confirmedReadback = null;
    });
    unawaited(_notifyFailure(_writeDispatched ? _operationId : null));
  }

  Future<void> _submit(
    D1FirstOnboardingInput input, {
    required String operationId,
  }) async {
    if (!_current || _writeStarted ||
        _observation?.profile is! D1FirstUseRoutingAbsent) {
      throw StateError('First-use profile submission refused');
    }
    _writeStarted = true;
    _operationId = operationId;
    // Re-read the same current durable profile. Never infer absence from
    // the form or an earlier local presentation. The write port repeats
    // its guard and absence checks in the actual private transaction.
    final prior = await _readPort.readFirstUseRoutingObservation();
    if (!_current || prior.profile is! D1FirstUseRoutingAbsent) {
      throw StateError('First-use profile absence unconfirmed');
    }
    widget.onWriteDispatch(operationId);
    _writeDispatched = true;
    await _writePort.createProfileFromOnboarding(
      input, operationId: operationId,
    );
    if (!_current) throw StateError('First-use session retired');
    final result = await _readPort.readFirstUseRoutingObservation();
    final p = result.profile;
    if (!_current || p is! D1FirstUseRoutingPresent ||
        p.preferredLanguage != input.language ||
        p.countryCode != input.countryCode ||
        p.displayUnit != input.displayUnit) {
      throw StateError('First-use profile readback unconfirmed');
    }
    _confirmedReadback = result;
  }

  void _afterConfirmed() {
    final result = _confirmedReadback;
    if (!_current || !_writeDispatched || result == null) {
      _fail();
      return;
    }
    try {
      widget.onWriteConfirmed(_operationId!);
    } catch (_) {
      _fail();
      return;
    }
    setState(() {
      _observation = result;
      _confirmedReadback = null;
    });
  }

  void _failedSubmission() => _fail();

  String _t(BuildContext context, String fr, String ar, String en) =>
      switch (Localizations.localeOf(context).languageCode) {
        'ar' => ar,
        'en' => en,
        _ => fr,
      };

  Widget _lockButton(BuildContext context) => TextButton(
    onPressed: () {
      if (_current) unawaited(widget.onLock());
    },
    child: Text(_t(context, 'Verrouiller', 'قفل الخزنة', 'Lock')),
  );

  Widget _closed(BuildContext context) => Scaffold(
    body: SafeArea(child: Center(child: Text(_t(context,
      'Accès au profil interrompu. Aucune donnée affichée.',
      'توقف الوصول إلى الملف. لا تُعرض أي بيانات.',
      'Profile access interrupted. No data displayed.',
    )))),
  );

  Widget _loading(BuildContext context) => Scaffold(
    body: SafeArea(child: Center(child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        const CircularProgressIndicator(),
        const SizedBox(height: 12),
        Text(_t(context, 'Vérification du profil local',
          'جارٍ التحقق من الملف المحلي', 'Checking local profile')),
        _lockButton(context),
      ],
    ))),
  );

  Widget _localBanner(BuildContext context, {required bool unavailable}) =>
      Material(
        color: Theme.of(context).colorScheme.surfaceContainer,
        child: SafeArea(
          bottom: false,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (unavailable)
                  Text(_t(context,
                    'Profil local indisponible. Aucune création automatique.',
                    'الملف المحلي غير متاح. لا إنشاء تلقائي.',
                    'Local profile unavailable. No automatic creation.',
                  )),
                Text(_t(context,
                  'IA indisponible dans cette version locale.',
                  'الذكاء الاصطناعي غير متاح في هذه النسخة المحلية.',
                  'AI unavailable in this local version.',
                )),
              ],
            ),
          ),
        ),
      );

  void _openJournal() {
    if (!_current || _journalOpen ||
        _observation?.profile is! D1FirstUseRoutingPresent) {
      return;
    }
    setState(() => _journalOpen = true);
  }

  void _returnDashboard() {
    if (!_current || !_journalOpen ||
        _observation?.profile is! D1FirstUseRoutingPresent) {
      return;
    }
    // Remount the Dashboard; it reads a new same-session snapshot.
    setState(() => _journalOpen = false);
  }

  Future<void> _dashboardFailure(Object error) async {
    if (!_sameContext || _retired || _failed) return;
    setState(() {
      _failed = true;
      _observation = null;
      _confirmedReadback = null;
      _journalOpen = false;
    });
    try {
      await widget.onDashboardFailure?.call(error);
    } catch (_) {
      // Remain locally closed even if the real host cannot confirm retirement.
    }
  }

  Widget _dashboard(BuildContext context, D1FirstUseRoutingPresent profile) =>
      Localizations.override(
        context: context,
        locale: Locale(profile.preferredLanguage),
        child: DashboardPremiumScreen.d1(
          input: D1DashboardPremiumInput(
            readPort: _measurePort!,
            displayUnit: profile.displayUnit,
            onLock: widget.onLock,
            onFailure: _dashboardFailure,
            onAddReading: _openJournal,
          ),
        ),
      );

  Widget _journal(BuildContext context, D1FirstUseRoutingProfileState profile) {
    Widget body(BuildContext context) => Column(
      children: [
        _localBanner(context, unavailable: profile is D1FirstUseRoutingUnavailable),
        Expanded(child: profile is D1FirstUseRoutingPresent && _journalOpen &&
            widget.presentJournalBuilder != null
            ? widget.presentJournalBuilder!(context, _returnDashboard)
            : widget.journalBuilder(context)),
      ],
    );
    if (profile is D1FirstUseRoutingPresent) {
      return Localizations.override(
        context: context,
        locale: Locale(profile.preferredLanguage),
        child: Builder(builder: body),
      );
    }
    return body(context);
  }

  @override
  Widget build(BuildContext context) {
    if (!_current) return _closed(context);
    final observation = _observation;
    if (observation == null) return _loading(context);
    if (observation.profile is D1FirstUseRoutingAbsent) {
      return Column(
        children: [
          _localBanner(context, unavailable: false),
          _lockButton(context),
          Expanded(child: OnboardingChatScreen.d1FirstUse(
            callbacks: _formCallbacks,
          )),
        ],
      );
    }
    final profile = observation.profile;
    if (profile is D1FirstUseRoutingPresent && _measurePort != null &&
        widget.presentJournalBuilder != null && widget.onDashboardFailure != null &&
        !_journalOpen) {
      return _dashboard(context, profile);
    }
    // A valid old vault may still use its existing authorized journal, but
    // unavailable is never relabeled as completed onboarding or absent.
    return _journal(context, observation.profile);
  }

  @override
  void dispose() {
    _retired = true;
    _observation = null;
    _confirmedReadback = null;
    super.dispose();
  }
}
