"""Inactive E1.6 coordinator candidate, restricted to synthetic PG16 qualification.

No route, session, admission or bearer issuance. Not a runtime authorization
service. The source database and role restrictions are deliberately laboratory
specific; removing them requires a separate reviewed change.
"""
from dataclasses import dataclass
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4
import os
import re

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.db import connection, transaction

from core.models import BasePatientProfile
from core.native_auth import NativeTokenError, verify_native_token
from core.native_revocation import apply_native_revocation


class CoordinationRefused(Exception):
    """No permission or completion can be inferred from a failed operation."""


@dataclass(frozen=True)
class Receipt:
    subject: str
    epoch: int
    version: int
    operation: str


def _require(ok):
    if not ok:
        raise CoordinationRefused("E16_COORDINATION_HOLD")


def _source_guard():
    cfg = connection.settings_dict
    _require(os.environ.get("IAMINA_E16_COORDINATOR_QA") == "1"
             and connection.vendor == "postgresql"
             and cfg["HOST"] == "127.0.0.1"
             and cfg["NAME"] == "iamina_e16_source"
             and str(cfg["PORT"]) == "5432"
             and connection.get_autocommit() and not connection.in_atomic_block)
    connection.ensure_connection()
    _require(160000 <= connection.pg_version < 170000)
    with connection.cursor() as c:
        c.execute("SELECT session_user,current_user, current_database()")
        _require(c.fetchone() == ("qa_source_writer", "qa_source_writer", "iamina_e16_source"))


def _projection(uid):
    with connection.cursor() as c:
        c.execute("SELECT subject,epoch,version,op FROM qa_e16.committed WHERE uid=%s", [uid])
        row = c.fetchone()
        return Receipt(*row) if row else None


def coordinate(uid, operation, *, bearer=None, current_password=None,
               new_password=None, reset_proof=None, witness):
    """Commit a single synthetic mutation; return metadata, never authorization.

    A committed receipt can be recovered without repeating the mutation.
    An ambiguous reservation without a committed receipt is held, not retried.
    Caller must reconcile the returned metadata independently.
    """
    _source_guard()
    _require(type(uid) is int and uid > 0 and isinstance(operation, str))
    _require(re.fullmatch(r"(logout|password|reset):[0-9a-f]{32}", operation) is not None)
    kind = operation.split(":", 1)[0]
    User = get_user_model()
    try:
        with transaction.atomic(durable=True):
            with connection.cursor() as c:
                c.execute("SET LOCAL synchronous_commit=on")
                c.execute("SET LOCAL lock_timeout='3s'")
                c.execute("SET LOCAL statement_timeout='8s'")
            user = User.objects.select_for_update().get(pk=uid, is_active=True)
            profile = BasePatientProfile.objects.select_for_update().get(patient_id=uid)
            _require(not profile.firebase_uid)
            previous = _projection(uid)
            _require(previous is not None and previous.version == profile.auth_token_version)
            observed = witness.observe(previous.subject)
            # Replayed mutation never executes, including after ACK loss.
            # Do not hand a previous receipt to an unauthenticated caller.
            _require(previous.operation != operation)
            _require(observed == (previous.epoch, previous.version,
                                  previous.operation, False))
            if kind in ("logout", "password"):
                _require(verify_native_token(bearer).pk == uid)
            if kind == "password":
                _require(user.has_usable_password() and isinstance(current_password, str)
                         and user.check_password(current_password))
            if kind == "reset":
                _require(isinstance(reset_proof, str)
                         and default_token_generator.check_token(user, reset_proof))
            if kind != "logout":
                validate_password(new_password, user=user)
            _require(witness.reserve(previous, operation))
            _require(witness.observe(previous.subject) == (previous.epoch,
                     previous.version + 1, operation, True))
            # From here, any failure leaves witness PENDING; source rollback is atomic.
            version = apply_native_revocation(user, new_password=new_password if kind != "logout" else None)
            _require(version == previous.version + 1)
            with connection.cursor() as c:
                c.execute("SELECT qa_e16.record(%s,%s,%s,%s,%s,%s)",
                          [uid, previous.subject, previous.epoch, previous.version,
                           previous.operation, operation])
                _require(c.fetchone() == (True,))
            receipt = Receipt(previous.subject, previous.epoch, version, operation)
        return receipt
    except (User.DoesNotExist, BasePatientProfile.DoesNotExist, NativeTokenError,
            ValidationError) as exc:
        raise CoordinationRefused("E16_COORDINATION_HOLD") from None


def witness_matches_receipt(receipt, witness):
    """Witness-only diagnostic; not a live source comparison and never a grant."""
    try:
        return witness.observe(receipt.subject) == (
            receipt.epoch, receipt.version, receipt.operation, False)
    except Exception:
        return False


# Explicit context-local fixture binding. No configuration can install it in a
# hosted request worker; no adapter or credential is provisioned by this module.
_qa_binding = ContextVar("e16_qa_binding", default=None)


def qa_requested():
    return "IAMINA_E16_COORDINATOR_QA" in os.environ or _qa_binding.get() is not None


@contextmanager
def bind_qa_producers(witness, confirm):
    _source_guard()
    _require(_qa_binding.get() is None and callable(confirm))
    token = _qa_binding.set((witness, confirm))
    try:
        yield
    finally:
        _qa_binding.reset(token)


def confirmed_producer(uid, kind, *, finish=None, **credential):
    """Native QA only: mutation commit, independent confirmation, then response.
    Any error is HOLD, never fall back to the uncoordinated route.
    """
    try:
        _source_guard()
        binding = _qa_binding.get()
        _require(binding is not None and kind in ("logout", "password", "reset"))
        witness, confirm = binding
        receipt = coordinate(uid, kind + ":" + uuid4().hex, witness=witness, **credential)
        _require(confirm(receipt) is True)
        # Recheck the current committed source and witness under source locks.
        # This is not an atomic cross-domain lease or admission decision.
        with transaction.atomic(durable=True):
            with connection.cursor() as c:
                c.execute("SET LOCAL lock_timeout='3s'")
                c.execute("SET LOCAL statement_timeout='8s'")
            user = get_user_model().objects.select_for_update().get(pk=uid, is_active=True)
            profile = BasePatientProfile.objects.select_for_update().get(patient_id=uid)
            _require(not profile.firebase_uid and profile.auth_token_version == receipt.version)
            _require(_projection(uid) == receipt and witness_matches_receipt(receipt, witness))
            return finish(user) if finish is not None else receipt
    except Exception:
        raise CoordinationRefused("E16_COORDINATION_HOLD") from None
