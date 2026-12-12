"""PG16 inventory proof with generated identities, never live patients."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, OperationalError, connection, connections, transaction

from core.d1_vault_inventory import InventoryRefused, record_negative_observation
from core.models import D1VaultInventory

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def isolated_pg16():
    assert connection.vendor == "postgresql"
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    assert connection.settings_dict["NAME"] == "test_iamina_phase1_ci"
    connection.ensure_connection()
    assert 160000 <= connection.pg_version < 170000


@pytest.fixture
def owner():
    return get_user_model().objects.create_user(username="d1-negative-fixture")


def test_new_or_existing_account_is_not_inventoried_automatically(owner):
    assert not D1VaultInventory.objects.filter(owner=owner).exists()


def test_default_is_unknown(owner):
    row = D1VaultInventory.objects.create(owner=owner)
    row.refresh_from_db()
    assert row.state == "unknown"


@pytest.mark.parametrize("state", ["fresh", "reserved", "redeemed", "existing", "", "UNKNOWN"])
def test_positive_or_invalid_state_rejected_by_db(owner, state):
    with pytest.raises(IntegrityError), transaction.atomic():
        D1VaultInventory.objects.create(owner=owner, state=state)
    assert not D1VaultInventory.objects.filter(owner=owner).exists()


@pytest.mark.parametrize("state", ["fresh", "reserved", "redeemed", None, True, ""])
def test_writer_rejects_invalid_state(owner, state):
    with pytest.raises(InventoryRefused):
        record_negative_observation(owner.pk, state)
    assert not D1VaultInventory.objects.filter(owner=owner).exists()


@pytest.mark.parametrize("owner_id", [0, -1, True, "1", None])
def test_invalid_owner_refused(owner_id):
    with pytest.raises(InventoryRefused):
        record_negative_observation(owner_id, "held")


def test_missing_owner_refused():
    with pytest.raises(InventoryRefused):
        record_negative_observation(2147483647, "held")


def test_monotone_and_durable(owner):
    assert record_negative_observation(owner.pk, "unknown") == "unknown"
    assert record_negative_observation(owner.pk, "legacy") == "legacy"
    assert record_negative_observation(owner.pk, "unknown") == "legacy"
    assert record_negative_observation(owner.pk, "held") == "held"
    assert record_negative_observation(owner.pk, "legacy") == "held"
    connection.close()
    assert D1VaultInventory.objects.get(owner=owner).state == "held"


def test_unique_owner(owner):
    D1VaultInventory.objects.create(owner=owner)
    with pytest.raises(IntegrityError), transaction.atomic():
        D1VaultInventory.objects.create(owner=owner, state="held")


def test_account_erasure_cascades_without_creating_authority(owner):
    record_negative_observation(owner.pk, "held")
    owner_id = owner.pk
    owner.delete()
    assert not D1VaultInventory.objects.filter(owner_id=owner_id).exists()


def test_outer_transaction_refused(owner):
    with transaction.atomic():
        with pytest.raises(InventoryRefused):
            record_negative_observation(owner.pk, "held")
    assert not D1VaultInventory.objects.filter(owner=owner).exists()


def test_write_failure_rolls_back(owner, monkeypatch):
    record_negative_observation(owner.pk, "legacy")
    original = D1VaultInventory.save

    def fail_after_write(self, *args, **kwargs):
        original(self, *args, **kwargs)
        raise OperationalError("synthetic failure")

    monkeypatch.setattr(D1VaultInventory, "save", fail_after_write)
    with pytest.raises(InventoryRefused):
        record_negative_observation(owner.pk, "held")
    assert D1VaultInventory.objects.get(owner=owner).state == "legacy"


def test_concurrent_first_observations_never_downgrade(owner):
    start = Barrier(2)

    def worker(state):
        try:
            start.wait(timeout=5)
            return record_negative_observation(owner.pk, state)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker, state) for state in ("held", "legacy")]
        results = [future.result(timeout=15) for future in futures]
    assert set(results) <= {"held", "legacy"}
    assert D1VaultInventory.objects.filter(owner=owner).count() == 1
    assert D1VaultInventory.objects.get(owner=owner).state == "held"
