"""Native account birth, not vault freshness. Synthetic PostgreSQL only."""
import json

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.middleware import SessionMiddleware
from django.db import IntegrityError, connection, transaction
from django.test import Client, RequestFactory, override_settings
from django.utils import timezone
from ninja.errors import HttpError

from core.api.v1.auth import NativeRegisterRequest, register_native
from core.d1_account_birth import prepare_native_birth
from core.d1_vault_inventory import record_negative_observation
from core.models import BasePatientProfile, D1AccountBirth, D1VaultInventory
from core.native_auth import revoke_native_tokens, verify_native_token

pytestmark = pytest.mark.django_db(transaction=True)
ORIGIN = "https://iamina-web.example.invalid"
PASSWORD = "synthetic-D1-account-birth-2026!"


@pytest.fixture(autouse=True)
def isolated(settings):
    assert connection.vendor == "postgresql"
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    assert connection.settings_dict["NAME"] == "test_iamina_phase1_ci"
    connection.ensure_connection()
    assert 160000 <= connection.pg_version < 170000
    settings.IAMINA_D1_HTTP_MODE = "admission"
    settings.IAMINA_D1_WEB_ORIGIN = ORIGIN


def request(**kwargs):
    req = RequestFactory().post("/api/v1/auth/register", secure=True,
                               HTTP_ORIGIN=ORIGIN, **kwargs)
    SessionMiddleware(lambda _request: None).process_request(req)
    req.user = AnonymousUser()
    return req


def create(name="birth", req=None):
    data = NativeRegisterRequest(email=name + "@example.invalid", password=PASSWORD)
    result = register_native(req or request(), data)
    user = verify_native_token(result["access_token"])
    assert result["user"]["id"] == user.pk
    return user


def test_birth_created_only_with_real_native_registration():
    user = create()
    profile = BasePatientProfile.objects.get(patient=user)
    receipt = D1AccountBirth.objects.get(owner=user)
    assert receipt.profile_anchor == profile.pk and receipt.origin == ORIGIN
    assert not receipt.held and len(receipt.birth_nonce) == 64
    assert receipt.birth_xid.isdigit()
    assert profile.firebase_uid is None and profile.gender is None
    assert not D1VaultInventory.objects.exists()
    assert not hasattr(receipt, "admission_authorized")


def test_legacy_and_orm_creation_never_produce_birth():
    with override_settings(IAMINA_D1_HTTP_MODE="legacy"):
        legacy = create("legacy")
    other = get_user_model().objects.create_user(
        username="old", email="old@example.invalid", password=PASSWORD)
    BasePatientProfile.objects.create(patient=other)
    assert not D1AccountBirth.objects.exists()
    with pytest.raises(HttpError) as exc:
        create("old")
    assert exc.value.status_code == 409
    get_user_model().objects.filter(pk=legacy.pk).update(email="renamed@example.invalid")
    assert not D1AccountBirth.objects.exists()


def test_http_registration_still_quarantined():
    response = Client().post("/api/v1/auth/register", secure=True, HTTP_ORIGIN=ORIGIN,
        data=json.dumps({"email": "http@example.invalid", "password": PASSWORD}),
        content_type="application/json")
    assert response.status_code == 503
    assert not get_user_model().objects.filter(email="http@example.invalid").exists()
    assert not D1AccountBirth.objects.exists()


@pytest.mark.parametrize("bad", ["origin", "scheme", "bearer", "query"])
def test_malformed_registration_context_refused(bad):
    req = request()
    if bad == "origin":
        req.META["HTTP_ORIGIN"] = "https://other.example.invalid"
    elif bad == "scheme":
        req.META["wsgi.url_scheme"] = "http"
    elif bad == "bearer":
        req.META["HTTP_AUTHORIZATION"] = "Bearer synthetic"
    else:
        req.META["QUERY_STRING"] = "x=1"
    with pytest.raises(HttpError) as exc:
        create(req=req)
    assert exc.value.status_code == 403
    assert not D1AccountBirth.objects.exists()
    assert not get_user_model().objects.filter(email="birth@example.invalid").exists()


def test_rollback_after_profile_creation(monkeypatch):
    def failure(*args, **kwargs):
        assert D1AccountBirth.objects.filter(profile_anchor__isnull=False).count() == 1
        raise RuntimeError("synthetic session failure")

    monkeypatch.setattr("core.api.v1.auth._open_session", failure)
    with pytest.raises(RuntimeError, match="synthetic session failure"):
        create()
    assert not D1AccountBirth.objects.exists()
    assert not get_user_model().objects.filter(email="birth@example.invalid").exists()
    assert not BasePatientProfile.objects.exists()
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('iamina.d1_birth_nonce', true), "
                       "current_setting('iamina.d1_birth_origin', true)")
        assert not any(cursor.fetchone())


