"""PG16 synthetic logout/credential races. No HTTP, vault, or admission."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.tokens import default_token_generator
from django.db import connection, connections
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from ninja.errors import HttpError

from core.api.v1 import auth
from core.models import BasePatientProfile
from core.native_auth import NativeTokenError, issue_native_token, verify_native_token

pytestmark = pytest.mark.django_db(transaction=True)
User = get_user_model()
OLD = "Synthetic-original-passphrase-2026!"
NEW = "Synthetic-replacement-alpha-2026!"


@pytest.fixture(autouse=True)
def pg16_only(monkeypatch):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL row locking required")
    connection.ensure_connection()
    if not 160000 <= connection.pg_version < 170000:
        pytest.skip("PG16 qualification")
    # Observe session side effects without opening any session.
    monkeypatch.setattr(auth, "update_session_auth_hash", lambda *args: None)
    monkeypatch.setattr(auth, "logout", lambda request: None)


def make(name):
    user = User.objects.create_user(username="qa-logout-" + name, password=OLD)
    profile, _ = BasePatientProfile.objects.get_or_create(patient=user)
    return user, profile.auth_token_version, issue_native_token(user)


def version(uid):
    return BasePatientProfile.objects.get(patient_id=uid).auth_token_version


def request(token=None, user=None):
    return SimpleNamespace(user=user if user is not None else AnonymousUser(),
                           headers={"Authorization": "Bearer " + token} if token else {},
                           session={})


def revoked(token):
    try:
        verify_native_token(token)
    except NativeTokenError:
        return True
    return False


def mutate(user, kind, proof):
    if kind == "password":
        return auth.set_native_password(request(user=user),
            auth.SetPasswordRequest(current_password=OLD, new_password=NEW))
    return auth.confirm_password_reset(None, auth.PasswordResetConfirmRequest(
        uid=urlsafe_base64_encode(force_bytes(user.pk)), token=proof, new_password=NEW))


def thread_call(fn):
    connections.close_all()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET statement_timeout = '10s'")
            cursor.execute("SET lock_timeout = '8s'")
        return fn()
    finally:
        connections.close_all()


def assert_other(other, before, token):
    other.refresh_from_db()
    assert other.check_password(OLD)
    assert version(other.pk) == before
    assert not revoked(token)


@pytest.mark.parametrize("kind", ["password", "reset"])
def test_resolved_logout_delayed_until_credential_commit(kind, monkeypatch):
    user, before, old_token = make("target")
    other, other_before, other_token = make("other")
    proof = default_token_generator.make_token(user)
    resolved, release = Event(), Event()
    original = auth._logout_principal
    def pause_after_real_verification(req):
        principal = original(req)
        assert principal.pk == user.pk
        resolved.set()
        assert release.wait(10)
        return principal
    monkeypatch.setattr(auth, "_logout_principal", pause_after_real_verification)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(thread_call, lambda: auth.logout_native(request(old_token)))
        try:
            assert resolved.wait(10)
            result = mutate(user, kind, proof)
            assert version(user.pk) == before + 1
            assert revoked(old_token)
            if kind == "password":
                assert not revoked(result["access_token"])
        finally:
            release.set()
        assert future.result(timeout=15) == {"detail": "Signed out"}
    # Observed account-wide semantics: already resolved logout is not revalidated.
    assert version(user.pk) == before + 2
    if kind == "password":
        assert revoked(result["access_token"])
    user.refresh_from_db()
    assert user.check_password(NEW)
    assert revoked(old_token)
    assert_other(other, other_before, other_token)


@pytest.mark.parametrize("kind", ["password", "reset"])
def test_simultaneous_logout_and_credential_change(kind):
    user, before, old_token = make("target")
    other, other_before, other_token = make("other")
    proof = default_token_generator.make_token(user)
    start = Barrier(2)
    def logout_worker():
        start.wait(timeout=10)
        try:
            auth.logout_native(request(old_token))
            return "ok"
        except HttpError as exc:
            return str(exc.status_code)
    def mutation_worker():
        principal = User.objects.get(pk=user.pk)
        start.wait(timeout=10)
        return mutate(principal, kind, proof)
    with ThreadPoolExecutor(max_workers=2) as pool:
        logout = pool.submit(thread_call, logout_worker)
        change = pool.submit(thread_call, mutation_worker)
        outcome = logout.result(timeout=20)
        result = change.result(timeout=20)
    assert outcome in ("ok", "401")
    assert version(user.pk) == before + 1 + (outcome == "ok")
    assert revoked(old_token)
    user.refresh_from_db()
    assert user.check_password(NEW)
    assert not default_token_generator.check_token(user, proof)
    if kind == "password":
        identity = auth.verify_native_token if not revoked(result["access_token"]) else None
        if identity is not None:
            assert identity(result["access_token"]).pk == user.pk
    assert_other(other, other_before, other_token)


@pytest.mark.parametrize("kind", ["password", "reset"])
def test_logout_first_then_independently_valid_credential(kind):
    user, before, old_token = make("target")
    other, other_before, other_token = make("other")
    proof = default_token_generator.make_token(user)
    loaded = User.objects.get(pk=user.pk)
    assert auth.logout_native(request(old_token)) == {"detail": "Signed out"}
    assert revoked(old_token) and version(user.pk) == before + 1
    # This directly calls the function with a preloaded authenticated principal;
    # does not claim the middleware would accept a new request with a stale bearer.
    result = mutate(loaded, kind, proof)
    assert version(user.pk) == before + 2
    user.refresh_from_db()
    assert user.check_password(NEW)
    assert revoked(old_token)
    if kind == "password":
        assert not revoked(result["access_token"])
    assert_other(other, other_before, other_token)


def test_conflicting_principals_refused_without_revocation():
    user, before, old_token = make("target")
    other, other_before, other_token = make("other")
    with pytest.raises(HttpError) as exc:
        auth.logout_native(request(old_token, other))
    assert exc.value.status_code == 401
    assert version(user.pk) == before and not revoked(old_token)
    assert_other(other, other_before, other_token)


def test_anonymous_logout_and_already_revoked_bearer():
    user, before, old_token = make("target")
    assert auth.logout_native(request()) == {"detail": "Signed out"}
    assert version(user.pk) == before
    auth.logout_native(request(old_token))
    with pytest.raises(HttpError) as exc:
        auth.logout_native(request(old_token))
    assert exc.value.status_code == 401
    assert revoked(old_token) and version(user.pk) == before + 1
