"""
Document Pulper — Store layer (Phase 12).

Persists validated structured facts and bounded provenance. Full extracted raw text
is transient review data and is not persisted for new imports.

Idempotency:
  - patient-scoped source SHA-256 reuses the same LabReport on re-import;
  - all diabetes import paths share one deterministic reading identity;
  - semantic lookup catches legacy rows created by older UUID schemes.

Never raises — returns a StoreResult with counts and safe errors.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.db.models import F

from diabetes.models import DocumentReadingLink, LabReport, LogEntry
from diabetes.models.lab_report import DocumentUndoReceipt
from .undo import reading_was_undone
from diabetes.services.import_identity import (
    normalize_import_glucose,
    make_import_client_uuid,
    normalize_import_timestamp,
)

from .extractors.spreadsheet import csv_commit_blocker
from .extractors.pdf_evidence import pdf_commit_blocker
from .extractors.reported_statistics import is_reported_statistics_output, statistics_snapshot
from .neutral_adapter import provenance_snapshot
from .schema import PulperOutput

logger = logging.getLogger(__name__)
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass
class StoreResult:
    lab_report_id: Optional[int] = None
    glucose_readings_saved: int = 0
    glucose_duplicates: int = 0
    errors: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and self.lab_report_id is not None


def persist(output: PulperOutput, patient: User, import_batch_id: str, *, reported_statistics_review_sha256: str | None = None) -> StoreResult:
    """Persist PulperOutput to database. Always returns StoreResult, never raises."""
    result = StoreResult()
    try:
        blocker = csv_commit_blocker(output) or pdf_commit_blocker(output)
        if blocker:
            result.errors.append(blocker)
            return result
        if output.errors:
            result.errors.append("document_review_required")
            return result
        if is_reported_statistics_output(output):
            expected_review = statistics_snapshot(output.reported_statistics)["review_sha256"]
            if reported_statistics_review_sha256 != expected_review:
                return StoreResult(errors=["reported_statistics_review_required"])
        with transaction.atomic():
            User.objects.select_for_update().get(pk=patient.pk)
            _persist(output, patient, import_batch_id, result)
            if result.errors:
                transaction.set_rollback(True)
    except ValueError as exc:
        if str(exc) == "source_sha256 invalide":
            result.errors.append("source_sha256 invalide")
        else:
            logger.error(
                "pulper.store.persist unexpected failure error_class=%s",
                type(exc).__name__,
            )
            result.errors.append("Erreur de sauvegarde du document.")
    except Exception as exc:
        logger.error(
            "pulper.store.persist unexpected failure error_class=%s",
            type(exc).__name__,
        )
        result.errors.append("Erreur de sauvegarde du document.")
    if result.errors:
        # Counts and report IDs must not describe rolled-back writes.
        return StoreResult(errors=list(result.errors))
    return result


def _persist(
    output: PulperOutput,
    patient: User,
    import_batch_id: str,
    result: StoreResult,
) -> None:
    lv = output.lab_values
    source_sha256 = _normalize_source_sha256(output.source_sha256)
    if source_sha256 and DocumentUndoReceipt.objects.filter(
            patient=patient, source_sha256=source_sha256).exists():
        result.errors.append("document_source_undone")
        return
    report_defaults = {
        "document_type": output.document_type,
        "source_format": output.source_format,
        "report_date": _parse_date(lv.report_date),
        "hba1c_pct": lv.hba1c_pct,
        "fasting_glucose_mgdl": lv.fasting_glucose_mgdl,
        "total_cholesterol_mgdl": lv.total_cholesterol_mgdl,
        "hdl_mgdl": lv.hdl_mgdl,
        "ldl_mgdl": lv.ldl_mgdl,
        "triglycerides_mgdl": lv.triglycerides_mgdl,
        "creatinine_umol": lv.creatinine_umol,
        "confidence": output.confidence,
        "clinical_notes": output.clinical_notes,
        # Full extracted text remains in the one-hour review cache only.
        "raw_text": "",
        "extraction_provenance": provenance_snapshot(output),
        "import_batch_id": import_batch_id,
    }

    if source_sha256:
        report, _created = LabReport.objects.get_or_create(
            patient=patient,
            source_sha256=source_sha256,
            defaults=report_defaults,
        )
    else:
        report = LabReport.objects.create(
            patient=patient,
            source_sha256=None,
            **report_defaults,
        )
    # Same source bytes must not silently acquire a second interpretation
    # (e.g. different source time zone or date order). The original report
    # retains its first reviewed provenance. Fail before writing any readings.
    if (source_sha256 and not _created and output.source_format in ("csv", "excel")
            and (report.document_type != output.document_type
                 or report.source_format != output.source_format
                 or report.extraction_provenance != report_defaults["extraction_provenance"])):
        result.errors.append("spreadsheet_existing_interpretation_conflict")
        return
    if is_reported_statistics_output(output) and (report.document_type != output.document_type
            or report.extraction_provenance.get("reported_statistics") != report_defaults["extraction_provenance"]["reported_statistics"]):
        result.errors.append("reported_statistics_existing_conflict")
        return
    result.lab_report_id = report.pk

    for reading in output.glucose_readings:
        ts = _parse_timestamp(reading.timestamp)
        if ts is None:
            result.errors.append(
                "Lecture glycémique sans timestamp explicite — non sauvegardée."
            )
            continue

        canonical_ts = normalize_import_timestamp(ts)
        client_uuid = make_import_client_uuid(patient.pk, canonical_ts, reading.value_mgdl)
        if reading_was_undone(patient.pk, client_uuid):
            result.errors.append("document_reading_undone")
            return
        matches = _matching_imports(patient, canonical_ts, reading.value_mgdl)
        if len(matches) > 1:
            result.errors.append("document_reading_identity_ambiguous")
            return
        if matches:
            _link_reading(report, matches[0], created=False)
            result.glucose_duplicates += 1
            continue

        try:
            # A savepoint isolates a concurrent unique-constraint collision.
            with transaction.atomic():
                entry = LogEntry.objects.create(
                    patient=patient,
                    logged_at=canonical_ts,
                    blood_sugar=reading.value_mgdl,
                    client_uuid=client_uuid,
                    source="import",
                    meal_type=reading.context or "",
                    document_undo_protected=not (
                        source_sha256 and output.source_format in ("csv", "excel")
                    ),
                )
        except IntegrityError:
            matches = _matching_imports(patient, canonical_ts, reading.value_mgdl)
            if len(matches) != 1:
                raise
            _link_reading(report, matches[0], created=False)
            result.glucose_duplicates += 1
        except Exception as exc:
            logger.warning(
                "pulper.store reading write failed error_class=%s",
                type(exc).__name__,
            )
            result.errors.append("Lecture glycémique ignorée lors de la sauvegarde.")
        else:
            _link_reading(report, entry, created=True)
            result.glucose_readings_saved += 1

    if result.glucose_readings_saved:
        LabReport.objects.filter(pk=report.pk).update(
            glucose_readings_imported=F("glucose_readings_imported")
            + result.glucose_readings_saved
        )


def _matching_imports(patient, timestamp, glucose):
    """Resolve existing imported rows without ever matching manual/CGM entries."""
    return list(LogEntry.objects.select_for_update().filter(
        patient=patient, source="import", logged_at=timestamp,
        blood_sugar=normalize_import_glucose(glucose),
    ).order_by("pk")[:2])


def _link_reading(report, entry, *, created):
    if report.patient_id != entry.patient_id or entry.source != "import":
        raise ValueError("document_reading_scope_invalid")
    DocumentReadingLink.objects.get_or_create(
        report=report, reading=entry, defaults={"created_by_report": created},
    )


def _make_uuid(
    patient_id: int,
    ts: datetime,
    glucose: float,
    batch: str | None = None,
) -> str:
    """Backward-compatible helper; batch no longer participates in identity."""
    return make_import_client_uuid(patient_id, ts, glucose)


def _normalize_source_sha256(value: str | None) -> str:
    if not value:
        return ""
    normalized = str(value).strip().lower()
    if not _SHA256_RE.fullmatch(normalized):
        raise ValueError("source_sha256 invalide")
    return normalized


def _parse_timestamp(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None

    candidate = str(ts).strip()
    if "T" not in candidate and " " not in candidate:
        return None

    try:
        return datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError:
        return None


def _parse_date(d: Optional[str]):
    if not d:
        return None
    try:
        return datetime.strptime(d[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
