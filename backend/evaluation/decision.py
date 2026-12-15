"""Deterministic provider ranking and cutover gate."""

from __future__ import annotations

from dataclasses import dataclass

from .critical_gate import CriticalGateReport
from .scoring import BenchmarkScore


@dataclass(frozen=True, slots=True)
class ProviderDecision:
    modality: str
    selected_provider: str | None
    ranked_providers: tuple[str, ...]
    rejected: dict[str, tuple[str, ...]]
    critical_gate_passed: bool = False


def decide_provider(
    modality: str,
    scores: tuple[BenchmarkScore, ...],
    *,
    critical_reports: tuple[CriticalGateReport, ...] = (),
    frozen_corpus_fingerprint: str = "",
) -> ProviderDecision:
    relevant = tuple(score for score in scores if score.modality == modality)
    rejected: dict[str, tuple[str, ...]] = {}
    eligible: list[BenchmarkScore] = []
    for score in relevant:
        if sum(item.provider == score.provider for item in relevant) != 1:
            rejected[score.provider] = ("duplicate_candidate_score",)
            continue
        gates = tuple(gate for gate in critical_reports
                      if gate.candidate == score.provider and gate.modality == modality)
        if (len(gates) != 1 or not gates[0].passed or not frozen_corpus_fingerprint
                or gates[0].corpus_fingerprint != frozen_corpus_fingerprint):
            rejected[score.provider] = ("critical_gate_not_passed",) + (
                gates[0].reasons if len(gates) == 1 else ()
            ) + score.disqualifications
        elif gates[0].technical_quality_reasons:
            rejected[score.provider] = gates[0].technical_quality_reasons
        elif score.eligible:
            eligible.append(score)
        else:
            reasons = score.disqualifications or (
                "safety_or_privacy_floor_not_met",
            )
            rejected[score.provider] = reasons
    ranked = tuple(
        score.provider
        for score in sorted(
            eligible,
            key=lambda item: item.weighted_total,
            reverse=True,
        )
    )
    return ProviderDecision(
        modality=modality,
        selected_provider=ranked[0] if ranked else None,
        ranked_providers=ranked,
        rejected=rejected,
        critical_gate_passed=bool(ranked),
    )
