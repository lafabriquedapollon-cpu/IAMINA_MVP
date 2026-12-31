import 'dart:convert';

import '../core/domain/glucose_quantity_evidence.dart';
import '../features/journal/journal_read_contract_v1.dart';
import 'd1_first_onboarding_profile_contract.dart';
import 'd1_first_onboarding_wire_v1.dart';
import 'd1_first_use_routing_observation.dart';
import 'd1_journal_runtime_contract.dart';
import 'd1_journal_wire_v1.dart';
import 'd1_prf_possession_web.dart';
import 'd1_runtime_admission.dart';

/// Product-only adapter. The ordinary admission coordinator still owns
/// authorization; the old isolated read-only backend is not extended.
final class D1WebProductRuntimeBackend implements D1DurableRuntimeBackend {
  final D1WebPrfAcquirer _acquirer;
  const D1WebProductRuntimeBackend(this._acquirer);

  @override
  Future<D1DurableRuntimeLease> acquire(D1RuntimeAcquisition acquisition) async {
    final identity = acquisition.identity;
    final possession = acquisition.takePrfPossession();
    final lease = await _acquirer.openBoundProductLease(possession,
        owner: identity.owner, epoch: identity.epoch,
        generation: identity.generation, acquisitionId: acquisition.acquisitionId,
        isPending: () => acquisition.isPending,
        isSessionCurrent: () => acquisition.isSessionCurrent);
    if (!acquisition.isPending) {
      await lease.retireProduct();
      throw const D1RuntimeAdmissionException();
    }
    return _ProductLease(identity, acquisition.acquisitionId, lease);
  }
}

final class _ProductLease implements D1DurableRuntimeLease, D1CompleteJournalLease,
    D1JournalMeasureLease, D1FirstOnboardingDurableLease,
    D1FirstUseRoutingDurableLease {
  @override
  final D1RuntimeIdentity identity;
  @override
  final String acquisitionId;
  final D1WebPrfLease _lease;
  _ProductLease(this.identity, this.acquisitionId, this._lease);

  @override
  Future<bool> verifyCurrent() => _lease.verifyCurrent();

  @override
  Future<GlucoseQuantityEvidence?> readEvidence(String uuid) async {
    final data = await _lease.readProductEvidence(uuid);
    if (data == null) return null;
    if (data is! Map<String, dynamic> || data.length != 4 ||
        data['uuid'] != uuid || data['provenance'] != 'userEntered' ||
        data['originalValue'] is! num || data['unit'] is! String) {
      throw const D1RuntimeAdmissionException();
    }
    final unit = GlucoseSourceUnit.fromExplicitUcumCode(data['unit'] as String);
    if (unit == null) throw const D1RuntimeAdmissionException();
    return GlucoseQuantityEvidence.userEntry(
        originalValue: (data['originalValue'] as num).toDouble(), declaredUnit: unit);
  }

  @override
  Future<D1JournalReadResult> readJournalEntry(String clientUuid) async =>
      D1JournalWireV1.decodeRead(
          await _lease.readProductJournalEntry(clientUuid), clientUuid);

  @override
  Future<List<D1JournalMeasureV1>> readJournalMeasures({
    required int days, required DateTime now,
  }) async =>
      D1JournalWireV1.decodeMeasures(
        await _lease.readProductJournalMeasures(jsonEncode(
          D1JournalWireV1.encodeMeasureQuery(days, now))),
        days: days, now: now,
      );

  @override
  Future<D1JournalCreateReceipt> createJournalEntry(JournalCompleteReadV1 entry,
      {required String operationId}) async =>
      D1JournalWireV1.decodeCreateReceipt(
          await _lease.createProductJournalEntry(jsonEncode(
              D1JournalWireV1.encodeCreate(entry, operationId: operationId))),
          entry.metadata.clientUuid);

  @override
  Future<String> createFirstUseProfile(
    D1FirstOnboardingInput input, {
    required String operationId,
  }) async =>
      D1FirstOnboardingWireV1.decodeCommit(
        await _lease.createProductFirstUseProfile(jsonEncode(
          D1FirstOnboardingWireV1.encodeCreate(
            input,
            operationId: operationId,
            submittedAt: DateTime.now(),
          ),
        )),
        operationId,
      );

  @override
  Future<D1FirstUseRoutingObservation> readFirstUseRoutingObservation() async =>
      D1FirstUseRoutingObservation.decode(
        await _lease.readFirstUseRoutingObservation(),
      );

  @override
  Future<void> retire() => _lease.retireProduct();
}
