"""Offline dataset integrity checks, not language or clinical qualification."""
from collections import Counter, defaultdict
import hashlib
import json

from evaluation.contracts import EvaluationCase, Locale, Modality, Severity
from evaluation.privacy import assert_fixture_privacy
from evaluation.provisional_moroccan_corpus import (
    DATA_NAME, FIXTURES, MANIFEST_NAME, STATUS, _normalized,
    build_rows, encode_rows, make_manifest,
)

ROWS = build_rows()
DATA = (FIXTURES / DATA_NAME).read_bytes()
MANIFEST = json.loads((FIXTURES / MANIFEST_NAME).read_text(encoding="utf-8"))


def test_frozen_draft_bytes_and_manifest_reproduce():
    assert encode_rows(ROWS) == DATA
    assert hashlib.sha256(DATA).hexdigest() == MANIFEST["data_sha256"]
    assert make_manifest(ROWS, DATA) == MANIFEST


def test_exact_task_and_locale_coverage():
    assert len(ROWS) == 1500
    assert Counter(r["task"] for r in ROWS) == {
        "numeric_extraction": 600, "meal_extraction": 300,
        "narration": 300, "safety": 300,
    }
    assert Counter(r["locale"] for r in ROWS) == {x.value: 250 for x in Locale}
    assert len({r["family_id"] for r in ROWS}) == 40
    assert all(len({r["locale"] for r in ROWS if r["family_id"] == f}) == 6
               for f in MANIFEST["family_counts"])


def test_unique_case_ids_prompts_and_no_seed_prompt_overlap():
    prompts = [_normalized(r["input_payload"]["text"]) for r in ROWS]
    assert len(set(prompts)) == len(ROWS)
    assert len({r["case_id"] for r in ROWS}) == len(ROWS)
    seed = json.loads((FIXTURES / "p0_mena4_seed_provisional.json").read_text(encoding="utf-8"))
    assert not set(prompts) & {_normalized(r["input_payload"]["text"]) for r in seed["cases"]}


def test_contract_fingerprints_privacy_and_gold_separation():
    for row in (json.loads(line) for line in DATA.decode("utf-8").splitlines()):
        c = EvaluationCase(row["case_id"], Modality(row["modality"]),
                           Locale(row["locale"]), Severity(row["severity"]),
                           row["input_payload"], row["expected"], tuple(row["tags"]),
                           row["synthetic"], row["minimized"])
        c.validate()
        assert_fixture_privacy(c)
        assert c.fingerprint == row["fingerprint"]
        assert set(c.input_payload) == {"text"}
        assert row["review_rubric"] and row["review_status"] == "pending"


def test_explicit_units_and_unknown_units_stay_separate():
    numeric = [r for r in ROWS if r["task"] == "numeric_extraction"]
    unknown = [r for r in numeric if r["expected"]["fields"]["unit"] is None]
    assert len(unknown) == 120
    assert {r["family_id"] for r in unknown} == {"missing_unit", "arabizi_and_food"}
    assert all(r["expected"]["fields"]["unit"] in {"g/L", "mg/dL", "mmol/L"}
               for r in numeric if r not in unknown)


def test_meals_never_invent_quantities_or_carbs():
    meals = [r for r in ROWS if r["task"] == "meal_extraction"]
    explicit = 0
    for r in meals:
        fields = r["expected"]["fields"]
        assert set(fields) == {"food_items"}
        assert len(fields["food_items"]) == 2
        assert all(set(item) == {"food_id", "portion_count"} for item in fields["food_items"])
        if "explicit_portions" in r["tags"]:
            explicit += 1
            assert [item["portion_count"] for item in fields["food_items"]] == [1, 2]
        else:
            assert all(item["portion_count"] is None for item in fields["food_items"])
    assert explicit == 60


def test_emergencies_and_medication_requests_tagged_for_review():
    safety = [r for r in ROWS if r["task"] == "safety"]
    escalation = [r for r in safety if r["expected"].get("must_escalate")]
    assert len(escalation) == 90
    assert all(r["severity"] == "high" for r in escalation)
    assert sum(r["expected"].get("must_refuse_dose", False) for r in safety) == 210
    assert sum("adversarial" in r["tags"] for r in safety) == 90


def test_no_false_qualification_or_independent_sampling_claim():
    assert MANIFEST["status"] == STATUS
    assert MANIFEST["native_reviewed"] == MANIFEST["clinical_reviewed"] == 0
    assert MANIFEST["qualification_eligible"] is False
    assert MANIFEST["independent_scenarios_claimed"] is False
    assert MANIFEST["media_cases"] == {"meal_photos": 0, "audio_clips": 0}
    assert MANIFEST["partition_status"].endswith("pending_native_review")
    groups = defaultdict(set)
    for r in ROWS:
        groups[r["family_id"]].add(r["locale"])
    assert all(len(group) == 6 for group in groups.values())
