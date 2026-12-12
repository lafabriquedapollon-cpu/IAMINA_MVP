"""Durable native-account WebAuthn proof on isolated PostgreSQL16."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth import get_user_model
from django.db import OperationalError, connection, connections, transaction
from django.test import Client, override_settings

from core.d1_webauthn_identity import (
    begin_assertion, begin_enrollment, finish_assertion, finish_enrollment,
)
from core.d1_webauthn_verifier import WebAuthnRefused
from core.models import (
    BasePatientProfile, D1VaultInventory, D1WebAuthnCeremony, D1WebAuthnCredential,
)
from core.native_auth import issue_native_token, revoke_native_tokens
from core.tests import test_d1_webauthn_verifier as wire

pytestmark = pytest.mark.django_db(transaction=True)
ORIGIN = wire.ORIGIN
PASSWORD = "synthetic-D1-registered-key-2026!"


@pytest.fixture(autouse=True)
def isolated(settings):
    assert connection.vendor == "postgresql"
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    assert connection.settings_dict["NAME"] == "test_iamina_phase1_ci"
    connection.ensure_connection()
    assert 160000 <= connection.pg_version < 170000
    settings.IAMINA_D1_HTTP_MODE = "admission"
    settings.IAMINA_D1_WEB_ORIGIN = ORIGIN


def account(name):
    user = get_user_model().objects.create_user(
        username=name, email=name + "@example.invalid", password=PASSWORD)
    BasePatientProfile.objects.create(patient=user)
    return user


@pytest.fixture
def owner():
    return account("d1-wa-a")


def login(owner):
    response = Client().post("/api/v1/auth/login",
        data=json.dumps({"email": owner.email, "password": PASSWORD}),
        content_type="application/json", secure=True, HTTP_ORIGIN=ORIGIN)
    assert response.status_code == 200
    assert response.json()["user"]["id"] == owner.pk
    return response.json()["access_token"]


def registration(key, options, cid=wire.CID):
    point = key.public_key().public_numbers()
    cose = {1: 2, 3: -7, -1: 1, -2: point.x.to_bytes(32, "big"),
            -3: point.y.to_bytes(32, "big")}
    auth = wire.header(wire.RP, 0x45, 0) + bytes(16) + len(cid).to_bytes(2, "big")
    auth += cid + cbor2.dumps(cose)
    return wire.envelope(cid, {
        "clientDataJSON": wire.b64(wire.client("webauthn.create", options.create_challenge)),
        "attestationObject": wire.b64(cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth})),
    })


def assertion(key, options, *, count=1, cid=wire.CID):
    raw = wire.client("webauthn.get", options.proof_challenge)
    auth = wire.header(wire.RP, 5, count)
    signature = key.sign(auth + hashlib.sha256(raw).digest(), ec.ECDSA(hashes.SHA256()))
    return wire.envelope(cid, {"clientDataJSON": wire.b64(raw),
                              "authenticatorData": wire.b64(auth),
                              "signature": wire.b64(signature),
                              "userHandle": wire.b64(options.user_handle)})


def enroll(token, key, *, cid=wire.CID, count=1):
    options = begin_enrollment(token, PASSWORD, origin=ORIGIN)
    assert finish_enrollment(token, options.ceremony_id,
        registration(key, options, cid), assertion(key, options, count=count, cid=cid),
        origin=ORIGIN) is True
    return options


@pytest.fixture
def key():
    return ec.generate_private_key(ec.SECP256R1())


def test_native_login_registered_key_and_one_shot_assertion(owner, key):
    token = login(owner)
    options = enroll(token, key)
    stored = D1WebAuthnCredential.objects.get(owner=owner)
    assert stored.profile_anchor == BasePatientProfile.objects.get(patient=owner).pk
    assert bytes(stored.credential_id) == wire.CID
    assert bytes(stored.user_handle) == options.user_handle and stored.sign_count == 1
    assert not D1WebAuthnCeremony.objects.exists()
    with pytest.raises(WebAuthnRefused):
        begin_enrollment(token, PASSWORD, origin=ORIGIN)
    pending = begin_assertion(token, PASSWORD, origin=ORIGIN)
    assert pending.credential_id == wire.CID and pending.create_challenge is None
    proof = assertion(key, pending, count=2)
    assert finish_assertion(token, pending.ceremony_id, proof, origin=ORIGIN) is True
    with pytest.raises(WebAuthnRefused):
        finish_assertion(token, pending.ceremony_id, proof, origin=ORIGIN)
    stored.refresh_from_db()
    assert stored.sign_count == 2
    assert not D1VaultInventory.objects.exists()


def test_other_native_session_owner_and_purpose_cannot_consume(owner, key):
    a = login(owner)
    b = login(owner)
    foreign = login(account("d1-wa-b"))
    pending = begin_enrollment(a, PASSWORD, origin=ORIGIN)
    reg, proof = registration(key, pending), assertion(key, pending)
    for token in (b, foreign):
        with pytest.raises(WebAuthnRefused):
            finish_enrollment(token, pending.ceremony_id, reg, proof, origin=ORIGIN)
    with pytest.raises(WebAuthnRefused):
        finish_assertion(a, pending.ceremony_id, proof, origin=ORIGIN)
    with pytest.raises(WebAuthnRefused):
        finish_enrollment(a, pending.ceremony_id, reg, proof,
                          origin="https://other.example.invalid")
    assert D1WebAuthnCeremony.objects.filter(owner=owner).count() == 1
    assert finish_enrollment(a, pending.ceremony_id, reg, proof, origin=ORIGIN)
    assert D1WebAuthnCredential.objects.count() == 1


def test_matching_bad_signature_consumes_attempt(owner, key):
    token = login(owner)
    options = begin_enrollment(token, PASSWORD, origin=ORIGIN)
    reg = registration(key, options)
    other = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(WebAuthnRefused):
        finish_enrollment(token, options.ceremony_id, reg, assertion(other, options), origin=ORIGIN)
    assert not D1WebAuthnCeremony.objects.exists()
    assert not D1WebAuthnCredential.objects.exists()
    with pytest.raises(WebAuthnRefused):
        finish_enrollment(token, options.ceremony_id, reg, assertion(key, options), origin=ORIGIN)
    enroll(token, key)


def test_password_and_default_denial_and_outer_transaction(owner):
    token = login(owner)
    with pytest.raises(WebAuthnRefused):
        begin_enrollment(token, "incorrect", origin=ORIGIN)
    with override_settings(IAMINA_D1_HTTP_MODE="legacy"), pytest.raises(WebAuthnRefused):
        begin_enrollment(token, PASSWORD, origin=ORIGIN)
    with transaction.atomic(), pytest.raises(WebAuthnRefused):
        begin_enrollment(token, PASSWORD, origin=ORIGIN)
    assert not D1WebAuthnCeremony.objects.exists()


def test_revoke_invalidates_challenge_not_registered_credential(owner, key):
    token = login(owner)
    enroll(token, key)
    options = begin_assertion(token, PASSWORD, origin=ORIGIN)
    revoke_native_tokens(owner)
    assert not D1WebAuthnCeremony.objects.exists()
    with pytest.raises(WebAuthnRefused):
        finish_assertion(token, options.ceremony_id, assertion(key, options, count=2), origin=ORIGIN)
    assert not D1WebAuthnCredential.objects.get(owner=owner).held
    token = login(owner)
    new = begin_assertion(token, PASSWORD, origin=ORIGIN)
    assert finish_assertion(token, new.ceremony_id, assertion(key, new, count=2), origin=ORIGIN)


def test_identity_aba_holds_registered_key_and_invalidates_challenge(owner, key):
    token = login(owner)
    enroll(token, key)
    pending = begin_assertion(token, PASSWORD, origin=ORIGIN)
    get_user_model().objects.filter(pk=owner.pk).update(email="changed@example.invalid")
    get_user_model().objects.filter(pk=owner.pk).update(email=owner.email)
    assert D1WebAuthnCredential.objects.get(owner=owner).held
    assert not D1WebAuthnCeremony.objects.exists()
    with pytest.raises(WebAuthnRefused):
        finish_assertion(token, pending.ceremony_id, assertion(key, pending, count=2), origin=ORIGIN)
    for begin in (begin_enrollment, begin_assertion):
        with pytest.raises(WebAuthnRefused):
            begin(login(owner), PASSWORD, origin=ORIGIN)


def test_profile_recreation_never_reenrolls(owner, key):
    token = login(owner)
    enroll(token, key)
    BasePatientProfile.objects.get(patient=owner).delete()
    BasePatientProfile.objects.create(patient=owner)
    assert D1WebAuthnCredential.objects.get(owner=owner).held
    with pytest.raises(WebAuthnRefused):
        begin_enrollment(login(owner), PASSWORD, origin=ORIGIN)
    with pytest.raises(WebAuthnRefused):
        begin_assertion(login(owner), PASSWORD, origin=ORIGIN)


def test_credential_id_cannot_be_claimed_by_another_owner(owner, key):
    token = login(owner)
    enroll(token, key)
    foreign = account("d1-wa-foreign")
    other_token = login(foreign)
    options = begin_enrollment(other_token, PASSWORD, origin=ORIGIN)
    with pytest.raises(WebAuthnRefused):
        finish_enrollment(other_token, options.ceremony_id, registration(key, options),
                          assertion(key, options), origin=ORIGIN)
    assert list(D1WebAuthnCredential.objects.values_list("owner_id", flat=True)) == [owner.pk]
    assert not D1WebAuthnCeremony.objects.exists()


def test_concurrent_assertion_exactly_one_winner(owner, key):
    token = login(owner)
    enroll(token, key)
    options = begin_assertion(token, PASSWORD, origin=ORIGIN)
    proof = assertion(key, options, count=2)
    barrier = Barrier(2)

    def worker():
        try:
            barrier.wait(timeout=5)
            return finish_assertion(token, options.ceremony_id, proof, origin=ORIGIN)
        except WebAuthnRefused:
            return False
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        assert sorted(f.result(timeout=15) for f in futures) == [False, True]
    assert D1WebAuthnCredential.objects.get(owner=owner).sign_count == 2
    assert not D1WebAuthnCeremony.objects.exists()


def test_counter_and_consumption_rollback_together(owner, key, monkeypatch):
    token = login(owner)
    enroll(token, key)
    options = begin_assertion(token, PASSWORD, origin=ORIGIN)
    proof = assertion(key, options, count=2)
    original = D1WebAuthnCredential.save

    def fail_after_write(self, *args, **kwargs):
        original(self, *args, **kwargs)
        raise OperationalError("synthetic write failure")

    with monkeypatch.context() as patch:
        patch.setattr(D1WebAuthnCredential, "save", fail_after_write)
        with pytest.raises(WebAuthnRefused):
            finish_assertion(token, options.ceremony_id, proof, origin=ORIGIN)
    assert D1WebAuthnCredential.objects.get(owner=owner).sign_count == 1
    assert D1WebAuthnCeremony.objects.filter(owner=owner, ceremony_id=options.ceremony_id).exists()
    assert finish_assertion(token, options.ceremony_id, proof, origin=ORIGIN)
    assert D1WebAuthnCredential.objects.get(owner=owner).sign_count == 2


def test_expired_and_counter_rollback_refused(owner, key):
    from django.utils import timezone
    from datetime import timedelta

    token = login(owner)
    enroll(token, key)
    options = begin_assertion(token, PASSWORD, origin=ORIGIN)
    D1WebAuthnCeremony.objects.filter(owner=owner).update(
        expires_at=timezone.now() - timedelta(seconds=1))
    with pytest.raises(WebAuthnRefused):
        finish_assertion(token, options.ceremony_id, assertion(key, options, count=2), origin=ORIGIN)
    assert not D1WebAuthnCeremony.objects.exists()
    options = begin_assertion(token, PASSWORD, origin=ORIGIN)
    with pytest.raises(WebAuthnRefused):
        finish_assertion(token, options.ceremony_id, assertion(key, options, count=1), origin=ORIGIN)
    assert not D1WebAuthnCeremony.objects.exists()
    assert D1WebAuthnCredential.objects.get(owner=owner).sign_count == 1


def test_disabled_trigger_fails_closed(owner):
    token = login(owner)
    table = get_user_model()._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(f"ALTER TABLE {connection.ops.quote_name(table)} DISABLE TRIGGER core_d1_wa_user_changed")
    try:
        with pytest.raises(WebAuthnRefused):
            begin_enrollment(token, PASSWORD, origin=ORIGIN)
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f"ALTER TABLE {connection.ops.quote_name(table)} ENABLE TRIGGER core_d1_wa_user_changed")
    assert not D1WebAuthnCeremony.objects.exists()


def test_account_erasure_cascades_both_records(owner, key):
    token = login(owner)
    enroll(token, key)
    begin_assertion(token, PASSWORD, origin=ORIGIN)
    owner.delete()
    assert not D1WebAuthnCredential.objects.exists()
    assert not D1WebAuthnCeremony.objects.exists()
    assert not D1VaultInventory.objects.exists()


def test_sql_guard_forbids_key_replacement_counter_rollback_and_unhold(owner, key):
    from django.db import IntegrityError

    token = login(owner)
    enroll(token, key)
    query = D1WebAuthnCredential.objects.filter(owner=owner)
    for change in ({"sign_count": 0}, {"sign_count": 2**32},
                   {"public_key": b"replacement"}, {"credential_id": b"other"},
                   {"profile_anchor": 0}, {"origin": "https://other.example.invalid"}):
        with pytest.raises(IntegrityError), transaction.atomic():
            query.update(**change)
    query.update(held=True)
    with pytest.raises(IntegrityError), transaction.atomic():
        query.update(held=False)
    assert query.get().held and query.get().sign_count == 1


def test_migration_refuses_nonempty_rollback_and_roundtrips_empty(owner, key):
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.recorder import MigrationRecorder

    bound = ("core", "0026_d1_native_session_binding")
    registered = ("core", "0027_d1_webauthn_identity")
    provision = ("core", "0029_d1_provision_operation")
    token = login(owner)
    enroll(token, key)
    other = account("d1-wa-roundtrip-other")
    before = list(BasePatientProfile.objects.filter(patient=other).values())
    begin_assertion(token, PASSWORD, origin=ORIGIN)
    try:
        MigrationExecutor(connection).migrate([registered])
        with pytest.raises(RuntimeError, match="nonempty identity state"):
            MigrationExecutor(connection).migrate([bound])
        assert registered in MigrationRecorder(connection).applied_migrations()
        assert D1WebAuthnCredential.objects.filter(owner=owner).exists()
        assert D1WebAuthnCeremony.objects.filter(owner=owner).exists()
        MigrationExecutor(connection).migrate([provision])
        owner.delete()
        MigrationExecutor(connection).migrate([registered])
        executor = MigrationExecutor(connection)
        assert [(m.app_label, m.name, rev) for m, rev in executor.migration_plan([bound])] == [
            (*registered, True)]
        executor.migrate([bound])
        assert registered not in MigrationRecorder(connection).applied_migrations()
        assert list(BasePatientProfile.objects.filter(patient=other).values()) == before
        executor = MigrationExecutor(connection)
        assert [(m.app_label, m.name, rev) for m, rev in executor.migration_plan([registered])] == [
            (*registered, False)]
        executor.migrate([registered])
        assert not D1WebAuthnCredential.objects.exists()
        assert not D1WebAuthnCeremony.objects.exists()
        assert list(BasePatientProfile.objects.filter(patient=other).values()) == before
    finally:
        if provision not in MigrationRecorder(connection).applied_migrations():
            MigrationExecutor(connection).migrate([provision])
