"""PG16 concurrency regressions; synthetic accounts only, no HTTP or admission."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.db import connection, connections
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from ninja.errors import HttpError

from core.api.v1 import auth
from core.models import BasePatientProfile
from core.native_auth import revoke_native_tokens
from core import native_revocation

pytestmark = pytest.mark.django_db(transaction=True)
User = get_user_model()
OLD = "Synthetic-original-passphrase-2026!"
NEW = ("Synthetic-replacement-alpha-2026!", "Synthetic-replacement-beta-2026!")


@pytest.fixture(autouse=True)
def pg16_only(monkeypatch):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL row locking required")
    connection.ensure_connection()
    if not 160000 <= connection.pg_version < 170000:
        pytest.skip("PG16 qualification")
    # Test observers only: no bearer issuance or session mutation.
    monkeypatch.setattr(auth, "issue_native_token", lambda user: "QA-NON-AUTHORIZING")
    monkeypatch.setattr(auth, "update_session_auth_hash", lambda *args: None)


def make(name, password=OLD):
    user = User.objects.create_user(username="qa-lock-" + name, password=password)
    profile, _ = BasePatientProfile.objects.get_or_create(patient=user)
    return user, profile.auth_token_version


def version(uid):
    return BasePatientProfile.objects.get(patient_id=uid).auth_token_version


def reset_data(uid, proof, new):
    return auth.PasswordResetConfirmRequest(
        uid=urlsafe_base64_encode(force_bytes(uid)), token=proof, new_password=new
    )


def change(user, new, current=OLD):
    return auth.set_native_password(
        SimpleNamespace(user=user, session={}),
        auth.SetPasswordRequest(current_password=current, new_password=new),
    )


def concurrent(uid, kinds, proof=None, current=OLD):
    start = Barrier(2)
    def worker(index):
        connections.close_all()
        try:
            # Both request principals are loaded before either operation starts.
            principal = User.objects.get(pk=uid)
            with connection.cursor() as cursor:
                cursor.execute("SET statement_timeout = '10s'")
                cursor.execute("SET lock_timeout = '8s'")
            start.wait(timeout=10)
            try:
                if kinds[index] == "password":
                    change(principal, NEW[index], current)
                else:
                    auth.confirm_password_reset(None, reset_data(uid, proof, NEW[index]))
                return "ok"
            except HttpError as exc:
                return str(exc.status_code)
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker, i) for i in range(2)]
        return [f.result(timeout=20) for f in futures]


@pytest.mark.parametrize("kinds", [
    ("password", "password"), ("reset", "reset"), ("password", "reset")
])
def test_concurrent_credential_changes_only_one_effect(kinds):
    user, before = make("target")
    other, other_before = make("other")
    proof = default_token_generator.make_token(user)
    result = concurrent(user.pk, kinds, proof)
    assert result.count("ok") == 1
    winner = result.index("ok")
    loser = 1 - winner
    assert result[loser] == ("401" if kinds[loser] == "password" else "400")
    user.refresh_from_db()
    assert user.check_password(NEW[winner])
    assert not user.check_password(OLD)
    assert version(user.pk) == before + 1
    assert not default_token_generator.check_token(user, proof)
    other.refresh_from_db()
    assert other.check_password(OLD) and version(other.pk) == other_before


def test_stale_request_user_is_revalidated():
    user, before = make("stale")
    stale = User.objects.get(pk=user.pk)
    change(user, NEW[0])
    with pytest.raises(HttpError) as exc:
        change(stale, NEW[1])
    assert exc.value.status_code == 401
    user.refresh_from_db()
    assert user.check_password(NEW[0]) and version(user.pk) == before + 1


def test_concurrent_first_password_establishment():
    user, before = make("first", password=None)
    result = concurrent(user.pk, ("password", "password"), current=None)
    assert sorted(result) == ["401", "ok"]
    user.refresh_from_db()
    assert user.check_password(NEW[result.index("ok")])
    assert version(user.pk) == before + 1


def test_inactive_stale_principal_is_refused():
    user, before = make("inactive")
    stale = User.objects.get(pk=user.pk)
    User.objects.filter(pk=user.pk).update(is_active=False)
    with pytest.raises(HttpError) as exc:
        change(stale, NEW[0])
    assert exc.value.status_code == 401
    user.refresh_from_db()
    assert user.check_password(OLD) and version(user.pk) == before


@pytest.mark.parametrize("kind", ["password", "reset"])
def test_credential_and_revocation_rollback_together(kind, monkeypatch):
    user, before = make("rollback")
    proof = default_token_generator.make_token(user)
    def fail_after_revoke(principal):
        revoke_native_tokens(principal)
        raise RuntimeError("synthetic interruption after revoke")
    monkeypatch.setattr(native_revocation, "revoke_native_tokens", fail_after_revoke)
    with pytest.raises(RuntimeError, match="synthetic interruption"):
        if kind == "password":
            change(user, NEW[0])
        else:
            auth.confirm_password_reset(None, reset_data(user.pk, proof, NEW[0]))
    user.refresh_from_db()
    assert user.check_password(OLD)
    assert version(user.pk) == before
    assert default_token_generator.check_token(user, proof)
