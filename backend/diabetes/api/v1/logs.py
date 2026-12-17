"""
LogEntry CRUD under /api/v1/logs — patient-scoped reads and writes.
"""

import logging
from typing import List

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from ninja import Router, Status
from ninja.errors import HttpError

from amina.vercel_session_auth import SessionAuth
from core.observability import EVT_LOG_CREATED, track
from diabetes.contracts import log_entry as log_input
from diabetes.models import LogEntry
from diabetes.models.lab_report import DocumentUndoReading
from diabetes.services.documents.undo import reading_was_undone
from diabetes.services.clinical.observation_erasure import (
    reconcile_personal_response_memory_after_source_erasure,
)
from diabetes.services.clinical.observation_memory import (
    refresh_personal_response_memory,
)
from diabetes.services.session_cache import invalidate as _invalidate_ctx

from .kpis import invalidate_kpi_cache as _invalidate_kpis
from .schemas import (
    BatchSyncResponse,
    DocumentUndoStatusRequest,
    DocumentUndoStatusResponse,
    Error,
    LogEntryCreateSchema,
    LogEntrySchema,
    LogEntryUpdateSchema,
    MealPortionSchema,
    PaginatedLogsResponse,
    validate_meal_portion_links,
)
from .security import firebase_auth_backend

# Resolve both sovereign Bearer and Django session at the clinical router's
# own declaration. W01 PG16 HTTP revealed that relying only on the
# add_router() mount did not register HybridBearerAuth on the operation.
router = Router(tags=["logs"])
# Explicit operation-level authorization survives the same Router being mounted
# both at /v1/logs and /v1/diabetes/logs (P3 module registry).
_LOGS_AUTH = [firebase_auth_backend, SessionAuth()]

logger = logging.getLogger(__name__)

# Only fields consumed by the canonical personal-response derivation can make a
# persisted ClinicalObservationState stale when an existing source is replaced.
_CLINICAL_TWIN_SOURCE_FIELDS = frozenset(
    {
        "blood_sugar",
        "logged_at",
        "glycemic_context",
        "meal_type",
        "stressed",
        "exercised",
        "is_sick",
        "sleep_quality",
        "fatigue_level",
        "source",
    }
)


def _changes_clinical_twin_source(log: LogEntry, values: dict) -> bool:
    return any(
        field in _CLINICAL_TWIN_SOURCE_FIELDS and getattr(log, field) != value
        for field, value in values.items()
    )


def _refresh_clinical_twin_after_source_write(patient_id: int) -> None:
    """Refresh derived Clinical Twin state after a successful authoritative write.

    The Journal row remains the source of truth. A derived refresh failure is
    observable but must not make a committed source write look unsuccessful.
    """
    try:
        refresh_personal_response_memory(patient_id=patient_id)
    except Exception:
        logger.exception(
            "Clinical Twin refresh failed after Journal source write for patient=%s",
            patient_id,
        )


@router.get("/logs", response=PaginatedLogsResponse, auth=_LOGS_AUTH)
def list_logs(request, page: int = 1, page_size: int = 50):
    """
    Paginated log list.  Query params: ?page=1&page_size=50.
    page_size is clamped to [1, 200] to prevent runaway queries.
    """
    page_size = max(1, min(page_size, 200))
    page = max(1, page)
    qs = LogEntry.objects.filter(patient=request.user).order_by("-created_at")
    total = qs.count()
    offset = (page - 1) * page_size
    items = list(qs[offset : offset + page_size])
    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.post("/logs", response=LogEntrySchema, auth=_LOGS_AUTH)
def create_log(request, data: LogEntryCreateSchema):
    try:
        # Keep database integrity failures inside a savepoint. Django marks the
        # active transaction as broken after IntegrityError until that savepoint
        # is rolled back, which would otherwise poison callers/test transactions.
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.pk)
            if reading_was_undone(request.user.pk, data.client_uuid):
                raise HttpError(409, "document_reading_undone")
            log = LogEntry.objects.create(patient=request.user, **data.dict())
    except IntegrityError as exc:
        # A uniqueness/check race is a client-visible data conflict, not a 500.
        # Keep the response generic so database constraint names are not leaked.
        raise HttpError(409, "Log entry conflicts with existing data") from exc
    _invalidate_ctx(request.user.id)
    _invalidate_kpis(request.user.id)
    track(
        EVT_LOG_CREATED,
        patient_id=request.user.id,
        props={"log_id": log.id, "meal_type": log.meal_type or ""},
    )
    if log.source != "demo":
        _refresh_clinical_twin_after_source_write(request.user.id)
    return log