def test_direct_receipt_forgery_and_mutations_refused():
    old = get_user_model().objects.create_user(username="old", password=PASSWORD)
    profile = BasePatientProfile.objects.create(patient=old)
    with pytest.raises(IntegrityError), transaction.atomic():
        D1AccountBirth.objects.create(owner=old, profile_anchor=profile.pk, origin=ORIGIN,
                                      birth_nonce="1"*64, birth_xid="1", born_at=timezone.now())
    user = create()
    query = D1AccountBirth.objects.filter(owner=user)
    for change in ({"profile_anchor": None}, {"origin": "https://other.example.invalid"},
                   {"birth_nonce": "2"*64}, {"birth_xid": "42"}, {"owner": old}):
        with pytest.raises(IntegrityError), transaction.atomic():
            query.update(**change)
    query.update(held=True)
    with pytest.raises(IntegrityError), transaction.atomic():
        query.update(held=False)
    assert query.get().held


def test_negative_inventory_is_monotone_even_after_delete():
    user = create()
    other = create("other")
    assert record_negative_observation(user.pk, "legacy") == "legacy"
    D1VaultInventory.objects.filter(owner=user).delete()
    assert D1AccountBirth.objects.get(owner=user).held
    assert not D1AccountBirth.objects.get(owner=other).held
    with pytest.raises(IntegrityError), transaction.atomic():
        D1AccountBirth.objects.filter(owner=user).update(held=False)


def test_identity_aba_and_profile_recreation_hold_receipt():
    user = create()
    other = create("other")
    get_user_model().objects.filter(pk=user.pk).update(email="changed@example.invalid")
    get_user_model().objects.filter(pk=user.pk).update(email=user.email)
    assert D1AccountBirth.objects.get(owner=user).held
    profile = BasePatientProfile.objects.get(patient=other)
    old_anchor = profile.pk
    profile.delete()
    new_profile = BasePatientProfile.objects.create(patient=other)
    receipt = D1AccountBirth.objects.get(owner=other)
    assert receipt.held and receipt.profile_anchor == old_anchor != new_profile.pk


def test_logout_does_not_hold_and_erasure_cascades():
    user = create()
    revoke_native_tokens(user)
    assert not D1AccountBirth.objects.get(owner=user).held
    uid = user.pk
    user.delete()
    assert not D1AccountBirth.objects.filter(owner_id=uid).exists()


def test_late_profile_cannot_finalize_birth():
    with transaction.atomic():
        nonce = prepare_native_birth(request())
        user = get_user_model().objects.create_user(
            username="late@example.invalid", email="late@example.invalid", password=PASSWORD)
        pending = D1AccountBirth.objects.get(owner=user)
        assert pending.birth_nonce == nonce and pending.profile_anchor is None
    BasePatientProfile.objects.create(patient=user)
    receipt = D1AccountBirth.objects.get(owner=user)
    assert receipt.held and receipt.profile_anchor is None


def test_missing_insert_trigger_rolls_back_registration():
    table = connection.ops.quote_name(get_user_model()._meta.db_table)
    with connection.cursor() as cursor:
        cursor.execute(f"ALTER TABLE {table} DISABLE TRIGGER core_d1_birth_user_insert")
    try:
        with pytest.raises(HttpError) as exc:
            create()
        assert exc.value.status_code == 503
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f"ALTER TABLE {table} ENABLE TRIGGER core_d1_birth_user_insert")
    assert not D1AccountBirth.objects.exists()
    assert not get_user_model().objects.filter(email="birth@example.invalid").exists()


def test_nonempty_rollback_refused_and_empty_roundtrip():
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.recorder import MigrationRecorder

    previous = ("core", "0027_d1_webauthn_identity")
    current = ("core", "0028_d1_account_birth")
    provision = ("core", "0029_d1_provision_operation")
    user = create()
    other = get_user_model().objects.create_user(username="existing", password=PASSWORD)
    profile = BasePatientProfile.objects.create(patient=other)
    snapshot = list(BasePatientProfile.objects.filter(pk=profile.pk).values())
    try:
        MigrationExecutor(connection).migrate([current])
        with pytest.raises(RuntimeError, match="nonempty receipt state"):
            MigrationExecutor(connection).migrate([previous])
        assert current in MigrationRecorder(connection).applied_migrations()
        MigrationExecutor(connection).migrate([provision])
        assert D1AccountBirth.objects.filter(owner=user).exists()
        user.delete()
        MigrationExecutor(connection).migrate([previous])
        assert current not in MigrationRecorder(connection).applied_migrations()
        assert list(BasePatientProfile.objects.filter(pk=profile.pk).values()) == snapshot
        MigrationExecutor(connection).migrate([provision])
        assert not D1AccountBirth.objects.exists()
        assert list(BasePatientProfile.objects.filter(pk=profile.pk).values()) == snapshot
    finally:
        if provision not in MigrationRecorder(connection).applied_migrations():
            MigrationExecutor(connection).migrate([provision])
