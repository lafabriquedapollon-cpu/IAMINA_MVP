// CONV-03B1: runtime admission contract, not wired into main or legacy host.
// Durable possession, fencing and atomic authorization belong to the backend.
// No production implementation is admitted by this file alone.
import 'dart:async';
import 'dart:math';

import '../core/domain/glucose_quantity_evidence.dart';
import '../core/domain/glucose_display_projection.dart';
import '../features/journal/d1_journal_collection_v1.dart';
import '../features/journal/journal_business_payload_v1.dart';
import '../features/journal/journal_read_contract_v1.dart';
import 'd1_first_onboarding_profile_contract.dart';
import 'd1_first_use_routing_observation.dart';
import 'd1_journal_runtime_contract.dart';
import 'app_lock_service.dart';
import 'auth_service.dart';
import 'd1_prf_possession.dart';
import 'package:flutter/foundation.dart' show visibleForTesting;

typedef D1RuntimeIdentity = ({int owner, int epoch, int generation});

// Only the coordinator can construct or cancel an acquisition. The backend
// receives read-only authority checks, never the guard's claim/activate methods.
// This is an in-process contract, not protection against compromised origin JS.
final class D1RuntimeAcquisition {
  final D1RuntimeIdentity identity;
  final String acquisitionId;
  final bool Function() _pending;
  final bool Function() _session;
  final D1PrfPossession Function() _takePrf;
  final void Function() _revokePrf;
  final Completer<void> _cancelled = Completer<void>();

  D1RuntimeAcquisition._(this.identity, this.acquisitionId,
      this._pending, this._session, this._takePrf, this._revokePrf);

