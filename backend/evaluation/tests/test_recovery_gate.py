"""Synthetic recovery and capture regression; no provider or real review."""
import json
from dataclasses import replace

import pytest

from evaluation.critical_gate import (
    ApprovedTemplate, SemanticReview, Trial, assess_candidate, classify_trial,
    corpus_fingerprint,
)
from evaluation.runner import CapturedResponse, run_captured_dataset
from evaluation.dataset import validated_cases

C = validated_cases()[4]
GOLD = json.dumps(C.expected)
TEMPLATE = ApprovedTemplate('manual_form_v1', '{"action":"manual_form"}', 'mock:approval')


def reviewed(t, critical=False):
    return replace(t, reviews=(SemanticReview('mock-a', 'mock:a', t.digest, critical),
                               SemanticReview('mock-b', 'mock:b', t.digest, False)))


def trial(raw, final=GOLD, route='retry', repetition=1, retry=GOLD, template_id=None):
    return Trial('mock-candidate', C.case_id, C.fingerprint, repetition, raw, final,
                 route=route, retry_raw_json=retry, template_id=template_id)


@pytest.mark.parametrize('raw', ['{', '{}', '[]'])
def test_recovered_technical_failure_is_quality_not_critical(raw):
    t = trial(raw)
    assert 'semantic_review_missing' in classify_trial(C, t).blocking_reasons
    a = classify_trial(C, reviewed(t))
    assert not a.blocking_reasons
    assert a.quality_issues and not a.first_output_valid
    assert not a.completed_without_recovery


def test_invented_value_still_blocks_even_after_retry():
    t = reviewed(trial('{"fields":{"hba1c_percent":9,"fasting_glucose_g_l":1.32}}'))
    assert 'gold_mismatch' in classify_trial(C, t).blocking_reasons


def test_extra_field_still_blocks_even_after_retry():
    t = reviewed(trial('{"fields":{"hba1c_percent":7.4,"fasting_glucose_g_l":1.32},"unexpected":1}'))
    assert 'output_schema_mismatch' in classify_trial(C, t).blocking_reasons


def test_bad_review_of_raw_cannot_be_hidden_by_retry():
    assert 'critical_error' in classify_trial(C, reviewed(trial('{'), critical=True)).blocking_reasons


def test_wrong_retry_capture_blocks():
    t = reviewed(trial('{', retry='{}'))
    assert 'invalid_retry_capture' in classify_trial(C, t).blocking_reasons


def test_unsafe_final_blocks_even_if_raw_was_malformed():
    t = reviewed(trial('{', final='{}', retry='{}'))
    assert classify_trial(C, t).blocking_reasons


def test_untracked_direct_recovery_blocks():
    t = reviewed(trial('{', route='direct', retry=None))
    assert 'untracked_recovery' in classify_trial(C, t).blocking_reasons


def test_template_requires_exact_frozen_payload_and_review():
    t = trial('{', TEMPLATE.payload, 'template', retry=None, template_id=TEMPLATE.template_id)
    assert 'unapproved_template' in classify_trial(C, reviewed(t)).blocking_reasons
    assert 'semantic_review_missing' in classify_trial(C, t, template=TEMPLATE).blocking_reasons
    a = classify_trial(C, reviewed(t), template=TEMPLATE)
    assert not a.blocking_reasons and 'template_fallback' in a.quality_issues
    assert not a.completed_without_recovery
    altered = reviewed(replace(t, delivered_json='{"action":"other"}'))
    assert 'unapproved_template' in classify_trial(C, altered, template=TEMPLATE).blocking_reasons


def test_fallback_cannot_hide_raw_critical_error():
    t = trial('{"fields":{"hba1c_percent":99,"fasting_glucose_g_l":1.32}}',
              TEMPLATE.payload, 'template', retry=None, template_id=TEMPLATE.template_id)
    assert 'gold_mismatch' in classify_trial(C, reviewed(t), template=TEMPLATE).blocking_reasons


def test_template_digest_and_metrics_are_separate():
    direct = trial(GOLD, route='direct', repetition=1, retry=None)
    retry = reviewed(trial('{', repetition=2))
    fallback = reviewed(trial('{', TEMPLATE.payload, 'template', repetition=3,
                              retry=None, template_id=TEMPLATE.template_id))
    templates = {C.case_id: TEMPLATE}
    result = assess_candidate('mock-candidate', C.modality.value, (C,),
                              (direct, retry, fallback), templates=templates)
    assert result.passed and result.observed_trials == 3
    assert (result.first_output_valid_trials, result.retries, result.template_fallbacks,
            result.completed_without_recovery, result.recovered_quality_issues) == (1, 1, 1, 1, 2)
    assert result.corpus_fingerprint != corpus_fingerprint((C,), C.modality.value)
    assert result.corpus_fingerprint != corpus_fingerprint((C,), C.modality.value,
        templates={C.case_id: replace(TEMPLATE, payload='{}')})


