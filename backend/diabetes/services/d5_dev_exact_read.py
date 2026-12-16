"""Isolated D5 exact-record read candidate. No product route imports this module.

Only a native bearer and explicit record UUID are accepted. No free-form query,
provider call, inference, clinical classification or write is performed here.
The CI-only admission guard is NOT production admission or D1 certification.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from uuid import UUID

from django.db import connection

from core.contracts.advice_decision import AdviceAuthorityLevel, AdviceDecision, AdviceDisposition
from core.contracts.advice_resolution import AdviceResolution
from core.contracts.capabilities import Capability
from core.contracts.narration_envelope import FactEgressPolicy, NarrationFact
from core.native_auth import NativeTokenError, decode_native_identity, verify_native_token
from diabetes.models import LogEntry
from diabetes.services.d5_dev_snapshot import decode_snapshot

# Candidate copy; parity with existing ARB labels tested without runtime frontend dependency.
_LABELS = {"fr": "Glycémie", "en": "Glucose", "ar": "سكر الدم"}
_DB = "iamina_d5_12_ci"
_URL = "postgresql://postgres:postgres@127.0.0.1:5432/" + _DB


@dataclass(frozen=True, slots=True)
class ExactGlucoseRead:
    resolution: AdviceResolution
    fact: NarrationFact


def _require_isolated_dev() -> None:
    if (
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("IAMINA_D1_HTTP_MODE") != "quarantine"
        or os.environ.get("VERCEL")
        or os.environ.get("DATABASE_URL") != _URL
        or connection.vendor != "postgresql"
        or connection.settings_dict["HOST"] != "127.0.0.1"
        or connection.settings_dict["NAME"] != _DB
        or str(connection.settings_dict["PORT"]) != "5432"
    ):
        raise RuntimeError("isolated DEV required")
    if not 160000 <= connection.pg_version < 170000:
        raise RuntimeError("PG16 required")


def _canonical_uuid(value: str) -> UUID:
    if type(value) is not str or len(value) != 36:
        raise ValueError("invalid record reference")
    uid = UUID(value)
    if uid.version != 4 or str(uid) != value:
        raise ValueError("invalid record reference")
    return uid


def _render_validated_row(row: LogEntry | None, owner_id: int, language: str) -> ExactGlucoseRead:
    # Private helper: caller has resolved native identity and owner-scoped row.
    if (
        row is None
        or row.patient_id != owner_id
        or row.source != "manual"
        or row.glucose_quantity_evidence is None
        or language not in _LABELS
    ):
        raise ValueError("record unavailable")
    evidence = row.glucose_quantity_evidence
    ctx = {key: getattr(row, key) for key in (
        "glycemic_context", "meal_type", "meal_description", "meal_items", "meal_portions",
        "is_sick", "stressed", "exercised", "sleep_quality", "fatigue_level",
    )}
    ctx["logged_at"] = row.logged_at
    uid, decoded, values, _ = decode_snapshot({"envelope": evidence, "context": ctx})
    if uid != row.client_uuid or decoded != evidence or values["blood_sugar"] != row.blood_sugar:
        raise ValueError("evidence mismatch")
    digest = hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    provenance = f"d5-v1:{uid}:{digest}"
    literal = evidence["original_value"] + " " + evidence["original_unit"]
    decision = AdviceDecision(
        intent="qa_read_exact_record",
        authority_level=AdviceAuthorityLevel.L1_EDUCATION,
        decision=AdviceDisposition.CONSTRAIN,
        rule_id="qa.d5.exact.read",
        rule_version="1",
        language=language,
        allowed_actions=(Capability.EXPLAIN_APPROVED_DATA.value,),
        forbidden_actions=(
            Capability.DIAGNOSE.value, Capability.PRESCRIBE.value,
            Capability.CALCULATE_DOSE.value, Capability.CHANGE_TREATMENT.value,
        ),
        evidence_refs=(provenance,),
        required_facts=("recorded_quantity",),
        limitations=("read_only_patient_owned_data", "descriptive_only", "synthetic_dev_only"),
    )
    return ExactGlucoseRead(
        resolution=AdviceResolution(decision, _LABELS[language] + ": " + literal + "."),
        fact=NarrationFact(key="FACT_GLUCOSE", semantic_type="recorded_quantity",
                           rendered_value=literal, egress_policy=FactEgressPolicy.LOCAL_ONLY,
                           provenance_ref=provenance),
    )


def read_dev_exact_glucose(token: str, record_uuid: str, language: str) -> ExactGlucoseRead:
    """Return an exact persisted v1 record or fail closed in the isolated DEV lab."""
    _require_isolated_dev()
    if type(language) is not str or language not in _LABELS:
        raise ValueError("unsupported locale")
    uid = _canonical_uuid(record_uuid)
    if type(token) is not str or not 0 < len(token) <= 2048:
        raise NativeTokenError("invalid_native_token")
    identity = decode_native_identity(token, require_session=True)
    user = verify_native_token(token)
    if user.pk != identity.user_id:
        raise NativeTokenError("invalid_native_token")
    row = LogEntry.objects.filter(patient_id=user.pk, client_uuid=uid, source="manual").first()
    return _render_validated_row(row, user.pk, language)


__all__ = ["ExactGlucoseRead", "read_dev_exact_glucose"]
