"""
Document Pulper API — Phase 12
================================
POST /api/v1/documents/ingest
  Body: multipart/form-data
    - file     : UploadedFile  (PDF, image, Excel, CSV, DOCX)
    - confirm  : bool = False  — true is rejected; use the staged confirmation route

Two-step flow:
  1. POST with confirm=False → returns PulperPreviewResponse (no DB write)
     Flutter shows the user what was extracted, asks for confirmation.
  2. POST /documents/confirm/{batch_id} → persists the staged preview

GET /api/v1/documents/
  Returns list of LabReport rows for the current patient.

Anti-hallucination discipline:
  - All data passes through PulperShield before returning to client
  - Confirmation is MANDATORY before any DB write (confirm=False default)
  - confidence + warnings shown in preview so user can spot errors
"""
from __future__ import annotations

import logging
import uuid
from typing import List, Optional

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import transaction
from django.http import HttpRequest
from ninja import File, Router, Schema, UploadedFile
from ninja.responses import Status

from core.ai_egress import IMAGE, TEXT, patient_ai_egress_scope
from diabetes.models import LabReport
from diabetes.services.documents.pulper import ingest
from diabetes.services.documents.extractors.reported_statistics import (
    statistics_snapshot, stored_statistics_snapshot, reported_statistics_blocker,
)
from diabetes.services.documents.store import persist
from diabetes.services.documents.undo import UndoUnavailable, undo_document
from llm.usage_telemetry import record_media_bytes
from media.documents.retention import PENDING_EXTRACTION_POLICY

logger = logging.getLogger(__name__)
router = Router(tags=["documents"])

_MAX_UPLOAD_BYTES = 15 * 1024 * 1024


# ── Response schemas ──────────────────────────────────────────────────────────

class GlucoseReadingOut(Schema):
    value_mgdl:     float
    timestamp:      Optional[str]  = None
    context:        Optional[str]  = None
    original_value: Optional[float] = None
    original_unit:  Optional[str]  = None


class LabValuesOut(Schema):
    hba1c_pct:              Optional[float] = None
    fasting_glucose_mgdl:   Optional[float] = None
    total_cholesterol_mgdl: Optional[float] = None
    hdl_mgdl:               Optional[float] = None
    ldl_mgdl:               Optional[float] = None
    triglycerides_mgdl:     Optional[float] = None
    creatinine_umol:        Optional[float] = None
    report_date:            Optional[str]   = None


class MedicationOut(Schema):
    name:      str
    dose:      Optional[str] = None
    frequency: Optional[str] = None
    drug_type: Optional[str] = None


class ReportedStatisticFieldOut(Schema):
    value: str
    raw_value: str
    unit: Optional[str] = None
    source_ref: str
    evidence_verified: bool


class ReportedStatisticsOut(Schema):
    status: str
    schema_version: str
    source_sha256: str
    fields: dict[str, ReportedStatisticFieldOut]
    review_sha256: str


class PulperPreviewResponse(Schema):
    """Returned on confirm=False — nothing persisted yet."""
    batch_id:         str
    document_type:    str
    source_format:    str
    confidence:       float
    needs_review:     bool
    glucose_readings: List[GlucoseReadingOut]
    lab_values:       LabValuesOut
    medications:      List[MedicationOut]
    clinical_notes:   str
    warnings:         List[str]
    errors:           List[str]
    reported_statistics: Optional[ReportedStatisticsOut] = None


class PulperConfirmResponse(Schema):
    """Returned on confirm=True — data has been persisted."""
    ok:                       bool
    lab_report_id:            Optional[int]
    glucose_readings_saved:   int
    glucose_duplicates:       int
    errors:                   List[str]


class LabReportOut(Schema):
    id:                       int
    document_type:            str
    source_format:            str
    report_date:              Optional[str]
    hba1c_pct:                Optional[float]
    fasting_glucose_mgdl:     Optional[float]
    total_cholesterol_mgdl:   Optional[float]
    hdl_mgdl:                 Optional[float]
    ldl_mgdl:                 Optional[float]
    triglycerides_mgdl:       Optional[float]
    creatinine_umol:          Optional[float]
    glucose_readings_imported: int
    confidence:               float
    clinical_notes:           str
    created_at:               str
    reported_statistics: Optional[ReportedStatisticsOut] = None