# /logs/batch MUST be declared before /logs/{log_id} — Ninja matches routes
# in registration order; the literal "batch" would otherwise be swallowed by
# the {log_id} int pattern as a 405.
@router.post("/logs/batch", response=BatchSyncResponse, auth=_LOGS_AUTH)
def batch_create_logs(request, data: List[LogEntryCreateSchema]):
    synced_uuids = []
    errors = []
    mutated_existing_source = False
    inserted_new_source = False

    with transaction.atomic():
        User.objects.select_for_update().get(pk=request.user.pk)
        for entry_data in data:
            if not entry_data.client_uuid:
                errors.append("Missing client_uuid for one entry")
                continue

            if reading_was_undone(request.user.pk, entry_data.client_uuid):
                errors.append(f"Error syncing {entry_data.client_uuid}: document_reading_undone")
                continue
            existing = LogEntry.objects.filter(client_uuid=entry_data.client_uuid).first()

            try:
                # Each row gets a savepoint so a uniqueness/integrity conflict cannot
                # poison the outer batch transaction and prevent later valid rows.
                with transaction.atomic():
                    if existing is not None:
                        # Batch sync is a full local snapshot. Replaying the same UUID is
                        # idempotent, while an edited local snapshot must update the same
                        # patient's server row rather than being silently treated as a no-op.
                        if existing.patient_id != request.user.id:
                            errors.append("client_uuid is already owned by another patient")
                            continue
                        snapshot = entry_data.dict()
                        snapshot.pop("client_uuid", None)
                        clinical_source_changed = _changes_clinical_twin_source(
                            existing,
                            snapshot,
                        )
                        for field, value in snapshot.items():
                            setattr(existing, field, value)
                        # A user/local snapshot now independently supports this row.
                        existing.document_undo_protected = True
                        existing.save()
                        mutated_existing_source = (
                            mutated_existing_source or clinical_source_changed
                        )
                    else:
                        LogEntry.objects.create(patient=request.user, **entry_data.dict())
                        inserted_new_source = (
                            inserted_new_source or entry_data.source != "demo"
                        )
                        track(
                            EVT_LOG_CREATED,
                            patient_id=request.user.id,
                            props={"client_uuid": str(entry_data.client_uuid)},
                        )
                synced_uuids.append(entry_data.client_uuid)
            except IntegrityError:
                errors.append(f"Error syncing {entry_data.client_uuid}: data conflict")
            except Exception as exc:
                # No raw exception text in the patient-visible batch receipt:
                # drivers/third-party errors may contain private data or secrets.
                logger.error(
                    "Journal batch sync entry failed (exception_type=%s)",
                    type(exc).__name__,
                )
                errors.append(f"Error syncing {entry_data.client_uuid}: internal error")

        if mutated_existing_source:
            # A full-snapshot edit may remove or replace evidence that was already
            # materialized in ClinicalObservationState. Rebuild once for the batch.
            reconcile_personal_response_memory_after_source_erasure(
                patient_id=request.user.id,
            )

    if synced_uuids:
        _invalidate_ctx(request.user.id)
        _invalidate_kpis(request.user.id)
    if inserted_new_source and not mutated_existing_source:
        _refresh_clinical_twin_after_source_write(request.user.id)
    return {"synced_ids": synced_uuids, "errors": errors}


