"""Defensive unit contract for journal batch receipts; no DB or HTTP."""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID

from django.db import IntegrityError

from diabetes.api.v1 import logs


U1 = UUID("00000000-0000-4000-8000-000000000001")
U2 = UUID("00000000-0000-4000-8000-000000000002")


def _entry(uid, description="draft"):
    return SimpleNamespace(
        client_uuid=uid,
        source="demo",
        dict=Mock(return_value={
            "client_uuid": uid, "source": "demo", "meal_description": description,
        }),
    )


def _run(entries, manager):
    request = SimpleNamespace(user=SimpleNamespace(id=17))
    with (
        patch.object(logs, "LogEntry", SimpleNamespace(objects=manager)),
        patch.object(logs.transaction, "atomic", side_effect=nullcontext),
        patch.object(logs, "_lock_patient_for_derivation"),
        patch.object(logs, "track") as track,
        patch.object(logs, "_invalidate_ctx"),
        patch.object(logs, "_invalidate_kpis"),
        patch.object(logs, "_refresh_clinical_twin_after_source_write"),
        patch.object(logs, "reconcile_personal_response_memory_after_source_erasure"),
    ):
        receipt = logs.batch_create_logs(request, entries)
    return request.user, receipt, track


def test_new_entry_lookup_and_create_are_owner_scoped():
    manager = Mock()
    manager.filter.return_value.first.return_value = None
    entry = _entry(U1)
    owner, receipt, _ = _run([entry], manager)
    manager.filter.assert_called_once_with(patient=owner, client_uuid=U1)
    manager.create.assert_called_once_with(patient=owner, **entry.dict())
    assert receipt == {"synced_ids": [U1], "errors": []}


def test_replay_updates_only_existing_owner_row_and_preserves_uuid():
    manager = Mock()
    row = SimpleNamespace(patient_id=17, client_uuid=U1, source="demo", save=Mock())
    manager.filter.return_value.first.return_value = row
    owner, receipt, _ = _run([_entry(U1, "edited")], manager)
    manager.filter.assert_called_once_with(patient=owner, client_uuid=U1)
    manager.create.assert_not_called()
    row.save.assert_called_once_with()
    assert row.client_uuid == U1
    assert row.meal_description == "edited"
    assert receipt == {"synced_ids": [U1], "errors": []}


def test_constraint_conflict_is_neutral_and_other_valid_item_is_acknowledged():
    manager = Mock()
    manager.filter.return_value.first.return_value = None
    manager.create.side_effect = [IntegrityError("synthetic private detail"), Mock()]
    _, receipt, track = _run([_entry(U1), _entry(U2)], manager)
    assert receipt == {"synced_ids": [U2], "errors": [f"Error syncing {U1}: data conflict"]}
    assert manager.create.call_count == 2
    assert track.call_count == 1


def test_unexpected_owner_result_fails_closed_with_same_neutral_conflict():
    # Deliberately inconsistent fake repository result, not an actual DB query.
    manager = Mock()
    row = SimpleNamespace(patient_id=999, source="demo", save=Mock())
    manager.filter.return_value.first.return_value = row
    _, receipt, track = _run([_entry(U1)], manager)
    assert receipt == {"synced_ids": [], "errors": [f"Error syncing {U1}: data conflict"]}
    manager.create.assert_not_called()
    row.save.assert_not_called()
    track.assert_not_called()


def test_missing_uuid_never_queries_or_writes():
    manager = Mock()
    _, receipt, track = _run([_entry(None)], manager)
    assert receipt == {"synced_ids": [], "errors": ["Missing client_uuid for one entry"]}
    manager.filter.assert_not_called()
    manager.create.assert_not_called()
    track.assert_not_called()


def test_unexpected_write_error_does_not_ack_or_expose_internal_detail():
    manager = Mock()
    manager.filter.return_value.first.return_value = None
    manager.create.side_effect = RuntimeError("synthetic private detail")
    _, receipt, track = _run([_entry(U1)], manager)
    assert receipt == {"synced_ids": [], "errors": [f"Error syncing {U1}: internal error"]}
    track.assert_not_called()
