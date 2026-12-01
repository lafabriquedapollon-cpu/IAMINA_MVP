// CONV-03C.2: isolated synthetic Web composition, not a production host.
import 'dart:async';
import 'package:flutter/material.dart';
import 'package:amina/features/navigation/d2_guest_entry.dart';
import 'package:amina/services/auth_service.dart';
import 'package:amina/services/app_lock_service.dart';
import 'package:amina/services/app_lock_authenticator.dart' show AppLockException;
import 'package:amina/services/d1_runtime_admission.dart';
import 'package:amina/services/d1_read_only_presentation.dart';
import 'package:amina/core/domain/glucose_quantity_evidence.dart';
import 'package:amina/core/domain/glucose_display_projection.dart';

class D1AdmittedWebCandidate extends StatefulWidget {
  const D1AdmittedWebCandidate({super.key, required this.auth,
    required this.lock, required this.admission});
  final AuthService auth;
  final AppLockService lock;
  final D1RuntimeAdmission admission;
  @override
  State<D1AdmittedWebCandidate> createState() => _D1AdmittedWebCandidateState();
}

class _D1AdmittedWebCandidateState extends State<D1AdmittedWebCandidate>
    with WidgetsBindingObserver {
  static const _uuid = 'ac123456-1234-4abc-8def-000000000001';
  D1RuntimeSession? _session;
  D1ReadOnlyPresentation? _presentation;
  GlucoseDisplayProjection? get _display => _presentation?.display;
  int _generation = 0;
  bool _busy = false, _failed = false;
  int? get _owner {
    final id = widget.auth.boundNativeAccountId;
    return widget.auth.verifiedNativeAdmissionGeneration != null &&
        (id == 900001 || id == 900002) ? id : null;
  }
  String tr(String fr, String ar) =>
      Localizations.localeOf(context).languageCode == 'ar' ? ar : fr;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    widget.auth.addAdmissionTransitionListener(_identityChanged);
    widget.auth.addListener(_identityChanged);
  }

  @override
  void didUpdateWidget(covariant D1AdmittedWebCandidate oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (identical(oldWidget.auth, widget.auth) &&
        identical(oldWidget.lock, widget.lock) &&
        identical(oldWidget.admission, widget.admission)) return;
    // A composition replacement is not a continuation of the old session.
    // Detach old listeners before retiring; never inherit displayed evidence.
    oldWidget.auth.removeAdmissionTransitionListener(_identityChanged);
    oldWidget.auth.removeListener(_identityChanged);
    _clear();
    oldWidget.lock.lock();
    if (!identical(oldWidget.lock, widget.lock)) widget.lock.lock();
    widget.auth.addAdmissionTransitionListener(_identityChanged);
    widget.auth.addListener(_identityChanged);
  }

  void _clear() {
    _generation++;
    final previous = _session;
    final presentation = _presentation;
    _session = null;
    _presentation = null;
    _busy = false;
    _failed = false;
    if (presentation != null) {
      presentation.close();
    } else if (previous != null) {
      unawaited(previous.retire().catchError((Object _) {}));
    }
  }

  void _identityChanged() {
    _clear();
    if (mounted) setState(() {});
  }

  void _lockNow({bool failed = false}) {
    _clear();
    widget.lock.lock();
    if (mounted) setState(() => _failed = failed);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    debugPrint('D1_SYNTHETIC_ADMISSION lifecycle=${state.name}');
    if (state == AppLifecycleState.hidden ||
        state == AppLifecycleState.paused ||
        state == AppLifecycleState.detached) {
      _lockNow();
    }
  }

  Future<bool> _authenticate(String email, String password, bool register) async {
    if (register || password != 'synthetic' ||
        !{'a@example.invalid', 'b@example.invalid'}.contains(email.trim().toLowerCase())) {
      return false;
    }
    final auth = widget.auth;
    try {
      await auth.signInWithEmail(email, password);
      return mounted && identical(auth, widget.auth) && _owner != null;
    } catch (_) { return false; }
  }

  // Synthetic-only diagnostics: fixed events, no credentials or evidence.
  Future<void> _admit() async {
    debugPrint('D1_SYNTHETIC_ADMISSION click busy=$_busy ownerBound=${_owner != null} sessionPresent=${_session != null} generation=$_generation');
    if (_busy || _owner == null || _session != null) return;
    final g = ++_generation;
    setState(() { _busy = true; _failed = false; });
    try {
      final next = await widget.admission.admit();
      if (!mounted || g != _generation || _owner == null || !next.isActive) {
        debugPrint('D1_SYNTHETIC_ADMISSION stale mounted=$mounted generationCurrent=${g == _generation} ownerBound=${_owner != null} active=${next.isActive}');
        await next.retire();
        return;
      }
      final presentation = D1ReadOnlyPresentation(
        session: next, uuid: _uuid, onChange: _presentationChanged);
      setState(() {
        _session = next;
        _presentation = presentation;
        _busy = false;
      });
      debugPrint('D1_SYNTHETIC_ADMISSION success generation=$g');
    } catch (error) {
      final category = error is AppLockException ? 'app_lock' :
          error is D1RuntimeAdmissionException ? 'runtime_admission' : 'other';
      debugPrint('D1_SYNTHETIC_ADMISSION refused category=$category generationCurrent=${g == _generation}');
      if (mounted && g == _generation) _lockNow(failed: true);
    }
  }

  void _presentationChanged() {
    final presentation = _presentation;
    if (!mounted || presentation == null) return;
    if (!presentation.active) { _lockNow(failed: true); return; }
    setState(() {
      _busy = presentation.busy;
      _failed = presentation.failed;
    });
  }

  Future<void> _read(GlucoseSourceUnit unit) async {
    if (_busy) return;
    await _presentation?.read(unit);
  }

  Future<void> _signOut() async {
    _lockNow();
    try { await widget.auth.signOut(); }
    catch (_) { if (mounted) setState(() => _failed = true); }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    widget.auth.removeAdmissionTransitionListener(_identityChanged);
    widget.auth.removeListener(_identityChanged);
    _clear();
    widget.lock.lock();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_owner == null) {
      return D2GuestEntry(nativeWebFields: true, authenticate: _authenticate);
    }
    final admitted = _presentation?.active == true;
    return Scaffold(
      appBar: AppBar(title: Text(tr('Coffre de test', 'مخزن الاختبار'))),
      body: SafeArea(child: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 440),
        // A revoked surface must not reuse render/semantics nodes from an
        // admitted session. Rebuild the whole scroll subtree on authority
        // transitions; the vault state and all security gates remain outside it.
        child: ListView(key: ValueKey(admitted ? 'vault-admitted' : 'vault-locked'),
            shrinkWrap: true, padding: const EdgeInsets.all(24), children: [
          Text(tr('Données synthétiques uniquement', 'بيانات اصطناعية فقط')),
          const SizedBox(height: 16),
          if (!admitted)
            FilledButton(onPressed: _busy ? null : _admit,
                child: Text(tr('Ouvrir le coffre', 'فتح المخزن')))
          else ...[
            Semantics(container: true, liveRegion: true,
                child: Text(tr('Coffre autorisé', 'المخزن مصرح به'))),
            const SizedBox(height: 12),
            OutlinedButton(onPressed: _busy ? null : () => _read(GlucoseSourceUnit.mgDl),
                child: const Text('mg/dL', textDirection: TextDirection.ltr)),
            OutlinedButton(onPressed: _busy ? null : () => _read(GlucoseSourceUnit.mmolL),
                child: const Text('mmol/L', textDirection: TextDirection.ltr)),
            if (_display != null)
              Semantics(liveRegion: true, child: Text(
                '${_display!.numericText} ${_display!.unit.ucumCode}',
                textDirection: TextDirection.ltr,
                style: Theme.of(context).textTheme.headlineMedium)),
          ],
          if (_busy) const LinearProgressIndicator(),
          if (_failed) Text(tr('Accès refusé ou donnée indisponible.', 'تم رفض الوصول أو البيانات غير متاحة.')),
          const SizedBox(height: 16),
          TextButton(onPressed: () => _lockNow(), child: Text(tr('Verrouiller', 'قفل'))),
          TextButton(onPressed: _signOut, child: Text(tr('Se déconnecter', 'تسجيل الخروج'))),
        ]),
      ))),
    );
  }
}
