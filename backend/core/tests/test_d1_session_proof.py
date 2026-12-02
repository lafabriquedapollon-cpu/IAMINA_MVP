"""Proof-only tests against isolated PostgreSQL, generated accounts and keys."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from django.contrib.auth import get_user_model
from django.db import IntegrityError, OperationalError, connection, connections, transaction
from django.utils import timezone

from core.d1_session_proof import (
    SessionProofRefused, begin_session_proof, verify_session_proof,
    begin_vault_hold, execute_vault_hold,
    begin_native_session_proof, verify_native_session_proof,
    begin_native_vault_hold, execute_native_vault_hold,
)
from core.models import BasePatientProfile, D1SessionChallenge, D1VaultInventory
from core.native_auth import issue_native_token, revoke_native_tokens, verify_native_token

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
    scoped = ("core", "0025_d1_session_operation_scope")
    bound = ("core", "0026_d1_native_session_binding")
    registered = ("core", "0027_d1_webauthn_identity")
    birth = ("core", "0028_d1_account_birth")
    provision = ("core", "0029_d1_provision_operation")
    assert provision in MigrationRecorder(connection).applied_migrations()

    def move(target, changed, backwards):
        executor = MigrationExecutor(connection)
        plan = executor.migration_plan([target])
        assert [(m.app_label, m.name, reverse) for m, reverse in plan] == [
            (*changed, backwards)
        ]
        executor.migrate([target], plan=plan)
        assert (changed in MigrationRecorder(connection).applied_migrations()) == (
            not backwards
        )
        return executor.loader.project_state([target]).apps.get_model("core", "D1SessionChallenge")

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

    def seed_legacy(model):
        for row in legacy_rows:
            model.objects.create(**{**row, "public_key": bytes(row["public_key"])})

    try:
        at_28 = move(birth, provision, backwards=True)
        assert at_28.objects.count() == 2
        assert snapshot() == baseline
        at_27 = move(registered, birth, backwards=True)
        assert at_27.objects.count() == 2
        assert snapshot() == baseline
        at_26 = move(bound, registered, backwards=True)
        assert at_26.objects.count() == 2
        assert snapshot() == baseline
        at_25 = move(scoped, bound, backwards=True)
        assert not at_25.objects.exists()
        assert trigger_state() == enabled
        assert snapshot() == baseline
        seed_legacy(at_25)
        at_24 = move(current, scoped, backwards=True)
        assert trigger_state() == enabled
        assert not at_24.objects.exists()
        assert snapshot() == baseline
        seed_legacy(at_24)

        at_23 = move(previous, current, backwards=True)
        assert trigger_state() == []
        assert not at_23.objects.exists()
        assert snapshot() == baseline
        seed_legacy(at_23)
        assert at_23.objects.count() == 2
        with pytest.raises(SessionProofRefused):
            begin(owner, key)
        with pytest.raises(SessionProofRefused):
            finish(owner, key, old_a)

        at_24 = move(current, current, backwards=False)
        assert trigger_state() == enabled
        assert not at_24.objects.exists()
        assert snapshot() == baseline
        seed_legacy(at_24)
        get_user_model().objects.filter(pk=owner.pk).update(is_active=False)
        assert not at_24.objects.filter(owner_id=owner.pk).exists()
        assert at_24.objects.filter(owner_id=other.pk).exists()
        get_user_model().objects.filter(pk=owner.pk).update(is_active=True)
        assert snapshot() == baseline
        with pytest.raises(SessionProofRefused):
            begin(owner, key)

        at_25 = move(scoped, scoped, backwards=False)
        assert trigger_state() == enabled
        assert not at_25.objects.exists()
        assert snapshot() == baseline
        with pytest.raises(SessionProofRefused):
            finish(owner, key, old_a)
        seed_legacy(at_25)
        at_26 = move(bound, bound, backwards=False)
        assert not at_26.objects.exists()
        assert snapshot() == baseline
        fresh_token = issue_native_token(owner)
        fresh_a = begin_native_session_proof(fresh_token, PASSWORD, public(key))
        assert D1SessionChallenge.objects.get(owner=owner).session_digest
        assert finish(other, key, begin(other, key))

        at_25 = move(scoped, bound, backwards=True)
        assert not at_25.objects.exists()
        at_24 = move(current, scoped, backwards=True)
        assert not at_24.objects.exists()
        assert trigger_state() == enabled
        assert snapshot() == baseline
        seed_legacy(at_24)
        at_23 = move(previous, current, backwards=True)
        assert trigger_state() == []
        assert not at_23.objects.exists()
        assert snapshot() == baseline
        seed_legacy(at_23)

        at_24 = move(current, current, backwards=False)
        assert trigger_state() == enabled
        assert not at_24.objects.exists()
        seed_legacy(at_24)
        at_25 = move(scoped, scoped, backwards=False)
        assert trigger_state() == enabled
        assert not at_25.objects.exists()
        assert snapshot() == baseline
        at_26 = move(bound, bound, backwards=False)
        assert not at_26.objects.exists()
        assert snapshot() == baseline
        with pytest.raises(SessionProofRefused):
            verify_native_session_proof(fresh_token, fresh_a["nonce"], sign(key, fresh_a["message"]))
        assert finish(owner, key, begin(owner, key))
        assert finish(other, key, begin(other, key))
        assert snapshot() == baseline
    finally:
        # Always restore the exact suite schema after an assertion failure.
        if provision not in MigrationRecorder(connection).applied_migrations():
            executor = MigrationExecutor(connection)
            plan = executor.migration_plan([provision])
            assert [(m.app_label, m.name, reverse) for m, reverse in plan] in (
                [(*provision, False)],
                [(*birth, False), (*provision, False)],
                [(*registered, False), (*birth, False), (*provision, False)],
                [(*bound, False), (*registered, False), (*birth, False), (*provision, False)],
                [(*scoped, False), (*bound, False), (*registered, False), (*birth, False), (*provision, False)],
                [(*current, False), (*scoped, False), (*bound, False), (*registered, False), (*birth, False), (*provision, False)],
            )
            executor.migrate([provision], plan=plan)

def issue_hold(owner, key):
    return begin_vault_hold(owner.pk, PASSWORD, public(key))


def hold(owner, key, challenge):
    return execute_vault_hold(owner.pk, challenge["nonce"], sign(key, challenge["message"]))


def test_bound_hold_is_durable_once_and_owner_only(owner, key):
    other = account("hold-other")
    D1VaultInventory.objects.create(owner=other, state="legacy")
    challenge = issue_hold(owner, key)
    assert not D1VaultInventory.objects.filter(owner=owner).exists()
    assert hold(owner, key, challenge) == "held"
    connection.close()
    assert D1VaultInventory.objects.get(owner=owner).state == "held"
    assert D1VaultInventory.objects.get(owner=other).state == "legacy"
    assert D1SessionChallenge.objects.get(owner=owner).consumed
    with pytest.raises(SessionProofRefused):
        hold(owner, key, challenge)


def test_scopes_cannot_be_substituted_even_with_resigned_bytes(owner, key):
    import json

    probe = begin(owner, key)
    fields = json.loads(probe["message"])
    fields[1] = "vault_hold"
    forged = json.dumps(fields, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    with pytest.raises(SessionProofRefused):
        execute_vault_hold(owner.pk, probe["nonce"], sign(key, forged))
    assert not D1VaultInventory.objects.filter(owner=owner).exists()
    assert finish(owner, key, probe)

    challenge = issue_hold(owner, key)
    fields = json.loads(challenge["message"])
    fields[1] = "probe"
    forged = json.dumps(fields, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    with pytest.raises(SessionProofRefused):
        verify_session_proof(owner.pk, challenge["nonce"], sign(key, forged))
    assert not D1SessionChallenge.objects.get(owner=owner).consumed
    assert hold(owner, key, challenge) == "held"


@pytest.mark.parametrize("change", ["wrong_key", "wrong_owner", "expired", "revoked",
                                  "password_aba", "replacement", "wrong_message"])
def test_hold_rejects_invalid_proof_without_effect(owner, key, change):
    challenge = issue_hold(owner, key)
    actor = owner
    signing_key = key
    message = challenge["message"]
    if change == "wrong_key":
        signing_key = ec.generate_private_key(ec.SECP256R1())
    elif change == "wrong_owner":
        actor = account("hold-foreign")
        issue_hold(actor, key)
    elif change == "expired":
        D1SessionChallenge.objects.filter(owner=owner).update(
            expires_at=timezone.now()-timedelta(seconds=1))
    elif change == "revoked":
        revoke_native_tokens(owner)
    elif change == "password_aba":
        users = get_user_model().objects.filter(pk=owner.pk)
        users.update(password="synthetic-invalid")
        users.update(password=owner.password)
    elif change == "replacement":
        begin(owner, key)
    else:
        message += b"x"
    with pytest.raises(SessionProofRefused):
        execute_vault_hold(actor.pk, challenge["nonce"], sign(signing_key, message))
    assert not D1VaultInventory.objects.exists()


@pytest.mark.parametrize("failure_model", [D1VaultInventory, D1SessionChallenge])
def test_hold_and_consumption_rollback_together(owner, key, monkeypatch, failure_model):
    D1VaultInventory.objects.create(owner=owner, state="legacy")
    challenge = issue_hold(owner, key)
    original = failure_model.save

    def fail_after_write(self, *args, **kwargs):
        original(self, *args, **kwargs)
        raise OperationalError("synthetic failure")

    with monkeypatch.context() as m:
        m.setattr(failure_model, "save", fail_after_write)
        with pytest.raises(SessionProofRefused):
            hold(owner, key, challenge)
    assert D1VaultInventory.objects.get(owner=owner).state == "legacy"
    assert not D1SessionChallenge.objects.get(owner=owner).consumed
    assert hold(owner, key, challenge) == "held"


def test_hold_concurrent_consumption_exactly_one_winner(owner, key):
    challenge = issue_hold(owner, key)
    signature = sign(key, challenge["message"])
    start = Barrier(2)

    def worker():
        try:
            start.wait(timeout=5)
            return execute_vault_hold(owner.pk, challenge["nonce"], signature)
        except SessionProofRefused:
            return "refused"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(worker) for _ in range(2)]
        assert sorted(f.result(timeout=15) for f in results) == ["held", "refused"]
    assert D1VaultInventory.objects.filter(owner=owner, state="held").count() == 1
    assert D1SessionChallenge.objects.get(owner=owner).consumed


def test_scope_constraint_and_outer_transaction_fail_closed(owner, key):
    challenge = issue_hold(owner, key)
    with pytest.raises(IntegrityError), transaction.atomic():
        D1SessionChallenge.objects.filter(owner=owner).update(scope="grant")
    with transaction.atomic(), pytest.raises(SessionProofRefused):
        hold(owner, key, challenge)
    assert not D1VaultInventory.objects.filter(owner=owner).exists()
    assert not D1SessionChallenge.objects.get(owner=owner).consumed
    assert hold(owner, key, challenge) == "held"



def test_native_session_bound_exact_bearer(owner, key):
    import hashlib
    import json

    a, b = issue_native_token(owner), issue_native_token(owner)
    assert a != b
    assert verify_native_token(a).pk == verify_native_token(b).pk == owner.pk
    challenge = begin_native_session_proof(a, PASSWORD, public(key))
    fields = json.loads(challenge["message"])
    assert fields[0] == "IAMINA-D1-NATIVE-SESSION-PROOF-V3"
    assert fields[-1] == hashlib.sha256(a.encode("ascii")).hexdigest()
    signature = sign(key, challenge["message"])
    row = D1SessionChallenge.objects.get(owner=owner)
    assert row.session_digest == fields[-1]
    with pytest.raises(SessionProofRefused):
        verify_native_session_proof(b, challenge["nonce"], signature)
    with pytest.raises(SessionProofRefused):
        verify_session_proof(owner.pk, challenge["nonce"], signature)
    assert not D1SessionChallenge.objects.get(owner=owner).consumed
    assert verify_native_session_proof(a, challenge["nonce"], signature)
    with pytest.raises(SessionProofRefused):
        verify_native_session_proof(a, challenge["nonce"], signature)
    assert not D1VaultInventory.objects.exists()


def test_legacy_bearer_remains_compatible_but_not_bound(owner, key):
    from django.core import signing
    token = "iamina." + signing.TimestampSigner(salt="iamina.native-auth.v1").sign_object(
        {"uid": owner.pk, "v": 0}, compress=True)
    assert verify_native_token(token).pk == owner.pk
    with pytest.raises(SessionProofRefused):
        begin_native_session_proof(token, PASSWORD, public(key))
    assert not D1SessionChallenge.objects.exists()


def test_native_session_refuses_foreign_and_revoked(owner, key):
    token = issue_native_token(owner)
    other = account("native-bound-other")
    foreign = issue_native_token(other)
    challenge = begin_native_vault_hold(token, PASSWORD, public(key))
    signature = sign(key, challenge["message"])
    with pytest.raises(SessionProofRefused):
        execute_native_vault_hold(foreign, challenge["nonce"], signature)
    with pytest.raises(SessionProofRefused):
        verify_native_session_proof(token, challenge["nonce"], signature)
    revoke_native_tokens(owner)
    with pytest.raises(SessionProofRefused):
        execute_native_vault_hold(token, challenge["nonce"], signature)
    with pytest.raises(SessionProofRefused):
        begin_native_vault_hold(token, PASSWORD, public(key))
    assert not D1VaultInventory.objects.exists()


def test_native_hold_never_grants_admission(owner, key):
    token = issue_native_token(owner)
    challenge = begin_native_vault_hold(token, PASSWORD, public(key))
    signature = sign(key, challenge["message"])
    with pytest.raises(SessionProofRefused):
        execute_vault_hold(owner.pk, challenge["nonce"], signature)
    assert execute_native_vault_hold(token, challenge["nonce"], signature) == "held"
    assert D1VaultInventory.objects.get(owner=owner).state == "held"
    with pytest.raises(SessionProofRefused):
        execute_native_vault_hold(token, challenge["nonce"], signature)


def test_native_cannot_consume_unbound_proof(owner, key):
    token = issue_native_token(owner)
    challenge = begin(owner, key)
    with pytest.raises(SessionProofRefused):
        verify_native_session_proof(token, challenge["nonce"], sign(key, challenge["message"]))
    assert finish(owner, key, challenge)


def test_native_expired_bearer_refused(owner, key, settings, monkeypatch):
    from django.core import signing
    import time
    token = issue_native_token(owner)
    challenge = begin_native_session_proof(token, PASSWORD, public(key))
    settings.NATIVE_AUTH_TOKEN_MAX_AGE_SECONDS = 10
    future = time.time() + 20
    monkeypatch.setattr(signing.time, "time", lambda: future)
    with pytest.raises(SessionProofRefused):
        verify_native_session_proof(token, challenge["nonce"], sign(key, challenge["message"]))
    assert not D1SessionChallenge.objects.get(owner=owner).consumed

def test_native_hold_concurrent_consumption_exactly_one_winner(owner, key):
    token = issue_native_token(owner)
    challenge = begin_native_vault_hold(token, PASSWORD, public(key))
    signature = sign(key, challenge["message"])
    start = Barrier(2)
    def worker():
        try:
            start.wait(timeout=5)
            return execute_native_vault_hold(token, challenge["nonce"], signature)
        except SessionProofRefused:
            return "refused"
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(worker) for _ in range(2)]
        assert sorted(f.result(timeout=15) for f in results) == ["held", "refused"]
    assert D1VaultInventory.objects.filter(owner=owner, state="held").count() == 1


@pytest.mark.parametrize("failure_model", [D1VaultInventory, D1SessionChallenge])
def test_native_hold_rollback_is_atomic(owner, key, monkeypatch, failure_model):
    D1VaultInventory.objects.create(owner=owner, state="legacy")
    token = issue_native_token(owner)
    challenge = begin_native_vault_hold(token, PASSWORD, public(key))
    signature = sign(key, challenge["message"])
    original = failure_model.save
    def fail_after_write(self, *args, **kwargs):
        original(self, *args, **kwargs)
        raise OperationalError("synthetic failure")
    with monkeypatch.context() as m:
        m.setattr(failure_model, "save", fail_after_write)
        with pytest.raises(SessionProofRefused):
            execute_native_vault_hold(token, challenge["nonce"], signature)
    assert D1VaultInventory.objects.get(owner=owner).state == "legacy"
    assert not D1SessionChallenge.objects.get(owner=owner).consumed
    assert execute_native_vault_hold(token, challenge["nonce"], signature) == "held"


def test_native_invalid_digest_refused_at_schema(owner, key):
    token = issue_native_token(owner)
    begin_native_session_proof(token, PASSWORD, public(key))
    with pytest.raises(IntegrityError), transaction.atomic():
        D1SessionChallenge.objects.filter(owner=owner).update(session_digest="bad")


def test_native_hold_refuses_identity_change_inside_transaction(owner, key, monkeypatch):
    D1VaultInventory.objects.create(owner=owner, state="legacy")
    token = issue_native_token(owner)
    challenge = begin_native_vault_hold(token, PASSWORD, public(key))
    signature = sign(key, challenge["message"])
    original = D1SessionChallenge.save

    def revoke_after_consumption(self, *args, **kwargs):
        original(self, *args, **kwargs)
        if self.consumed:
            revoke_native_tokens(owner)

    with monkeypatch.context() as m:
        m.setattr(D1SessionChallenge, "save", revoke_after_consumption)
        with pytest.raises(SessionProofRefused):
            execute_native_vault_hold(token, challenge["nonce"], signature)
    assert D1VaultInventory.objects.get(owner=owner).state == "legacy"
    assert not D1SessionChallenge.objects.get(owner=owner).consumed
    assert verify_native_token(token, require_session=True).pk == owner.pk
    assert execute_native_vault_hold(token, challenge["nonce"], signature) == "held"
