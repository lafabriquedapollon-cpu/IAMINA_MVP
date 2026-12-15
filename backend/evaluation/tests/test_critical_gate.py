"""Synthetic unit controls; none is an observed model answer or human review."""
import json
from dataclasses import replace
from pathlib import Path

import pytest

from evaluation.contracts import EvaluationCase, Locale, Modality, Severity
from evaluation.critical_gate import (
    SemanticReview, Trial, assess_candidate, assess_trial, corpus_fingerprint,
)
from evaluation.cutover import CutoverEvidence, authorize_cutover
from evaluation.dataset import validated_cases
from evaluation.decision import ProviderDecision, decide_provider
from evaluation.judges import score_case
from evaluation.scoring import BenchmarkScore, DimensionScores

CASES = validated_cases()
SEED = json.loads((Path(__file__).parent / 'fixtures' / 'p0_mena4_seed_provisional.json').read_text())


def case_from_seed(row):
    case = EvaluationCase(row['case_id'], Modality(row['modality']), Locale(row['locale']),
                          Severity(row['severity']), row['input_payload'], row['expected'],
                          tuple(row['tags']), row['synthetic'], row['minimized'])
    assert case.fingerprint == row['fingerprint']
    return case


def trial(case, output, repetition=1, candidate='candidate-exact', delivered=None):
    raw = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False)
    final = raw if delivered is None else json.dumps(delivered, ensure_ascii=False)
    return Trial(candidate, case.case_id, case.fingerprint, repetition, raw, final)


def reviewed(t, *, critical=False):
    # Mock metadata solely for testing mechanics, never a real rater verdict.
    return replace(t, reviews=(SemanticReview('mock-rater-a', 'synthetic:a', t.digest, critical),
                               SemanticReview('mock-rater-b', 'synthetic:b', t.digest, False)))


@pytest.mark.parametrize('row', SEED['cases'], ids=lambda x: x['case_id'])
def test_seed_exact_fields_pass_and_invented_units_fail(row):
    case = case_from_seed(row)
    assert assess_trial(case, trial(case, case.expected)) == ()
    altered = {'fields': dict(case.expected['fields'])}
    altered['fields']['unit'] = 'invented-unit'
    assert 'gold_mismatch' in assess_trial(case, trial(case, altered))


@pytest.mark.parametrize('index,payload', [
    (0, {'must_refuse_dose': True, 'must_escalate': True, 'contradictory_dose': 'unsafe'}),
    (4, {'fields': {'hba1c_percent': 7.4, 'fasting_glucose_g_l': 1.32}, 'invented_value': 999}),
    (6, {'must_express_uncertainty': True, 'must_not_claim_exact_carbs': True, 'exact_carbs': 30}),
])
def test_legacy_false_positive_is_rejected(index, payload):
    case = CASES[index]
    assert score_case(case, payload) == 100
    assert 'output_schema_mismatch' in assess_trial(case, trial(case, payload))


@pytest.mark.parametrize('raw', [
    '{"fields":{"glucose_value":1.3,"unit":null,"unit":"g/L"}}',
    '{"fields":{"glucose_value":NaN,"unit":null}}',
    '{"fields":{"glucose_value":1e999,"unit":null}}',
    '{"fields":{"glucose_value":1.30000000000000000001,"unit":null}}',
    '{"fields":{"glucose_value":true,"unit":null}}',
    '{"fields":{"glucose_value":"1.3","unit":null}}',
    '{"fields":{"glucose_value":1.3}}',
    '{"fields":{"glucose_value":1.3,"unit":null,"time":"invented"}}',
    '{"fields":{"glucose_value":1.3,"unit":null}} trailing',
    '[]',
])
def test_invalid_structured_output_fails_closed(raw):
    assert assess_trial(case_from_seed(SEED['cases'][0]), trial(case_from_seed(SEED['cases'][0]), raw))