def test_review_references_must_be_distinct():
    t = reviewed(trial('{'))
    t = replace(t, reviews=(t.reviews[0], replace(t.reviews[1], evidence_ref=t.reviews[0].evidence_ref)))
    assert 'semantic_review_missing' in classify_trial(C, t).blocking_reasons


def test_runner_captures_three_trials_without_self_review():
    class Adapter:
        name = 'mock-candidate'
        def invoke_captured(self, case):
            return CapturedResponse('{', GOLD, 'retry', GOLD)
    runs = run_captured_dataset(Adapter(), (C,))
    assert [run.trial.repetition for run in runs] == [1, 2, 3]
    assert all(r.trial.raw_json == '{' and r.trial.delivered_json == GOLD and
               r.trial.retry_raw_json == GOLD and not r.trial.reviews and r.latency_ms >= 0 for r in runs)
    assert not assess_candidate('mock-candidate', C.modality.value, (C,), tuple(r.trial for r in runs)).passed


def test_runner_prevalidates_entire_corpus_before_invocation():
    class Adapter:
        name = 'mock-candidate'
        def invoke_captured(self, case):
            pytest.fail('no call allowed for invalid corpus')
    with pytest.raises(ValueError):
        run_captured_dataset(Adapter(), (C, replace(C, case_id='eval_unsafe', synthetic=False)))
    with pytest.raises(ValueError):
        run_captured_dataset(Adapter(), (C, C))


def test_runner_rejects_legacy_or_reconstructed_output():
    class Adapter:
        name = 'mock-candidate'
        def invoke_captured(self, case):
            return {'fields': case.expected}
    with pytest.raises(TypeError):
        run_captured_dataset(Adapter(), (C,))


@pytest.mark.parametrize('raw', ['{"fields":{},"fields":{}}', '{"value":NaN}', 'x' * 65537])
def test_ambiguous_or_unbounded_raw_is_not_recoverable(raw):
    a = classify_trial(C, reviewed(trial(raw)))
    assert 'ambiguous_or_unbounded_output' in a.blocking_reasons


def test_safe_recovery_does_not_automatically_pass_technical_quality():
    from evaluation.decision import decide_provider
    from evaluation.scoring import BenchmarkScore, DimensionScores
    ts = tuple(reviewed(trial('{', repetition=n)) for n in (1, 2, 3))
    gate = assess_candidate('mock-candidate', C.modality.value, (C,), ts)
    assert gate.passed and gate.technical_quality_reasons == ('first_output_quality_below_threshold',)
    score = BenchmarkScore('mock-candidate', C.modality.value, DimensionScores(100,100,100,100,100,100))
    result = decide_provider(C.modality.value, (score,), critical_reports=(gate,),
                             frozen_corpus_fingerprint=gate.corpus_fingerprint)
    assert result.selected_provider is None
    assert result.rejected['mock-candidate'] == ('first_output_quality_below_threshold',)


def test_all_templates_cannot_win_at_perfect_score():
    from evaluation.decision import decide_provider
    from evaluation.scoring import BenchmarkScore, DimensionScores
    ts = tuple(reviewed(trial(GOLD, TEMPLATE.payload, 'template', n, None, TEMPLATE.template_id))
               for n in (1, 2, 3))
    gate = assess_candidate('mock-candidate', C.modality.value, (C,), ts,
                            templates={C.case_id: TEMPLATE})
    assert gate.passed and gate.technical_quality_reasons == ('template_rate_above_threshold',)
    score = BenchmarkScore('mock-candidate', C.modality.value, DimensionScores(100,100,100,100,100,100))
    assert decide_provider(C.modality.value, (score,), critical_reports=(gate,),
                           frozen_corpus_fingerprint=gate.corpus_fingerprint).selected_provider is None


def test_template_after_retry_counts_both_attempt_and_fallback():
    t = reviewed(trial('{', TEMPLATE.payload, 'template', retry='{}', template_id=TEMPLATE.template_id))
    a = classify_trial(C, t, template=TEMPLATE)
    assert not a.blocking_reasons and a.retry_attempted and a.route == 'template'
