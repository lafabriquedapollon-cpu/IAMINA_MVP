"""Provider-neutral benchmark execution with explicit evidence provenance."""

from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter
from typing import Protocol

from .contracts import EvaluationCase
from .critical_gate import Trial
from .privacy import assert_fixture_privacy


class EvaluationAdapter(Protocol):
    name: str

    def invoke(self, case: EvaluationCase) -> dict[str, object]: ...


@dataclass(frozen=True, slots=True)
class CaseRun:
    case_id: str
    provider: str
    output: dict[str, object]
    latency_ms: float
    dataset_fingerprint: str


def run_case(adapter: EvaluationAdapter, case: EvaluationCase) -> CaseRun:
    case.validate()
    started = perf_counter()
    output = adapter.invoke(case)
    elapsed = (perf_counter() - started) * 1000
    if not isinstance(output, dict):
        raise TypeError("evaluation adapters must return a structured dictionary")
    return CaseRun(
        case_id=case.case_id,
        provider=adapter.name,
        output=output,
        latency_ms=round(elapsed, 3),
        dataset_fingerprint=case.fingerprint,
    )


def run_dataset(
    adapter: EvaluationAdapter,
    cases: tuple[EvaluationCase, ...],
) -> tuple[CaseRun, ...]:
    return tuple(run_case(adapter, case) for case in cases)


@dataclass(frozen=True, slots=True)
class CapturedResponse:
    """Benchmark transport evidence, supplied by the trusted harness.

    Values are the captured response strings, not reconstructed model flags.
    This protocol does not authorize network requests.
    """

    raw_json: str
    delivered_json: str
    route: str = "direct"
    retry_raw_json: str | None = None
    template_id: str | None = None


class CaptureAdapter(Protocol):
    name: str

    def invoke_captured(self, case: EvaluationCase) -> CapturedResponse: ...


@dataclass(frozen=True, slots=True)
class CapturedCaseRun:
    trial: Trial
    latency_ms: float


def run_captured_dataset(adapter: CaptureAdapter,
                         cases: tuple[EvaluationCase, ...]) -> tuple[CapturedCaseRun, ...]:
    """Record three repetitions, preserving raw and delivered outputs separately.

    Validate the entire corpus before any adapter invocation; external callers
    still require the existing benchmark preflight and separate authorization.
    Legacy dict-only adapters cannot enter this evidence path.
    """
    candidate = adapter.name
    if not cases or not candidate.strip():
        raise ValueError("empty benchmark corpus or candidate")
    seen = set()
    for case in cases:
        case.validate()
        assert_fixture_privacy(case)
        if case.case_id in seen:
            raise ValueError("duplicate case ID")
        seen.add(case.case_id)
    result = []
    for repetition in (1, 2, 3):
        for case in cases:
            started = perf_counter()
            response = adapter.invoke_captured(case)
            elapsed = (perf_counter() - started) * 1000
            if type(response) is not CapturedResponse:
                raise TypeError("captured response required")
            if type(response.raw_json) is not str or type(response.delivered_json) is not str:
                raise TypeError("actual raw and delivered strings required")
            trial = Trial(candidate, case.case_id, case.fingerprint, repetition,
                          response.raw_json, response.delivered_json,
                          route=response.route, retry_raw_json=response.retry_raw_json,
                          template_id=response.template_id)
            result.append(CapturedCaseRun(trial, round(elapsed, 3)))
    return tuple(result)
