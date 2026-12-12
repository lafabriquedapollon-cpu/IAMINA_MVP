"""Internal negative observations only; not an HTTP or provisioning port.

Missing inventory does not prove freshness. No state in this schema permits
provisioning. This module is deliberately not called by registration, login,
or the candidate authority. A future positive authority needs a separate
reviewed contract and schema change, not a state inserted by this writer.
"""
from django.contrib.auth import get_user_model
from django.db import DatabaseError, connection, transaction

from core.models import D1VaultInventory

_RANK = {"unknown": 0, "legacy": 1, "held": 2}


class InventoryRefused(Exception):
    pass


def _record_negative_locked(owner_id: int, state: str) -> str:
    """Internal shared mutation; caller must hold the owner row lock."""
    if not connection.in_atomic_block or state not in _RANK:
        raise InventoryRefused("D1_INVENTORY_REFUSED")
    row, _ = D1VaultInventory.objects.select_for_update().get_or_create(
        owner_id=owner_id, defaults={"state": state},
    )
    if row.state not in _RANK:
        raise InventoryRefused("D1_INVENTORY_REFUSED")
    if _RANK[state] > _RANK[row.state]:
        row.state = state
        row.save(update_fields=["state", "updated_at"])
    return row.state


def record_negative_observation(owner_id: int, state: str) -> str:
    """Record an internal observation, never downgrade it; return after commit."""
    if (type(owner_id) is not int or owner_id <= 0
            or type(state) is not str or state not in _RANK):
        raise InventoryRefused("D1_INVENTORY_REFUSED")
    if (connection.vendor != "postgresql" or connection.in_atomic_block
            or not connection.get_autocommit()):
        raise InventoryRefused("D1_INVENTORY_REFUSED")
    user_model = get_user_model()
    try:
        with transaction.atomic(durable=True):
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL synchronous_commit = on")
                cursor.execute("SET LOCAL lock_timeout = '2s'")
                cursor.execute("SET LOCAL statement_timeout = '4s'")
            # Serialize creation even when the inventory row is absent.
            user_model.objects.select_for_update().only("pk").get(pk=owner_id)
            result = _record_negative_locked(owner_id, state)
        return result
    except (DatabaseError, user_model.DoesNotExist):
        raise InventoryRefused("D1_INVENTORY_REFUSED") from None