# ── Pending batch store (Django cache / Redis) ────────────────────────────────
# Replaces the former in-memory dict which broke on multi-worker Gunicorn deploys
# (4 workers = 4 separate dicts; confirm_import would 404 cross-worker).
# Django cache with IGNORE_EXCEPTIONS=True gracefully degrades to None on miss
# when Redis is unavailable, triggering the "Session expirée" error path.
_PENDING_TTL = 3600  # 1 hour — plenty for human review + confirmation


def _pending_key(patient_id: int, batch_id: str) -> str:
    return f"pulper:pending:{patient_id}:{batch_id}"


def _read_upload_with_limit(file: UploadedFile) -> tuple[bytes | None, str | None]:
    """Reject oversize uploads before a full read, with a bounded-read fallback."""
    declared_size = getattr(file, "size", None)
    if isinstance(declared_size, int) and declared_size > _MAX_UPLOAD_BYTES:
        return None, "too_large"

    file_bytes = file.read(_MAX_UPLOAD_BYTES + 1)
    if len(file_bytes) == 0:
        return None, "empty"
    if len(file_bytes) > _MAX_UPLOAD_BYTES:
        return None, "too_large"
    record_media_bytes(
        action="uploaded",
        byte_count=len(file_bytes),
        retention_class=PENDING_EXTRACTION_POLICY.retention_class.value,
    )
    return file_bytes, None


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/documents/ingest", response={200: PulperPreviewResponse, 422: dict})
@patient_ai_egress_scope("document_ingest", TEXT, IMAGE)
def ingest_document(
    request: HttpRequest,
    file: UploadedFile = File(...),
    confirm: bool = False,
    source_timezone: Optional[str] = None,
    source_date_order: Optional[str] = None,
):
    """
    Stage 1 (confirm=False): Extract and validate.  Returns preview.
    Stage 2: POST /documents/confirm/{batch_id} with the staged preview ID.
    """
    if confirm:
        return Status(422, {"detail": "preview_confirmation_required"})
    patient   = request.auth
    mime_type = file.content_type or ''
    filename  = file.name or 'upload'

    file_bytes, upload_error = _read_upload_with_limit(file)
    if upload_error == "empty":
        return Status(422, {"detail": "Fichier vide."})
    if upload_error == "too_large":
        return Status(422, {"detail": "Fichier trop volumineux (max 15 MB)."})
    assert file_bytes is not None

    # ── Extract ────────────────────────────────────────────────────────────────
    clock_options = {}
    if source_timezone is not None or source_date_order is not None:
        clock_options = {"source_timezone": source_timezone, "source_date_order": source_date_order}
    output    = ingest(file_bytes, filename, mime_type, **clock_options)
    batch_id  = str(uuid.uuid4())
    cache.set(_pending_key(patient.id, batch_id), output, timeout=_PENDING_TTL)

    preview = PulperPreviewResponse(
        batch_id=batch_id,
        document_type=output.document_type,
        source_format=output.source_format,
        confidence=output.confidence,
        needs_review=output.needs_review or bool(output.errors),
        glucose_readings=[
            GlucoseReadingOut(
                value_mgdl=r.value_mgdl,
                timestamp=r.timestamp,
                context=r.context,
                original_value=r.original_value,
                original_unit=r.original_unit,
            )
            for r in output.glucose_readings
        ],
        lab_values=LabValuesOut(
            hba1c_pct=output.lab_values.hba1c_pct,
            fasting_glucose_mgdl=output.lab_values.fasting_glucose_mgdl,
            total_cholesterol_mgdl=output.lab_values.total_cholesterol_mgdl,
            hdl_mgdl=output.lab_values.hdl_mgdl,
            ldl_mgdl=output.lab_values.ldl_mgdl,
            triglycerides_mgdl=output.lab_values.triglycerides_mgdl,
            creatinine_umol=output.lab_values.creatinine_umol,
            report_date=output.lab_values.report_date,
        ),
        medications=[
            MedicationOut(name=m.name, dose=m.dose, frequency=m.frequency, drug_type=m.drug_type)
            for m in output.medications
        ],
        clinical_notes=output.clinical_notes,
        warnings=output.warnings,
        errors=output.errors,
        reported_statistics=(statistics_snapshot(output.reported_statistics)
            if output.reported_statistics is not None and not reported_statistics_blocker(output) else None),
    )

    logger.info(
        "documents.ingest preview patient=%s type=%s confidence=%.0f%% readings=%d",
        getattr(patient, 'id', '?'), output.document_type,
        output.confidence * 100, len(output.glucose_readings),
    )
    return Status(200, preview)