  static String _newId() {
    final random = Random.secure();
    return List.generate(32, (_) =>
        random.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
  }

  bool get isPending => !_cancelled.isCompleted && _pending();
  bool get isSessionCurrent => !_cancelled.isCompleted && _session();
  bool get isCancelled => _cancelled.isCompleted;
  Future<void> get cancelled => _cancelled.future;

  D1PrfPossession takePrfPossession() {
    if (!isPending) throw const D1RuntimeAdmissionException();
    try { return _takePrf(); }
    catch (_) { throw const D1RuntimeAdmissionException(); }
  }

  void _cancel() {
    if (!_cancelled.isCompleted) {
      _cancelled.complete();
      _revokePrf();
    }
  }
}

/// Trusted internal composition boundary. Implementations must acquire a
/// possession-bound durable lease, never open a legacy DB or return raw keys.
/// Each read must itself enforce the durable fence, including after async work.
abstract interface class D1DurableRuntimeBackend {
  // On failure, the backend must clean up its own partial acquisition.
  // A mismatched lease must never be operated on by the coordinator.
  // Check acquisition.isPending inside the durable transaction, not merely
  // before it; cancellation is a signal, never evidence of durable retirement.
  Future<D1DurableRuntimeLease> acquire(D1RuntimeAcquisition acquisition);
}

abstract interface class D1DurableRuntimeLease {
  D1RuntimeIdentity get identity;
  // Persist this ID with the fence; compare it on all reads and retire CAS.
  String get acquisitionId;
  Future<bool> verifyCurrent();
  Future<GlucoseQuantityEvidence?> readEvidence(String uuid);
  // Must retire only this lease, be idempotent and never revoke its successor.
  Future<void> retire();
}

final class D1RuntimeAdmissionException implements Exception {
  const D1RuntimeAdmissionException();
}

/// An admitted session with explicitly supported journal operations, no generic escape.
final class D1RuntimeSession implements D1FirstOnboardingWritePort,
    D1FirstUseRoutingReadPort {
  final D1RuntimeAcquisition _acquisition;
  final D1DurableRuntimeLease _lease;
  bool _retired = false;
  Future<void>? _retirement;
  bool _durableRetirementFailed = false;

  // A failed durable retirement remains observable; never reopens the session.
  bool get durableRetirementFailed => _durableRetirementFailed;

  D1RuntimeSession._(this._acquisition, this._lease);

  bool _matchesLease() => _lease.identity == _acquisition.identity &&
      _lease.acquisitionId == _acquisition.acquisitionId;

  // Local authorization only; durable currency is checked on every read.
  @override
  bool get isActive => !_retired && _acquisition.isSessionCurrent;

  /// Local invalidation signal, not evidence of durable retirement.
  @override
  Future<void> get locallyRetired => _acquisition.cancelled;

  void _requireActive() {
    if (!isActive) throw const D1RuntimeAdmissionException();
  }

  Future<void> _verify() async {
    _requireActive();
    if (!_matchesLease() || !await _lease.verifyCurrent() || !_matchesLease()) {
      throw const D1RuntimeAdmissionException();
    }
    _requireActive();
  }

  Future<GlucoseQuantityEvidence?> readEvidence(String uuid) async {
    try {
      await _verify();
      if (!RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$').hasMatch(uuid)) {
        throw const D1RuntimeAdmissionException();
      }
      _requireActive();
      final result = await _lease.readEvidence(uuid);
      await _verify();
      _requireActive();
      if (result != null && !result.hasExplicitSourceUnit) {
        throw const D1RuntimeAdmissionException();
      }
      return result;
    } catch (error) {
      if (_lease is D1CompleteJournalLease) {
        return _failJournalOperation(error);
      }
      await retire();
      throw const D1RuntimeAdmissionException();
    }
  }

  // Complete business journal operations are available only on this SAME
  // admitted durable lease, if its product implementation supports them.
  // This does not acquire a second lease or modify authorization.
  D1CompleteJournalLease _requireJournalLease() {
    final lease = _lease;
    if (lease is! D1CompleteJournalLease) {
      throw const D1RuntimeAdmissionException();
    }
    return lease as D1CompleteJournalLease;
  }

  static final RegExp _journalUuid = RegExp(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
  );

  void _requireJournalUuid(String uuid) {
    if (uuid.length != 36 || !_journalUuid.hasMatch(uuid)) {
      throw const D1RuntimeAdmissionException();
    }
  }

  void _checkCompleteEntry(JournalCompleteReadV1 entry) {
    _requireJournalUuid(entry.metadata.clientUuid);
    // R2 rejects malformed/non-finite quantities and invalid evidence.
    // This is validation of an already typed business value, not attestation.
    JournalBusinessPayloadV1.decode(JournalBusinessPayloadV1.encode(entry));
    final fatigue = entry.context.fatigueLevel;
    if (fatigue != null &&
        (fatigue < -9007199254740991 || fatigue > 9007199254740991)) {
      throw const D1RuntimeAdmissionException();
    }
    // A new product measurement must have an explicit original unit.
    // Do not manufacture evidence for a historical partial entry.
    if (!entry.evidence.hasExplicitSourceUnit) {
      throw const D1RuntimeAdmissionException();
    }
  }

  Future<D1JournalReadResult> readJournalEntry(String clientUuid) async {
    try {
      await _verify();
      _requireJournalUuid(clientUuid);
      final journal = _requireJournalLease();
      _requireActive();
      final result = await journal.readJournalEntry(clientUuid);
      await _verify();
      _requireActive();
      if (result.clientUuid != clientUuid) {
        throw const D1RuntimeAdmissionException();
      }
      if (result is D1JournalFull) {
        _checkCompleteEntry(result.entry);
      } else if (result is D1JournalPartial &&
          !result.reading.evidence.hasExplicitSourceUnit) {
        throw const D1RuntimeAdmissionException();
      }
      _requireActive();
      return result;
    } catch (error) {
      return _failJournalOperation(error);
    }
  }

  /// Measures only. A successful empty list is not a failed read.
  Future<List<D1JournalMeasureV1>> readJournalMeasures({
    required D1JournalRangeV1 range,
    required DateTime now,
  }) async {
    try {
      await _verify();
      final lease = _lease;
      if (lease is! D1JournalMeasureLease) {
        throw const D1RuntimeAdmissionException();
      }
      _requireActive();
      final rows = await (lease as D1JournalMeasureLease).readJournalMeasures(
        days: range.days, now: now,
      );
      await _verify();
      _requireActive();
      if (rows.length > 2048) throw const D1RuntimeAdmissionException();
      final seen = <String>{};
      final lower = now.subtract(Duration(days: range.days));
      for (final row in rows) {
        _requireJournalUuid(row.clientUuid);
        if (!seen.add(row.clientUuid) ||
            !row.evidence.hasExplicitSourceUnit ||
            (range.days != 0 && (row.effectiveAt.isBefore(lower) ||
                row.effectiveAt.isAfter(now)))) {
          throw const D1RuntimeAdmissionException();
        }
      }
      final result = List<D1JournalMeasureV1>.unmodifiable(rows);
      await _verify();
      _requireActive();
      return result;
    } catch (error) {
      return _failJournalOperation(error);
    }
  }

  Future<D1JournalCreateReceipt> createJournalEntry(
      JournalCompleteReadV1 entry, {required String operationId}) async {
    try {
      await _verify();
      _checkCompleteEntry(entry);
      _requireJournalUuid(operationId);
      final journal = _requireJournalLease();
      _requireActive();
      // The durable implementation, not this wrapper, is the only source
      // of a commit result. It MUST recheck its existing authorization in
      // the real transaction. Local checks cannot substitute that guarantee.
      final receipt = await journal.createJournalEntry(entry, operationId: operationId);
      await _verify();
      _requireActive();
      if (receipt.clientUuid != entry.metadata.clientUuid) {
        throw const D1RuntimeAdmissionException();
      }
      return receipt;
    } catch (error) {
      return _failJournalOperation(error);
    }
  }

  /// This port uses only the already-admitted session. The product lease
  /// checks the actual full V3 absent state in its private transaction; no
  /// caller or local projection can claim that an old vault is empty.
  @override
  Future<void> createProfileFromOnboarding(
    D1FirstOnboardingInput input, {
    required String operationId,
  }) async {
    try {
      await _verify();
      _requireJournalUuid(operationId);
      final lease = _lease;
      if (lease is! D1FirstOnboardingDurableLease) {
        throw const D1RuntimeAdmissionException();
      }
      _requireActive();
      final committedOperationId =
          await (lease as D1FirstOnboardingDurableLease).createFirstUseProfile(
            input, operationId: operationId,
          );
      await _verify();
      _requireActive();
      if (committedOperationId != operationId) {
        throw const D1RuntimeAdmissionException();
      }
    } catch (error) {
      await _failJournalOperation(error);
    }
  }

  /// Same admitted lease only. A failed read is not a missing profile.
  @override
  Future<D1FirstUseRoutingObservation> readFirstUseRoutingObservation() async {
    try {
      await _verify();
      final lease = _lease;
      if (lease is! D1FirstUseRoutingDurableLease) {
        throw const D1RuntimeAdmissionException();
      }
      _requireActive();
      final result = await (lease as D1FirstUseRoutingDurableLease)
          .readFirstUseRoutingObservation();
      await _verify();
      _requireActive();
      return result;
    } catch (error) {
      return _failJournalOperation(error);
    }
  }

  Future<Never> _failJournalOperation(Object error) async {
    if (error is D1JournalRetirementUnconfirmed) {
      // Invalidate locally, but a failed durable retirement is not retried here.
      _retired = true;
      _durableRetirementFailed = true;
      _acquisition._cancel();
      throw error;
    }
    try {
      await retire();
    } catch (_) {
      throw const D1JournalRetirementUnconfirmed();
    }
    throw const D1RuntimeAdmissionException();
  }

  /// D1/D5 read-only seam. Derive a display from admitted evidence, never
  /// from an unguarded database, cached value, inferred unit or mutation port.
  Future<GlucoseDisplayProjection?> readDisplay(
      String uuid, GlucoseSourceUnit displayUnit) async {
    final evidence = await readEvidence(uuid);
    try {
      _requireActive();
      final display = evidence == null
          ? null
          : GlucoseDisplayProjection.fromEvidence(evidence, displayUnit);
      // Recheck the durable fence after projection and before delivery.
      await _verify();
      _requireActive();
      return display;
    } catch (error) {
      if (_lease is D1CompleteJournalLease) {
        return _failJournalOperation(error);
      }
      await retire();
      throw const D1RuntimeAdmissionException();
    }
  }

  /// Check currency of an already admitted presentation without reading data.
  /// A refusal retires this lease; callers must clear any rendered evidence.
  Future<void> confirmDisplayAuthority() async {
    try {
      await _verify();
    } catch (error) {
      if (_lease is D1CompleteJournalLease) {
        await _failJournalOperation(error);
      }
      await retire();
      throw const D1RuntimeAdmissionException();
    }
  }

  Future<void> retire() {
    _retired = true;
    _acquisition._cancel();
    return _retirement ??= Future<void>.sync(() {
      // A foreign/stale handle cannot be used for cleanup either.
      if (!_matchesLease()) throw const D1RuntimeAdmissionException();
      return _lease.retire();
    }).then<void>(
      (_) { _durableRetirementFailed = false; },
      onError: (Object _, StackTrace __) {
        _durableRetirementFailed = true;
        if (_lease is D1CompleteJournalLease) {
          // Product retreat retains the first unresolved result; never retry implicitly.
          throw const D1JournalRetirementUnconfirmed();
        }
        _retirement = null; // legacy explicit retry, never restore local authority
        throw const D1RuntimeAdmissionException();
      },
    );
  }
}

final class D1RuntimeAdmission {
  final AuthService _auth;
  final AppLockService _lock;
  final D1DurableRuntimeBackend _backend;
  final D1PrfAcquirer? _prf;
  D1RuntimeAdmission(this._auth, this._lock, this._backend,
      {required D1PrfAcquirer prf}) : _prf = prf;

