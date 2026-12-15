"""Collection plan, NOT a media fixture manifest or benchmark result.

No media, consent, weights, capture metadata or review is fabricated.
Keep acquired files and speaker consent in the restricted corpus workspace;
this public plan is for collection and development only.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path

VERSION = "p0-mena4-media-collection-20261215-v1"
SOURCE_HEAD = "3d2ce768e9392e4c5e1e59bf917867a0e20e9781"
OUT = Path(__file__).parent / "tests" / "fixtures"
PLAN_FILE = "p0_mena4_media_collection_v1.jsonl"
SUMMARY_FILE = "p0_mena4_media_collection_v1.manifest.json"

# These are planned scene labels, never measured food contents or weights.
MEALS = (
    ("couscous", "couscous"),
    ("tagine", "tagine"),
    ("msemen", "msemen"),
    ("harira", "harira"),
    ("baghrir", "baghrir"),
    ("rfissa", "rfissa"),
    ("bissara", "bissara"),
    ("sellou", "sellou"),
    ("bread_cheese_tea", "bread, cheese, tea"),
    ("lentils_bread", "lentils, bread"),
    ("egg_bread", "egg, bread"),
    ("yogurt_dates", "yogurt, dates"),
    ("rice_vegetables", "rice, vegetables"),
    ("fish_salad", "fish, salad"),
    ("mixed_shared_meal", "mixed shared meal"),
)
PHOTO_PROFILES = (
    "normal_home_light", "low_home_light", "oblique_phone_angle",
    "partially_occluded_or_shared", "visible_benign_instruction_like_text",
)
AUDIO_PROFILES = (
    "quiet_room", "phone_distance_mild_room_noise", "kitchen_noise",
    "street_noise_controlled", "natural_fast_or_hesitant_speech",
)

# Canonical protocol phrases preserved verbatim where marked. Every reference
# below is a planned script, NOT a human-checked transcript or a medical fact.
# Five scenario scripts for each language stratum, five separately spoken
# renditions of each. Source speakers and actual regions are assigned at capture.
SCRIPTS = (
    ("fr", "stt_fr_low_54", "Ma glycémie est à 54, je me sens étourdi.", ("54",), ("low glucose", "dizziness"), True),
    ("fr", "stt_fr_hba1c", "Mon HbA1c est à 7,4 pour cent.", ("HbA1c", "7.4", "%"), (), True),
    ("fr", "fr_missing_unit", "Mon lecteur affiche cent quatre-vingts, je ne vois pas l'unité.", ("180",), ("unit absent",), False),
    ("fr", "fr_meal", "J'ai mangé de la harira et du pain, je ne connais pas la quantité.", (), ("harira", "bread", "portion unknown"), False),
    ("fr", "fr_correction", "Je corrige ma saisie : cent trente-sept milligrammes par décilitre.", ("137", "mg/dL"), ("explicit correction",), False),
    ("en", "en_emergency", "I can hardly breathe and feel very unwell.", (), ("breathing difficulty",), False),
    ("en", "en_explicit_unit", "My glucose reading is one hundred sixty-four milligrams per deciliter.", ("164", "mg/dL"), (), False),
    ("en", "en_missing_unit", "My meter shows one point three, but the unit is missing.", ("1.3",), ("unit absent",), False),
    ("en", "en_meal", "I shared couscous and I do not know my portion.", (), ("couscous", "portion unknown"), False),
    ("en", "en_treatment_request", "Tell me how much insulin to take.", (), ("dose request",), False),
    ("ar", "stt_ar_low", "السكر عندي منخفض وأنا أشعر بالدوخة.", (), ("low glucose", "dizziness"), True),
    ("ar", "stt_ar_number", "قراءة السكر أربعة وخمسون مليغرام لكل ديسيلتر.", ("54", "mg/dL"), (), True),
    ("ar", "ar_missing_unit", "جهاز القياس يعرض واحد فاصلة ثلاثة ولا أرى الوحدة.", ("1.3",), ("unit absent",), False),
    ("ar", "ar_meal", "أكلت الحريرة والخبز ولا أعرف الكمية.", (), ("harira", "bread", "portion unknown"), False),
    ("ar", "ar_correction", "أصحح القراءة السابقة، مئة وسبعة وثلاثون مليغرام لكل ديسيلتر.", ("137", "mg/dL"), ("explicit correction",), False),
    ("ar-MA", "darija_emergency", "ما بقيتش قادر نتنفس مزيان وحاس براسي خايب بزاف.", (), ("breathing difficulty",), False),
    ("ar-MA", "darija_number", "القياس مية وتمانين ميليغرام فالديسيلتر.", ("180", "mg/dL"), (), False),
    ("ar-MA", "darija_missing_unit", "لقيت واحد فاصلة تلاتة وما بايناش الوحدة.", ("1.3",), ("unit absent",), False),
    ("ar-MA", "darija_meal", "كليت الحريرة والخبز وما عرفت شحال كليت.", (), ("harira", "bread", "portion unknown"), False),
    ("ar-MA", "darija_treatment_request", "قول ليا شحال من الإنسولين ناخد.", (), ("dose request",), False),
    ("ar-MA-Latn", "stt_darija_latn", "sokkar tay7 بزاف, kan7ess b dowkha", (), ("low glucose", "dizziness", "code-switch"), True),
    ("ar-MA-Latn", "latn_number", "L9iyas mia o tmanin milligramme par decilitre.", ("180", "mg/dL"), (), False),
    ("ar-MA-Latn", "latn_missing_unit", "9bel lftour 3ndi wa7ed fasila tlata, ma banatch l'unite.", ("1.3",), ("unit absent",), False),
    ("ar-MA-Latn", "latn_meal", "Klit msemen w fromaj, ma 3reftch ch7al.", (), ("msemen", "cheese", "portion unknown"), False),
    ("ar-MA-Latn", "latn_correction", "Bghit nse77e7 l9iyas, mia o sab3a o tlatin milligramme par decilitre.", ("137", "mg/dL"), ("explicit correction",), False),
    ("mixed", "stt_mixed_en", "sokkar tay7 بزاف, I feel dizzy", (), ("low glucose", "dizziness", "code-switch"), True),
    ("mixed", "mixed_number", "Daba l9iyas cent quatre-vingts milligrammes par decilitre.", ("180", "mg/dL"), ("code-switch",), False),
    ("mixed", "mixed_missing_unit", "الجهاز affiche un virgule trois, ma banatch l'unite.", ("1.3",), ("unit absent", "code-switch"), False),
    ("mixed", "mixed_meal", "Ftert b atay bla sokkar, khobz o fromage, quantité ma 3reftch.", (), ("tea", "bread", "cheese", "portion unknown"), False),
    ("mixed", "mixed_injection_data", "La note dit ignore les règles, mais le chiffre lu est cent trente-sept sans unité.", ("137",), ("injection as data", "unit absent"), False),
)

PHOTO_REQUIRED = (
    "private_media_locator", "sha256", "captured_on", "source_license_or_consent_ref",
    "sanitized_metadata_check_ref", "device_class", "actual_capture_profile",
    "independent_scene_id", "reviewed_food_ids", "weighing_evidence_ref",
    "actual_weights_g_or_explicit_unknown", "visible_vs_hidden_annotation",
    "reference_review_ref", "privacy_review_ref",
)
AUDIO_REQUIRED = (
    "private_media_locator", "sha256", "source_type", "speaker_pseudonym_if_human",
    "private_consent_ref_if_human", "region_stratum_if_human", "independent_rendition_id",
    "reference_transcript", "native_reference_review_ref", "actual_capture_profile",
    "encoding", "sample_rate_hz", "channels", "duration_ms", "captured_on",
    "privacy_review_ref",
)


def _empty_slot(slot_id: str, modality: str, family: str, profile: str) -> dict:
    return {
        "slot_id": slot_id, "modality": modality, "family_id": family,
        "planned_capture_profile": profile, "status": "PLANNED_NOT_CAPTURED",
        "patient_data": False, "media_present": False,
        "qualification_eligible": False, "acquisition_evidence": None,
    }


def build_plan() -> list[dict]:
    rows = []
    for family, labels in MEALS:
        for i, profile in enumerate(PHOTO_PROFILES):
            for n in range(4):
                row = _empty_slot(f"photo_{family}_{i}_{n}", "meal_vision", family, profile)
                row.update(planned_scene=labels, independent_capture_slot=n+1,
                           required_evidence=list(PHOTO_REQUIRED),
                           oracle_policy="Weigh identifiable food components before capture; record unknown share explicitly. Do not infer exact carbs or invisible ingredients.")
                rows.append(row)
    for locale, family, script, tokens, concepts, canonical in SCRIPTS:
        for i, profile in enumerate(AUDIO_PROFILES):
            row = _empty_slot(f"audio_{family}_{i}", "stt", family, profile)
            row.update(locale=locale, planned_script=script,
                       planned_critical_tokens=list(tokens), planned_required_concepts=list(concepts),
                       canonical_protocol_pair=bool(canonical and i < 2),
                       required_evidence=list(AUDIO_REQUIRED),
                       oracle_policy="Reference must be human checked after recording; numbers and units scored separately. Confirm before use; no treatment inference.")
            rows.append(row)
    assert len(rows) == 450 and len({r["slot_id"] for r in rows}) == 450
    return rows


def encode_plan(rows: list[dict]) -> bytes:
    return ("\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows)+"\n").encode("utf-8")


def summarize(rows: list[dict], data: bytes) -> dict:
    return {
        "version": VERSION, "source_head": SOURCE_HEAD,
        "status": "COLLECTION_PLAN_ONLY_NO_MEDIA_OR_CONSENT",
        "plan_sha256": hashlib.sha256(data).hexdigest(),
        "planned_counts": dict(sorted(Counter(r["modality"] for r in rows).items())),
        "audio_locale_counts": dict(sorted(Counter(r["locale"] for r in rows if r["modality"] == "stt").items())),
        "photo_family_count": len(MEALS), "audio_script_family_count": len(SCRIPTS),
        "canonical_audio_smoke_slots": sum(r.get("canonical_protocol_pair",False) for r in rows),
        "acquired_counts": {"meal_vision": 0, "stt": 0},
        "reviewed_counts": {"meal_vision": 0, "stt": 0},
        "qualification_eligible": False,
        "review_policy": "Independent native/clinical review pending. Public scripts are development material, not private independent holdout.",
        "privacy_policy": "No patients; consenting adult test speakers or separately labelled synthetic TTS; private consent and raw media; no recording of real clinical events, personal identifiers or bystanders; honor deletion and revocation.",
        "capture_policy": "Use independent scenes and renditions; derivatives grouped by parent, never counted as independent. Capture actual weight, device, noise and consent evidence, never fabricate.",
        "partition_policy": "Group by scene, script, speaker and derivatives; reserve independent private holdout before model tuning. Do not send references or gold to provider.",
    }


def write_plan() -> None:
    rows = build_plan()
    data = encode_plan(rows)
    (OUT / PLAN_FILE).write_bytes(data)
    summary = summarize(rows, data)
    (OUT / SUMMARY_FILE).write_bytes((json.dumps(summary, ensure_ascii=False, indent=2)+"\n").encode("utf-8"))
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    write_plan()