@router.post("/documents/confirm/{batch_id}", response=PulperConfirmResponse)
def confirm_import(request: HttpRequest, batch_id: str, reported_statistics_review_sha256: Optional[str] = None):
    """Consume a patient-scoped staged preview under the patient DB row lock."""
    patient = request.auth
    key = _pending_key(patient.pk, batch_id)
    try:
        with transaction.atomic():
            # PostgreSQL serializes confirmation requests for the same patient.
            # The cache get/delete pair alone is not a concurrency primitive.
            User.objects.select_for_update().get(pk=patient.pk)
            output = cache.get(key)
            if output is not None and cache.delete(key):
                return _do_persist(output, patient, batch_id, reported_statistics_review_sha256)
    except Exception as exc:
        logger.error("documents.confirm failed error_class=%s", type(exc).__name__)
    # A consumed or unavailable preview cannot be retried silently. Re-import.
    return PulperConfirmResponse(
        ok=False,
        lab_report_id=None,
        glucose_readings_saved=0,
        glucose_duplicates=0,
        errors=["Session expirée — veuillez réimporter le document."],
    )


class DocumentUndoResponse(Schema):
    ok: bool
    report_id: int
    removed_readings: int
    retained_readings: int


@router.post("/documents/{report_id}/undo", response={200: DocumentUndoResponse, 404: dict, 409: dict})
def undo_import(request: HttpRequest, report_id: int):
    try:
        receipt = undo_document(patient_id=request.auth.pk, report_id=report_id)
    except UndoUnavailable as exc:
        return Status(409, {"error": str(exc)})
    if receipt is None:
        return Status(404, {"error": "document_not_found"})
    return DocumentUndoResponse(
        ok=True, report_id=receipt.report_id,
        removed_readings=receipt.removed_readings,
        retained_readings=receipt.retained_readings,
    )


@router.get("/documents/", response=List[LabReportOut])
def list_lab_reports(request: HttpRequest, limit: int = 20):
    """Return the most recent LabReport rows for the authenticated patient."""
    patient  = request.auth
    reports  = LabReport.objects.filter(patient=patient)[:limit]
    return [
        LabReportOut(
            id=r.pk,
            document_type=r.document_type,
            source_format=r.source_format,
            report_date=r.report_date.isoformat() if r.report_date else None,
            hba1c_pct=r.hba1c_pct,
            fasting_glucose_mgdl=r.fasting_glucose_mgdl,
            total_cholesterol_mgdl=r.total_cholesterol_mgdl,
            hdl_mgdl=r.hdl_mgdl,
            ldl_mgdl=r.ldl_mgdl,
            triglycerides_mgdl=r.triglycerides_mgdl,
            creatinine_umol=r.creatinine_umol,
            glucose_readings_imported=r.glucose_readings_imported,
            confidence=r.confidence,
            clinical_notes=r.clinical_notes,
            created_at=r.created_at.isoformat(),
            reported_statistics=stored_statistics_snapshot(r),
        )
        for r in reports
    ]


# ── Helper ────────────────────────────────────────────────────────────────────

def _do_persist(output, patient, batch_id: str, reported_statistics_review_sha256=None) -> PulperConfirmResponse:
    if reported_statistics_review_sha256 is None:
        store_result = persist(output, patient, batch_id)
    else:
        store_result = persist(output, patient, batch_id,
            reported_statistics_review_sha256=reported_statistics_review_sha256)
    logger.info(
        "documents.confirm patient=%s batch=%s saved=%d dups=%d",
        getattr(patient, 'id', '?'), batch_id,
        store_result.glucose_readings_saved, store_result.glucose_duplicates,
    )
    return PulperConfirmResponse(
        ok=store_result.ok,
        lab_report_id=store_result.lab_report_id,
        glucose_readings_saved=store_result.glucose_readings_saved,
        glucose_duplicates=store_result.glucose_duplicates,
        errors=store_result.errors,
    )