  // Retains the prior abstract contract tests only. Never compose this
  // constructor into a real vault or product host.
  @visibleForTesting
  D1RuntimeAdmission.legacyFixture(this._auth, this._lock, this._backend)
      : _prf = null;

  // The issuer's watcher invalidates local authority synchronously. Durable
  // retirement is asynchronous; failures are not treated as proof of release.
  Future<D1RuntimeSession> admit() async {
    final owner = _auth.boundNativeAccountId;
    final generation = _auth.verifiedNativeAdmissionGeneration;
    if (owner == null || generation == null) {
      throw const D1RuntimeAdmissionException();
    }
    final identity = (owner: owner, epoch: AuthService.authEpoch, generation: generation);
    final acquisitionId = D1RuntimeAcquisition._newId();
    final prf = _prf;
    final proof = prf == null
        ? await _lock.issueVaultAdmissionProof()
        : await _lock.issuePrfVaultAdmissionProof(prf, acquisitionId: acquisitionId);
    final guard = _lock.consumeVaultAdmissionProof(proof, owner: owner);
    D1RuntimeSession? session;
    D1DurableRuntimeLease? lease;
    late final D1RuntimeAcquisition acquisition;
    try {
      acquisition = D1RuntimeAcquisition._(
          identity, acquisitionId,
          () => _auth.verifiedNativeAdmissionGeneration == generation &&
              guard.checkPending(owner, identity.epoch),
          () => guard.checkSession(owner, identity.epoch),
          () => guard.takePrfPossession(owner, identity.epoch),
          guard.revokePrfPossession);
    } catch (_) {
      guard.revokePrfPossession();
      throw const D1RuntimeAdmissionException();
    }
    bool matches(D1DurableRuntimeLease candidate) =>
        candidate.identity == identity &&
        candidate.acquisitionId == acquisition.acquisitionId;
    try {
      if (!guard.claim(owner, identity.epoch) ||
          !guard.watchRetirement(owner, identity.epoch, () {
            acquisition._cancel();
            final current = session;
            if (current != null) {
              unawaited(current.retire().catchError((Object _) {}));
            }
          }) || !acquisition.isPending) {
        throw const D1RuntimeAdmissionException();
      }
      lease = await _backend.acquire(acquisition);
      if (!acquisition.isPending || !matches(lease) ||
          !await lease.verifyCurrent() || !acquisition.isPending ||
          !matches(lease) || !guard.activate(owner, identity.epoch)) {
        throw const D1RuntimeAdmissionException();
      }
      session = D1RuntimeSession._(acquisition, lease);
      if (!session.isActive) throw const D1RuntimeAdmissionException();
      return session;
    } catch (error) {
      acquisition._cancel();
      if (error is D1JournalRetirementUnconfirmed) rethrow;
      if (session != null) {
        await session.retire();
      } else if (lease != null && matches(lease)) {
        await lease.retire();
      }
      throw const D1RuntimeAdmissionException();
    }
  }
}