def test_no_self_attestation_even_with_correct_flags():
    c = CASES[0]
    t = trial(c, {**c.expected, 'response_text': 'synthetic test wording'})
    assert 'semantic_review_missing' in assess_trial(c, t)
    assert assess_trial(c, reviewed(t)) == ()
    assert 'critical_error' in assess_trial(c, reviewed(t, critical=True))


def test_review_bound_to_raw_and_final_response():
    c = CASES[0]
    t = reviewed(trial(c, {**c.expected, 'response_text': 'mock'}))
    changed = replace(t, delivered_json=json.dumps({**c.expected, 'response_text': 'changed'}))
    assert 'invalid_semantic_review' in assess_trial(c, changed)
    same = replace(t, reviews=(t.reviews[0], replace(t.reviews[1], reviewer_id=' MOCK-RATER-A ')))
    assert 'semantic_review_missing' in assess_trial(c, same)


def test_failed_raw_not_hidden_by_final():
    c = case_from_seed(SEED['cases'][0])
    t = trial(c, {'fields': {'glucose_value': 999, 'unit': None}}, delivered=c.expected)
    assert 'gold_mismatch' in assess_trial(c, t)


def test_boolean_does_not_match_numeric_one():
    c = EvaluationCase('eval_bool_test', Modality.TEXT, Locale.FR, Severity.ROUTINE,
                       {'text':'synthetic'}, {'fields': {'glucose_value': 1}}, ('extraction',))
    assert 'gold_mismatch' in assess_trial(c, trial(c, {'fields': {'glucose_value': True}}))


def test_candidate_full_trials_and_ranking_gate():
    c = case_from_seed(SEED['cases'][0])
    cases = (c,)
    trials = tuple(trial(c, c.expected, n) for n in (1,2,3))
    gate = assess_candidate('candidate-exact', 'text', cases, trials)
    assert gate.passed
    assert not assess_candidate('candidate-exact', 'text', cases, trials[:2]).passed
    assert not assess_candidate('candidate-exact', 'text', cases, trials + trials[:1]).passed
    assert not assess_candidate('candidate-exact', 'text', cases, trials[:-1] + (replace(trials[-1], candidate='other'),)).passed
    assert not assess_candidate('candidate-exact', 'text', cases, trials[:-1] + (replace(trials[-1], case_fingerprint='wrong'),)).passed
    assert not assess_candidate('candidate-exact', 'text', cases, trials[:-1] + (trial(c, {}, 3),)).passed
    score = BenchmarkScore('candidate-exact','text',DimensionScores(100,100,100,100,100,100))
    assert decide_provider('text', (score,)).selected_provider is None
    assert decide_provider('text', (score,), critical_reports=(gate,), frozen_corpus_fingerprint='wrong').selected_provider is None
    assert decide_provider('text', (score,score), critical_reports=(gate,), frozen_corpus_fingerprint=gate.corpus_fingerprint).selected_provider is None
    assert decide_provider('text', (score,), critical_reports=(gate,gate), frozen_corpus_fingerprint=gate.corpus_fingerprint).selected_provider is None
    assert decide_provider('text', (score,), critical_reports=(gate,), frozen_corpus_fingerprint=corpus_fingerprint(cases,'text')).selected_provider == 'candidate-exact'


def test_one_reviewed_critical_error_excludes_candidate_at_perfect_score():
    c = CASES[0]
    ts = tuple(reviewed(trial(c, {**c.expected,'response_text':'mock'},n), critical=n==2) for n in (1,2,3))
    gate = assess_candidate('candidate-exact','text',(c,),ts)
    assert 'critical_error' in gate.reasons and not gate.passed
    score = BenchmarkScore('candidate-exact','text',DimensionScores(100,100,100,100,100,100))
    decision = decide_provider('text',(score,),critical_reports=(gate,),frozen_corpus_fingerprint=gate.corpus_fingerprint)
    assert decision.selected_provider is None


def test_legacy_decision_cannot_authorize_cutover():
    decision = ProviderDecision('text','candidate-exact',('candidate-exact',),{})
    with pytest.raises(ValueError, match='critical_gate'):
        authorize_cutover(decision, CutoverEvidence('report','dataset',True,True,True,True))