@router.post("/logs/document-undo-status", response=DocumentUndoStatusResponse, auth=_LOGS_AUTH)
def document_undo_status(request, data: DocumentUndoStatusRequest):
    """Check only caller-provided UUIDs, never enumerate another patient's ledger."""
    patient_id = request.user.pk
    with transaction.atomic():
        User.objects.select_for_update().only("pk").get(pk=patient_id)
        undone = set(DocumentUndoReading.objects.filter(
            patient_id=patient_id, client_uuid__in=data.client_uuids,
        ).values_list("client_uuid", flat=True))
    return DocumentUndoStatusResponse(
        patient_id=patient_id,
        checked_ids=data.client_uuids,
        undone_ids=[value for value in data.client_uuids if value in undone],
    )


@router.get("/logs/{log_id}", response=LogEntrySchema, auth=_LOGS_AUTH)
def get_log(request, log_id: int):
    return get_object_or_404(LogEntry, id=log_id, patient=request.user)


def _validate_patch_portion_links(log: LogEntry, data: LogEntryUpdateSchema) -> None:
    if data.meal_items is None and data.meal_portions is None:
        return

    effective_items = data.meal_items if data.meal_items is not None else log.meal_items
    if data.meal_portions is not None:
        effective_portions = data.meal_portions
    else:
        effective_portions = [
            MealPortionSchema.model_validate(portion) for portion in log.meal_portions
        ]

    try:
        validate_meal_portion_links(effective_items or [], effective_portions)
    except ValueError as exc:
        raise HttpError(422, str(exc)) from exc


def _validate_patch_meal_episode(log: LogEntry, data: LogEntryUpdateSchema) -> None:
    relevant = {"meal_episode_id", "glycemic_context", "meal_type"}
    if not (relevant & data.model_fields_set):
        return

    episode_id = (
        data.meal_episode_id
        if "meal_episode_id" in data.model_fields_set
        else log.meal_episode_id
    )
    glycemic_context = (
        data.glycemic_context
        if data.glycemic_context is not None
        else log.glycemic_context
    )
    meal_type = data.meal_type if data.meal_type is not None else log.meal_type
    try:
        log_input.validate_meal_episode_link(
            episode_id,
            glycemic_context=glycemic_context,
            meal_type=meal_type,
        )
    except log_input.LogInputValidationError as exc:
        raise HttpError(422, str(exc)) from exc


@router.patch("/logs/{log_id}", response=LogEntrySchema, auth=_LOGS_AUTH)
def update_log(request, log_id: int, data: LogEntryUpdateSchema):
    """Partial update — only supplied fields are written.  404 on cross-patient access."""
    try:
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.pk)
            log = get_object_or_404(LogEntry.objects.select_for_update(), id=log_id, patient=request.user)
            _validate_patch_portion_links(log, data)
            _validate_patch_meal_episode(log, data)
            updates = data.model_dump(exclude_none=True)
            if "meal_episode_id" in data.model_fields_set:
                # Unlike the older nullable PATCH fields, an episode link must be
                # explicitly clearable so a mistaken association can be removed.
                updates["meal_episode_id"] = data.meal_episode_id
            clinical_source_changed = _changes_clinical_twin_source(log, updates)
            for field, value in updates.items():
                setattr(log, field, value)
            # Preserve a row explicitly edited through the Journal.
            log.document_undo_protected = True
            log.save()
            if clinical_source_changed:
                # A patch may explicitly erase/replace source fields that contributed
                # to a durable observation. Rebuild from surviving authoritative rows.
                reconcile_personal_response_memory_after_source_erasure(
                    patient_id=request.user.id,
                )
    except IntegrityError as exc:
        raise HttpError(409, "Log entry conflicts with existing data") from exc
    _invalidate_ctx(request.user.id)
    _invalidate_kpis(request.user.id)
    return log


@router.delete("/logs/{log_id}", response={204: None, 404: Error}, auth=_LOGS_AUTH)
def delete_log(request, log_id: int):
    with transaction.atomic():
        User.objects.select_for_update().get(pk=request.user.pk)
        log = get_object_or_404(LogEntry.objects.select_for_update(), id=log_id, patient=request.user)
        log.delete()
        reconcile_personal_response_memory_after_source_erasure(
            patient_id=request.user.id,
        )
    _invalidate_ctx(request.user.id)
    _invalidate_kpis(request.user.id)
    return Status(204, None)
