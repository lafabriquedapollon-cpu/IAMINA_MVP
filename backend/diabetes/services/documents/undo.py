"""Conservative transactional undo of reviewed spreadsheet imports."""
import re

from django.contrib.auth.models import User
from django.db import transaction

from diabetes.models import DocumentReadingLink, LabReport, LogEntry
from diabetes.models.lab_report import DocumentUndoReading, DocumentUndoReceipt


class UndoUnavailable(Exception):
    pass


def reading_was_undone(patient_id, client_uuid):
    return bool(client_uuid and DocumentUndoReading.objects.filter(
        patient_id=patient_id, client_uuid=client_uuid,
    ).exists())


def _invalidate_after_commit(patient_id):
    from diabetes.api.v1.kpis import invalidate_kpi_cache
    from diabetes.services.session_cache import invalidate
    invalidate(patient_id)
    invalidate_kpi_cache(patient_id)


def _reconcile(patient_id):
    from diabetes.services.clinical.observation_erasure import (
        reconcile_personal_response_memory_after_source_erasure,
    )
    reconcile_personal_response_memory_after_source_erasure(patient_id=patient_id)


@transaction.atomic
def undo_document(*, patient_id, report_id):
    """Return the same receipt on retry. Unsupported historical sources fail closed."""
    User.objects.select_for_update().get(pk=patient_id)
    receipt = DocumentUndoReceipt.objects.filter(
        patient_id=patient_id, report_id=report_id,
    ).first()
    if receipt is not None:
        return receipt
    report = LabReport.objects.select_for_update().filter(
        pk=report_id, patient_id=patient_id,
    ).first()
    if report is None:
        return None
    if (report.source_format not in ("csv", "excel")
            or not re.fullmatch(r"[0-9a-f]{64}", report.source_sha256 or "")):
        raise UndoUnavailable("document_undo_not_supported")

    reading_ids = list(DocumentReadingLink.objects.filter(report=report)
                       .order_by("reading_id").values_list("reading_id", flat=True))
    if report.glucose_readings_imported and not reading_ids:
        raise UndoUnavailable("document_undo_provenance_missing")
    readings = list(LogEntry.objects.select_for_update().filter(pk__in=reading_ids)
                    .order_by("pk"))
    if (len(readings) != len(reading_ids)
            or any(row.patient_id != patient_id for row in readings)
            or DocumentReadingLink.objects.filter(reading_id__in=reading_ids)
               .exclude(report__patient_id=patient_id).exists()):
        raise UndoUnavailable("document_undo_scope_invalid")

    # A link is evidence of support, not ownership. Keep independent sources,
    # historical rows, and rows still supported by another reviewed document.
    remove = []
    for row in readings:
        if (row.source == "import" and not row.document_undo_protected
                and row.client_uuid is not None
                and not DocumentReadingLink.objects.filter(reading=row)
                    .exclude(report=report).exists()):
            remove.append(row)
    receipt = DocumentUndoReceipt.objects.create(
        patient_id=patient_id, report_id=report.pk,
        source_sha256=report.source_sha256,
        removed_readings=len(remove), retained_readings=len(readings)-len(remove),
    )
    for row in remove:
        DocumentUndoReading.objects.get_or_create(
            patient_id=patient_id, client_uuid=row.client_uuid,
        )
        row.delete()
    report.delete()
    if remove:
        _reconcile(patient_id)
    transaction.on_commit(lambda: _invalidate_after_commit(patient_id), robust=True)
    return receipt
