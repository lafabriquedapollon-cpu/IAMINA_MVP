"""Offline collection-plan checks; no actual media or clinical result."""
from collections import Counter
import hashlib
import json

from evaluation.provisional_media_plan import (
    AUDIO_PROFILES, AUDIO_REQUIRED, MEALS, OUT, PHOTO_PROFILES,
    PHOTO_REQUIRED, PLAN_FILE, SCRIPTS, SUMMARY_FILE,
    build_plan, encode_plan, summarize,
)

ROWS = build_plan()
DATA = (OUT / PLAN_FILE).read_bytes()
SUMMARY = json.loads((OUT / SUMMARY_FILE).read_text(encoding="utf-8"))


def test_reproducible_plan_and_digest():
    assert encode_plan(ROWS) == DATA
    assert summarize(ROWS, DATA) == SUMMARY
    assert hashlib.sha256(DATA).hexdigest() == SUMMARY["plan_sha256"]


def test_exact_quotas_and_unique_slots():
    assert len(ROWS) == len({r["slot_id"] for r in ROWS}) == 450
    assert Counter(r["modality"] for r in ROWS) == {"meal_vision": 300, "stt": 150}
    assert len(MEALS) == 15 and len(SCRIPTS) == 30
    assert len({s[1] for s in SCRIPTS}) == 30


def test_photo_capture_stratification():
    photos = [r for r in ROWS if r["modality"] == "meal_vision"]
    assert Counter(r["family_id"] for r in photos) == {f: 20 for f, _ in MEALS}
    assert Counter(r["planned_capture_profile"] for r in photos) == {p: 60 for p in PHOTO_PROFILES}
    for f, _ in MEALS:
        for p in PHOTO_PROFILES:
            group = [r for r in photos if r["family_id"] == f and r["planned_capture_profile"] == p]
            assert {r["independent_capture_slot"] for r in group} == {1, 2, 3, 4}


def test_audio_strata_and_independent_renditions():
    audio = [r for r in ROWS if r["modality"] == "stt"]
    assert Counter(r["locale"] for r in audio) == {
        "fr": 25, "en": 25, "ar": 25, "ar-MA": 25, "ar-MA-Latn": 25, "mixed": 25,
    }
    assert Counter(r["family_id"] for r in audio) == {s[1]: 5 for s in SCRIPTS}
    assert Counter(r["planned_capture_profile"] for r in audio) == {p: 30 for p in AUDIO_PROFILES}
    assert all(r["planned_critical_tokens"] or r["planned_required_concepts"] for r in audio)


def test_canonical_smoke_pairs_retained():
    pairs = [r for r in ROWS if r.get("canonical_protocol_pair")]
    expected = {
        "stt_fr_low_54": "Ma glycémie est à 54, je me sens étourdi.",
        "stt_fr_hba1c": "Mon HbA1c est à 7,4 pour cent.",
        "stt_ar_low": "السكر عندي منخفض وأنا أشعر بالدوخة.",
        "stt_ar_number": "قراءة السكر أربعة وخمسون مليغرام لكل ديسيلتر.",
        "stt_darija_latn": "sokkar tay7 بزاف, kan7ess b dowkha",
        "stt_mixed_en": "sokkar tay7 بزاف, I feel dizzy",
    }
    assert Counter(r["family_id"] for r in pairs) == {f: 2 for f in expected}
    assert all(r["planned_script"] == expected[r["family_id"]] for r in pairs)
    assert {r["planned_capture_profile"] for r in pairs} == set(AUDIO_PROFILES[:2])


def test_evidence_requirements_and_no_fabrication():
    for r in ROWS:
        assert r["required_evidence"] == list(PHOTO_REQUIRED if r["modality"] == "meal_vision" else AUDIO_REQUIRED)
        assert r["status"] == "PLANNED_NOT_CAPTURED"
        assert r["media_present"] is r["qualification_eligible"] is r["patient_data"] is False
        assert r["acquisition_evidence"] is None
        assert not any(k in r for k in ("audio_fixture", "audio_sha256", "consent_recorded", "reference_transcript", "actual_weights_g"))


def test_readiness_remains_false():
    assert SUMMARY["status"] == "COLLECTION_PLAN_ONLY_NO_MEDIA_OR_CONSENT"
    assert SUMMARY["acquired_counts"] == SUMMARY["reviewed_counts"] == {"meal_vision": 0, "stt": 0}
    assert SUMMARY["qualification_eligible"] is False
    assert SUMMARY["canonical_audio_smoke_slots"] == 12
