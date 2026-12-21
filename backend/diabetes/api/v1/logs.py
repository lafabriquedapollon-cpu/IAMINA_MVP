"""
LogEntry CRUD under /api/v1/logs — patient-scoped reads and writes.
"""

import logging
from typing import List

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from ninja import Router, Status
from ninja.errors import HttpError

from amina.vercel_session_auth import SessionAuth
from core.observability import EVT_LOG_CREATED, track
from diabetes.contracts import log_entry as log_input
from diabetes.models import LogEntry
from diabetes.services.clinical.observation_erasure import (
    reconcile_personal_response_memory_after_source_erasure,
)
from diabetes.services.clinical.observation_memory import (
    _lock_patient_for_derivation, refresh_personal_response_memory,
)
from diabetes.services.session_cache import invalidate as _invalidate_ctx

from .kpis import invalidate_kpi_cache as _invalidate_kpis
from .schemas import (
    BatchSyncResponse,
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


def _list_patient_logs(patient_id, page: int = 1, page_size: int = 50, *, using=None):
    """Existing patient-scoped pagination; alias is an internal argument only."""
    page_size = max(1, min(page_size, 200))
    page = max(1, page)
    qs = LogEntry.objects.using(using).filter(patient_id=patient_id).order_by("-created_at")
    total = qs.count()
    offset = (page - 1) * page_size
    items = list(qs[offset : offset + page_size])
    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.get("/logs", response=PaginatedLogsResponse, auth=_LOGS_AUTH)
def list_logs(request, page: int = 1, page_size: int = 50):
    """Paginated log list. Page size is clamped to [1, 200]."""
    return _list_patient_logs(request.user.pk, page, page_size)


def _create_patient_log(patient_id, data, *, using=None):
    """Caller owns the transaction; serialize source writes with derivation."""
    _lock_patient_for_derivation(patient_id, using=using)
    return LogEntry.objects.using(using).create(patient_id=patient_id, **data.dict())


@router.post("/logs", response=LogEntrySchema, auth=_LOGS_AUTH)
def create_log(request, data: LogEntryCreateSchema):
    try:
        # Keep database integrity failures inside a savepoint. Django marks the
        # active transaction as broken after IntegrityError until that savepoint
        # is rolled back, which would otherwise poison callers/test transactions.
        with transaction.atomic():
            log = _create_patient_log(request.user.id, data)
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


def _persist_journal_snapshot(patient, entry_data, *, using=None):
    """Persist the existing full UUID snapshot in the caller's transaction."""
    if not entry_data.client_uuid:
        raise ValueError("Missing client_uuid")
    # Preserve the ordinary product manager/authenticated-user path exactly.
    if using is None:
        qs, patient_id, owner = LogEntry.objects, patient.id, {"patient": patient}
    else:
        qs, patient_id, owner = LogEntry.objects.using(using), patient, {"patient_id": patient}
    existing = qs.filter(**owner, client_uuid=entry_data.client_uuid).first()
    if existing is None:
        qs.create(**owner, **entry_data.dict())
        return True, False
    if existing.patient_id != patient_id:
        raise IntegrityError("Journal owner conflict")
    snapshot = entry_data.dict()
    snapshot.pop("client_uuid", None)
    changed = _changes_clinical_twin_source(existing, snapshot)
    for field, value in snapshot.items():
        setattr(existing, field, value)
    if using is None:
        existing.save()
    else:
        existing.save(using=using)
    return False, changed


def _serialized_journal_snapshot(patient, entry_data, *, using=None):
    patient_id = patient.id if using is None else patient
    _lock_patient_for_derivation(patient_id, using=using)
    return _persist_journal_snapshot(patient, entry_data, using=using)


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
        for entry_data in data:
            if not entry_data.client_uuid:
                errors.append("Missing client_uuid for one entry")
                continue

            # Resolve only within the authenticated owner's journal. The existing
            # global uniqueness constraint still refuses an unavailable UUID.
            conflict_message = f"Error syncing {entry_data.client_uuid}: data conflict"
            try:
                # A row-level savepoint preserves other valid rows on conflicts.
                with transaction.atomic():
                    inserted, changed = _serialized_journal_snapshot(request.user, entry_data)
                    mutated_existing_source = mutated_existing_source or changed
                    if inserted:
                        inserted_new_source = inserted_new_source or entry_data.source != "demo"
                        track(
                            EVT_LOG_CREATED,
                            patient_id=request.user.id,
                            props={"client_uuid": str(entry_data.client_uuid)},
                        )
                synced_uuids.append(entry_data.client_uuid)
            except IntegrityError:
                errors.append(conflict_message)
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


def _get_patient_log(patient_id, log_id: int, *, using=None):
    return get_object_or_404(LogEntry.objects.using(using), id=log_id, patient_id=patient_id)


@router.get("/logs/{log_id}", response=LogEntrySchema, auth=_LOGS_AUTH)
def get_log(request, log_id: int):
    return _get_patient_log(request.user.pk, log_id)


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


def _patch_patient_log(patient_id, log_id, data, *, using=None):
    _lock_patient_for_derivation(patient_id, using=using)
    log = _get_patient_log(patient_id, log_id, using=using)
    _validate_patch_portion_links(log, data)
    _validate_patch_meal_episode(log, data)
    updates = data.model_dump(exclude_none=True)
    if "meal_episode_id" in data.model_fields_set:
        updates["meal_episode_id"] = data.meal_episode_id
    clinical_source_changed = _changes_clinical_twin_source(log, updates)
    for field, value in updates.items():
        setattr(log, field, value)
    log.save(using=using)
    if clinical_source_changed:
        reconcile_personal_response_memory_after_source_erasure(patient_id=patient_id, using=using)
    return log


@router.patch("/logs/{log_id}", response=LogEntrySchema, auth=_LOGS_AUTH)
def update_log(request, log_id: int, data: LogEntryUpdateSchema):
    """Partial update — only supplied fields are written. 404 on cross-patient access."""
    try:
        with transaction.atomic():
            log = _patch_patient_log(request.user.id, log_id, data)
    except IntegrityError as exc:
        raise HttpError(409, "Log entry conflicts with existing data") from exc
    _invalidate_ctx(request.user.id)
    _invalidate_kpis(request.user.id)
    return log


def _delete_patient_log(patient_id, log_id, *, using=None):
    _lock_patient_for_derivation(patient_id, using=using)
    log = _get_patient_log(patient_id, log_id, using=using)
    log.delete(using=using)
    reconcile_personal_response_memory_after_source_erasure(patient_id=patient_id, using=using)


@router.delete("/logs/{log_id}", response={204: None, 404: Error}, auth=_LOGS_AUTH)
def delete_log(request, log_id: int):
    with transaction.atomic():
        _delete_patient_log(request.user.id, log_id)
    _invalidate_ctx(request.user.id)
    _invalidate_kpis(request.user.id)
    return Status(204, None)
