"""Proof-only tests against isolated PostgreSQL, generated accounts and keys."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from django.contrib.auth import get_user_model
from django.db import OperationalError, connection, connections, transaction
from django.utils import timezone

from core.d1_session_proof import (
    SessionProofRefused, begin_session_proof, verify_session_proof,
)
from core.models import BasePatientProfile, D1SessionChallenge, D1VaultInventory
from core.native_auth import revoke_native_tokens

pytestmark = pytest.mark.django_db(transaction=True)
PASSWORD = "synthetic-session-proof-2026!"


@pytest.fixture(autouse=True)
def isolated_pg16():
    assert connection.vendor == "postgresql"
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    assert connection.settings_dict["NAME"] == "test_iamina_phase1_ci"
    connection.ensure_connection()
    assert 160000 <= connection.pg_version < 170000


def account(name):
    user = get_user_model().objects.create_user(username=name, password=PASSWORD)
    BasePatientProfile.objects.create(patient=user)
    return user


@pytest.fixture
def owner():
    return account("session-proof-a")


@pytest.fixture
def key():
    return ec.generate_private_key(ec.SECP256R1())


def public(key):
    return key.public_key().public_bytes(serialization.Encoding.DER,
                                        serialization.PublicFormat.SubjectPublicKeyInfo)


def sign(key, message):
    r, s = decode_dss_signature(key.sign(message, ec.ECDSA(hashes.SHA256())))
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def begin(owner, key):
    return begin_session_proof(owner.pk, PASSWORD, public(key))


def finish(owner, key, challenge):
    return verify_session_proof(owner.pk, challenge["nonce"], sign(key, challenge["message"]))


def test_success_once_no_authority(owner, key):
    challenge = begin(owner, key)
    assert set(challenge) == {"nonce", "message"}
    assert finish(owner, key, challenge) is True
    connection.close()
    assert D1SessionChallenge.objects.get(owner=owner).consumed
    with pytest.raises(SessionProofRefused):
        finish(owner, key, challenge)
    assert not D1VaultInventory.objects.filter(owner=owner).exists()


def test_wrong_password_preserves_existing_challenge(owner, key):
    challenge = begin(owner, key)
    with pytest.raises(SessionProofRefused):
        begin_session_proof(owner.pk, "wrong", public(key))
    assert finish(owner, key, challenge)


@pytest.mark.parametrize("raw", [b"", b"invalid", b"x"*257, None])
def test_bad_public_key_refused(owner, raw):
    with pytest.raises(SessionProofRefused):
        begin_session_proof(owner.pk, PASSWORD, raw)
    assert not D1SessionChallenge.objects.filter(owner=owner).exists()


def test_wrong_curve_refused(owner):
    with pytest.raises(SessionProofRefused):
        begin_session_proof(owner.pk, PASSWORD, public(ec.generate_private_key(ec.SECP384R1())))


def test_wrong_key_and_message_refused(owner, key):
    challenge = begin(owner, key)
    with pytest.raises(SessionProofRefused):
        finish(owner, ec.generate_private_key(ec.SECP256R1()), challenge)
    with pytest.raises(SessionProofRefused):
        verify_session_proof(owner.pk, challenge["nonce"], sign(key, b"wrong"))
    assert finish(owner, key, challenge)


def test_cross_owner_refused(owner, key):
    other = account("session-proof-b")
    a = begin(owner, key)
    b = begin(other, key)
    with pytest.raises(SessionProofRefused):
        finish(other, key, a)
    assert finish(other, key, b)
    assert finish(owner, key, a)


def test_replacement_refuses_prior_challenge(owner, key):
    a = begin(owner, key)
    b = begin(owner, key)
    with pytest.raises(SessionProofRefused):
        finish(owner, key, a)
    assert finish(owner, key, b)


def test_expired_refused(owner, key):
    a = begin(owner, key)
    D1SessionChallenge.objects.filter(owner=owner).update(expires_at=timezone.now()-timedelta(seconds=1))
    with pytest.raises(SessionProofRefused):
        finish(owner, key, a)


def test_logout_version_revocation(owner, key):
    a = begin(owner, key)
    revoke_native_tokens(owner)
    with pytest.raises(SessionProofRefused):
        finish(owner, key, a)
    assert finish(owner, key, begin(owner, key))


@pytest.mark.parametrize("change", ["inactive", "unusable", "firebase", "missing_profile"])
def test_account_changed_refused(owner, key, change):
    a = begin(owner, key)
    if change == "inactive":
        owner.is_active = False
        owner.save(update_fields=["is_active"])
    elif change == "unusable":
        owner.set_unusable_password()
        owner.save(update_fields=["password"])
    elif change == "firebase":
        BasePatientProfile.objects.filter(patient=owner).update(firebase_uid="synthetic-link")
    else:
        BasePatientProfile.objects.filter(patient=owner).delete()
    with pytest.raises(SessionProofRefused):
        finish(owner, key, a)


def test_outer_transaction_refused(owner, key):
    with transaction.atomic(), pytest.raises(SessionProofRefused):
        begin(owner, key)
    assert not D1SessionChallenge.objects.filter(owner=owner).exists()


def test_consume_rollback(owner, key, monkeypatch):
    a = begin(owner, key)
    original = D1SessionChallenge.save

    def fail_after_write(self, *args, **kwargs):
        original(self, *args, **kwargs)
        raise OperationalError("synthetic failure")

    with monkeypatch.context() as m:
        m.setattr(D1SessionChallenge, "save", fail_after_write)
        with pytest.raises(SessionProofRefused):
            finish(owner, key, a)
    assert not D1SessionChallenge.objects.get(owner=owner).consumed
    assert finish(owner, key, a)


def test_concurrent_consumption_one_winner(owner, key):
    a = begin(owner, key)
    signature = sign(key, a["message"])
    start = Barrier(2)

    def worker():
        try:
            start.wait(timeout=5)
            return verify_session_proof(owner.pk, a["nonce"], signature)
        except SessionProofRefused:
            return False
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(worker) for _ in range(2)]
        assert sorted(f.result(timeout=15) for f in results) == [False, True]


def test_erasure_cascades(owner, key):
    begin(owner, key)
    owner_id = owner.pk
    owner.delete()
    assert not D1SessionChallenge.objects.filter(owner_id=owner_id).exists()


@pytest.mark.parametrize("field,temporary", [
    ("password", "temporary-invalid-hash"),
    ("is_active", False),
    ("email", "temporary@example.invalid"),
    ("username", "temporary-synthetic"),
    ("is_staff", True),
    ("is_superuser", True),
])
def test_user_identity_aba_invalidates(owner, key, field, temporary):
    challenge = begin(owner, key)
    original = getattr(owner, field)
    users = get_user_model().objects.filter(pk=owner.pk)
    users.update(**{field: temporary})
    users.update(**{field: original})
    assert not D1SessionChallenge.objects.filter(owner=owner).exists()
    with pytest.raises(SessionProofRefused):
        finish(owner, key, challenge)
    assert finish(owner, key, begin(owner, key))


@pytest.mark.parametrize("field,temporary", [
    ("firebase_uid", "temporary-synthetic-link"),
    ("auth_token_version", 1),
])
def test_profile_identity_aba_invalidates(owner, key, field, temporary):
    challenge = begin(owner, key)
    profiles = BasePatientProfile.objects.filter(patient=owner)
    original = getattr(profiles.get(), field)
    profiles.update(**{field: temporary})
    profiles.update(**{field: original})
    assert not D1SessionChallenge.objects.filter(owner=owner).exists()
    with pytest.raises(SessionProofRefused):
        finish(owner, key, challenge)
    assert finish(owner, key, begin(owner, key))


def test_profile_recreation_invalidates(owner, key):
    challenge = begin(owner, key)
    BasePatientProfile.objects.filter(patient=owner).delete()
    BasePatientProfile.objects.create(patient=owner)
    with pytest.raises(SessionProofRefused):
        finish(owner, key, challenge)
    assert finish(owner, key, begin(owner, key))


def test_identity_change_rollback_preserves_challenge(owner, key):
    challenge = begin(owner, key)
    with transaction.atomic():
        get_user_model().objects.filter(pk=owner.pk).update(is_active=False)
        assert not D1SessionChallenge.objects.filter(owner=owner).exists()
        transaction.set_rollback(True)
    assert finish(owner, key, challenge)


def test_unrelated_updates_do_not_invalidate(owner, key):
    challenge = begin(owner, key)
    get_user_model().objects.filter(pk=owner.pk).update(last_login=timezone.now())
    BasePatientProfile.objects.filter(patient=owner).update(preferred_language="fr")
    get_user_model().objects.filter(pk=owner.pk).update(email=owner.email)
    assert finish(owner, key, challenge)


@pytest.mark.parametrize("model,trigger", [
    (get_user_model(), "core_d1_session_user_changed"),
    (BasePatientProfile, "core_d1_session_profile_changed"),
])
def test_disabled_invalidation_fails_closed(owner, key, model, trigger):
    challenge = begin(owner, key)
    table = connection.ops.quote_name(model._meta.db_table)
    name = connection.ops.quote_name(trigger)
    with connection.cursor() as cursor:
        cursor.execute(f"ALTER TABLE {table} DISABLE TRIGGER {name}")
    try:
        with pytest.raises(SessionProofRefused):
            begin(owner, key)
        with pytest.raises(SessionProofRefused):
            finish(owner, key, challenge)
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f"ALTER TABLE {table} ENABLE TRIGGER {name}")
    assert finish(owner, key, challenge)


def test_identity_invalidation_migration_roundtrip(owner, key):
    """Exercise real PG16 DDL both ways; never infer recovery from rollback code."""
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.recorder import MigrationRecorder

    from diabetes.models.entry import LogEntry

    previous = ("core", "0023_d1_session_challenge")
    current = ("core", "0024_d1_session_identity_invalidation")
    assert current in MigrationRecorder(connection).applied_migrations()

    def move(target, backwards):
        executor = MigrationExecutor(connection)
        plan = executor.migration_plan([target])
        assert [(m.app_label, m.name, reverse) for m, reverse in plan] == [
            (*current, backwards)
        ]
        executor.migrate([target], plan=plan)
        assert (current in MigrationRecorder(connection).applied_migrations()) == (
            not backwards
        )

    def trigger_state():
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT tgname, tgenabled FROM pg_catalog.pg_trigger
                 WHERE NOT tgisinternal AND (
                    (tgrelid = pg_catalog.to_regclass(%s)
                     AND tgname = 'core_d1_session_user_changed') OR
                    (tgrelid = pg_catalog.to_regclass(%s)
                     AND tgname = 'core_d1_session_profile_changed'))
                 ORDER BY tgname
            """, [get_user_model()._meta.db_table, BasePatientProfile._meta.db_table])
            return cursor.fetchall()

    enabled = [
        ("core_d1_session_profile_changed", "O"),
        ("core_d1_session_user_changed", "O"),
    ]
    other = account("migration-roundtrip-b")
    ids = [owner.pk, other.pk]
    for user, state, glucose in [(owner, "legacy", 123), (other, "held", 145)]:
        D1VaultInventory.objects.create(owner=user, state=state)
        LogEntry.objects.create(patient=user, blood_sugar=glucose, source="demo")

    def snapshot():
        return (
            list(get_user_model().objects.filter(pk__in=ids).order_by("pk").values()),
            list(BasePatientProfile.objects.filter(patient_id__in=ids).order_by("pk").values()),
            list(D1VaultInventory.objects.filter(owner_id__in=ids).order_by("pk").values()),
            list(LogEntry.objects.filter(patient_id__in=ids).order_by("pk").values()),
        )

    baseline = snapshot()
    old_a = begin(owner, key)
    old_b = begin(other, key)
    assert finish(other, key, old_b)
    legacy_rows = list(D1SessionChallenge.objects.filter(owner_id__in=ids).values(
        "owner_id", "nonce", "public_key", "auth_version", "expires_at", "consumed",
    ))
    assert len(legacy_rows) == 2
    assert trigger_state() == enabled

    try:
        move(previous, backwards=True)
        assert trigger_state() == []
        assert not D1SessionChallenge.objects.exists()
        assert snapshot() == baseline

        # Simulate pending and consumed rows written before 0024. Their bytes
        # are synthetic and the current service must refuse on the old schema.
        for row in legacy_rows:
            row["public_key"] = bytes(row["public_key"])
            D1SessionChallenge.objects.create(**row)
        assert D1SessionChallenge.objects.count() == 2
        with pytest.raises(SessionProofRefused):
            begin(owner, key)
        with pytest.raises(SessionProofRefused):
            finish(owner, key, old_a)

        move(current, backwards=False)
        assert trigger_state() == enabled
        assert not D1SessionChallenge.objects.exists()
        assert snapshot() == baseline
        with pytest.raises(SessionProofRefused):
            finish(owner, key, old_a)
        fresh_a = begin(owner, key)
        assert finish(other, key, begin(other, key))

        move(previous, backwards=True)
        assert trigger_state() == []
        assert not D1SessionChallenge.objects.exists()
        assert snapshot() == baseline
        with pytest.raises(SessionProofRefused):
            begin(other, key)

        move(current, backwards=False)
        assert trigger_state() == enabled
        assert not D1SessionChallenge.objects.exists()
        assert snapshot() == baseline
        with pytest.raises(SessionProofRefused):
            finish(owner, key, fresh_a)
        assert finish(owner, key, begin(owner, key))
        assert finish(other, key, begin(other, key))
        assert snapshot() == baseline
    finally:
        # Restore the suite's original schema even when an assertion fails.
        if current not in MigrationRecorder(connection).applied_migrations():
            move(current, backwards=False)

