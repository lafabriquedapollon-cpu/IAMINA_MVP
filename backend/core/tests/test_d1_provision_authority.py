"""Real native WebAuthn and PostgreSQL one-shot provisioning qualification."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from django.db import IntegrityError, OperationalError, connection, connections, transaction
from django.test import override_settings

from core.d1_provision_authority import QualificationAuthority
from core.d1_vault_inventory import record_negative_observation
from core.d1_webauthn_identity import begin_assertion, finish_assertion
from core.d1_webauthn_verifier import WebAuthnRefused
from core.models import D1AccountBirth, D1ProvisionOperation, D1WebAuthnCeremony, D1WebAuthnCredential
from core.tests import test_d1_account_birth as birth
from core.tests import test_d1_webauthn_identity as wire

pytestmark = pytest.mark.django_db(transaction=True)
ORIGIN = birth.ORIGIN
PASSWORD = birth.PASSWORD


@pytest.fixture(autouse=True)
def isolated(settings):
    assert connection.vendor == "postgresql"
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    assert connection.settings_dict["NAME"] == "test_iamina_phase1_ci"
    connection.ensure_connection()
    assert 160000 <= connection.pg_version < 170000
    settings.IAMINA_D1_HTTP_MODE = "admission"
    settings.IAMINA_D1_WEB_ORIGIN = ORIGIN
    settings.IAMINA_D1_PROVISION_QUALIFICATION = True


@pytest.fixture
def authority():
    return QualificationAuthority(signing_key=ec.generate_private_key(ec.SECP256R1()),
                                  origin=ORIGIN)


def login(user):
    from django.test import Client
    import json
    response = Client().post("/api/v1/auth/login", secure=True, HTTP_ORIGIN=ORIGIN,
        data=json.dumps({"email": user.email, "password": PASSWORD}),
        content_type="application/json")
    assert response.status_code == 200
    return response.json()["access_token"]


def enrolled(user):
    from core.d1_webauthn_identity import begin_enrollment, finish_enrollment
    token = login(user)
    key = ec.generate_private_key(ec.SECP256R1())
    opts = begin_enrollment(token, PASSWORD, origin=ORIGIN)
    assert finish_enrollment(token, opts.ceremony_id, wire.registration(key, opts),
                             wire.assertion(key, opts), origin=ORIGIN)
    return token, key


@pytest.fixture
def account():
    user = birth.create()
    return user, *enrolled(user)


def reserve(authority, token, key):
    opts = authority.begin_reserve(token, PASSWORD)
    return authority.reserve(token, opts.ceremony_id, wire.assertion(key, opts, count=2))


def redeem(authority, token, key, envelope):
    opts = authority.begin_redeem(token, PASSWORD)
    return authority.redeem(token, opts.ceremony_id, wire.assertion(key, opts, count=3),
                            ticket=envelope["ticket"], signature=envelope["signature"])


def test_terminal_roundtrip_and_no_product_grant(authority, account):
    user, token, key = account
    envelope = reserve(authority, token, key)
    assert D1AccountBirth.objects.get(owner=user).provision_started
    row = D1ProvisionOperation.objects.get(owner=user)
    assert not row.redeemed and row.operation_id == envelope["operationId"]
    result = redeem(authority, token, key, envelope)
    assert set(result) == {"operationId", "qualificationRedeemed", "admissionAuthorized",
                           "receipt", "receiptSignature"}
    assert result["operationId"] == row.operation_id
    assert result["qualificationRedeemed"] is True and result["admissionAuthorized"] is False
    import hashlib
    import json
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    fields = json.loads(result["receipt"])
    ticket = json.loads(envelope["ticket"])
    credential = D1WebAuthnCredential.objects.get(owner=user)
    raw = bytes(credential.credential_id)
    spki = key.public_key().public_bytes(serialization.Encoding.DER,
                                        serialization.PublicFormat.SubjectPublicKeyInfo)
    assert fields[:6] == ["IAMINA-D1-NATIVE-PROVISION-QUALIFICATION-REDEEMED-V2", *ticket[1:6]]
    assert fields[6] == hashlib.sha256(len(raw).to_bytes(4,"big") + raw + spki).hexdigest()
    assert fields[7:10] == [ticket[6], row.operation_id, hashlib.sha256(envelope["ticket"].encode("ascii")).hexdigest()]
    assert fields[10] != ticket[7] and len(fields[10]) == 64
    assert ticket[9] <= fields[11] < fields[12] == ticket[10]
    sig = result["receiptSignature"]
    assert len(sig) == 64
    authority._key.public_key().verify(
        encode_dss_signature(int.from_bytes(sig[:32],"big"), int.from_bytes(sig[32:],"big")),
        result["receipt"].encode("ascii"), ec.ECDSA(hashes.SHA256()))
    row.refresh_from_db()
    assert row.redeemed and D1WebAuthnCredential.objects.get(owner=user).sign_count == 3
    for begin in (authority.begin_reserve, authority.begin_redeem):
        with pytest.raises(WebAuthnRefused):
            begin(token, PASSWORD)
    assert not D1WebAuthnCeremony.objects.exists()


def test_proof_scope_isolation_and_session_binding(authority, account):
    user, token, key = account
    opts = begin_assertion(token, PASSWORD, origin=ORIGIN)
    proof = wire.assertion(key, opts, count=2)
    with pytest.raises(WebAuthnRefused):
        authority.reserve(token, opts.ceremony_id, proof)
    assert finish_assertion(token, opts.ceremony_id, proof, origin=ORIGIN)
    opts = authority.begin_reserve(token, PASSWORD)
    proof = wire.assertion(key, opts, count=3)
    with pytest.raises(WebAuthnRefused):
        finish_assertion(token, opts.ceremony_id, proof, origin=ORIGIN)
    other_session = login(user)
    with pytest.raises(WebAuthnRefused):
        authority.reserve(other_session, opts.ceremony_id, proof)
    envelope = authority.reserve(token, opts.ceremony_id, proof)
    assert envelope["operationId"]
    with pytest.raises(WebAuthnRefused):
        authority.begin_redeem(other_session, PASSWORD)


def test_legacy_without_birth_and_default_disabled(authority):
    with override_settings(IAMINA_D1_HTTP_MODE="legacy"):
        user = birth.create("legacy")
    token, _key = enrolled(user)
    with pytest.raises(WebAuthnRefused):
        authority.begin_reserve(token, PASSWORD)
    with override_settings(IAMINA_D1_PROVISION_QUALIFICATION=False), pytest.raises(WebAuthnRefused):
        authority.begin_reserve(token, PASSWORD)
    assert not D1ProvisionOperation.objects.exists()


def test_negative_inventory_before_and_after_reservation(authority, account):
    user, token, key = account
    envelope = reserve(authority, token, key)
    opts = authority.begin_redeem(token, PASSWORD)
    record_negative_observation(user.pk, "legacy")
    with pytest.raises(WebAuthnRefused):
        authority.redeem(token, opts.ceremony_id, wire.assertion(key, opts, count=3),
                         ticket=envelope["ticket"], signature=envelope["signature"])
    row = D1ProvisionOperation.objects.get(owner=user)
    assert not row.redeemed and D1AccountBirth.objects.get(owner=user).held
    assert D1WebAuthnCredential.objects.get(owner=user).sign_count == 2


def test_no_reissue_even_if_reservation_row_deleted(authority, account):
    user, token, key = account
    reserve(authority, token, key)
    row = D1ProvisionOperation.objects.get(owner=user)
    fields = {f.name: getattr(row, f.name) for f in row._meta.fields
              if f.name not in ("id", "owner")}
    row.delete()
    assert D1AccountBirth.objects.get(owner=user).provision_started
    with pytest.raises(WebAuthnRefused):
        authority.begin_reserve(token, PASSWORD)
    with pytest.raises(IntegrityError), transaction.atomic():
        D1ProvisionOperation.objects.create(owner=user, **fields)
    with pytest.raises(IntegrityError), transaction.atomic():
        D1AccountBirth.objects.filter(owner=user).update(provision_started=False)
    assert not D1ProvisionOperation.objects.exists()


def test_tamper_and_wrong_issuer_refused_without_state_change(authority, account):
    user, token, key = account
    envelope = reserve(authority, token, key)
    opts = authority.begin_redeem(token, PASSWORD)
    proof = wire.assertion(key, opts, count=3)
    args = dict(ticket=envelope["ticket"], signature=envelope["signature"])
    for change in ({"ticket": args["ticket"]+" "}, {"signature": b"x"*64}):
        with pytest.raises(WebAuthnRefused):
            authority.redeem(token, opts.ceremony_id, proof, **{**args, **change})
    foreign = QualificationAuthority(signing_key=ec.generate_private_key(ec.SECP256R1()),
                                    origin=ORIGIN)
    with pytest.raises(WebAuthnRefused):
        foreign.redeem(token, opts.ceremony_id, proof, **args)
    assert not D1ProvisionOperation.objects.get(owner=user).redeemed
    assert D1WebAuthnCredential.objects.get(owner=user).sign_count == 2
    assert authority.redeem(token, opts.ceremony_id, proof, **args)["qualificationRedeemed"]


def test_counter_and_reservation_rollback_together(authority, account, monkeypatch):
    user, token, key = account
    opts = authority.begin_reserve(token, PASSWORD)
    proof = wire.assertion(key, opts, count=2)
    original = D1ProvisionOperation.save
    def fail(self, *args, **kwargs):
        original(self, *args, **kwargs)
        raise OperationalError("synthetic commit failure")
    with monkeypatch.context() as patch:
        patch.setattr(D1ProvisionOperation, "save", fail)
        with pytest.raises(WebAuthnRefused):
            authority.reserve(token, opts.ceremony_id, proof)
    assert not D1AccountBirth.objects.get(owner=user).provision_started
    assert not D1ProvisionOperation.objects.exists()
    assert D1WebAuthnCredential.objects.get(owner=user).sign_count == 1
    assert D1WebAuthnCeremony.objects.filter(owner=user).exists()
    assert authority.reserve(token, opts.ceremony_id, proof)["operationId"]


def test_concurrent_reserve_one_winner(authority, account):
    user, token, key = account
    opts = authority.begin_reserve(token, PASSWORD)
    proof = wire.assertion(key, opts, count=2)
    barrier = Barrier(2)
    def worker():
        try:
            barrier.wait(timeout=5)
            return bool(authority.reserve(token, opts.ceremony_id, proof)["operationId"])
        except WebAuthnRefused:
            return False
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        assert sorted(f.result(timeout=15) for f in futures) == [False, True]
    assert D1ProvisionOperation.objects.filter(owner=user).count() == 1
    assert D1AccountBirth.objects.get(owner=user).provision_started


def test_nonempty_rollback_refused_and_account_erasure(authority, account):
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.recorder import MigrationRecorder
    user, token, key = account
    reserve(authority, token, key)
    previous = ("core", "0028_d1_account_birth")
    current = ("core", "0029_d1_provision_operation")
    try:
        with pytest.raises(RuntimeError, match="nonempty operation state"):
            MigrationExecutor(connection).migrate([previous])
        assert current in MigrationRecorder(connection).applied_migrations()
        user.delete()
        assert not D1ProvisionOperation.objects.exists()
        assert not D1AccountBirth.objects.exists()
        MigrationExecutor(connection).migrate([previous])
        MigrationExecutor(connection).migrate([current])
        assert not D1ProvisionOperation.objects.exists()
    finally:
        if current not in MigrationRecorder(connection).applied_migrations():
            MigrationExecutor(connection).migrate([current])



def test_receipt_signature_failure_rolls_back_redemption(authority, account, monkeypatch):
    user, token, key = account
    envelope = reserve(authority, token, key)
    opts = authority.begin_redeem(token, PASSWORD)
    assertion = wire.assertion(key, opts, count=3)
    def fail(*args, **kwargs):
        raise OperationalError("synthetic signing failure")
    with monkeypatch.context() as patch:
        patch.setattr(authority, "_receipt", fail)
        with pytest.raises(WebAuthnRefused):
            authority.redeem(token, opts.ceremony_id, assertion,
                             ticket=envelope["ticket"], signature=envelope["signature"])
    assert not D1ProvisionOperation.objects.get(owner=user).redeemed
    assert D1WebAuthnCredential.objects.get(owner=user).sign_count == 2
    assert D1WebAuthnCeremony.objects.filter(owner=user).exists()
    result = authority.redeem(token, opts.ceremony_id, assertion,
                              ticket=envelope["ticket"], signature=envelope["signature"])
    assert result["qualificationRedeemed"] and not result["admissionAuthorized"]
    assert len(result["receiptSignature"]) == 64


def test_native_receipt_webcrypto_interop_no_legacy_grant(authority, account):
    """Real signed Django artifacts -> Node WebCrypto, never a product grant."""
    import base64
    import hashlib
    import json
    import subprocess
    from pathlib import Path
    from cryptography.hazmat.primitives import serialization

    user, token, key = account
    envelope = reserve(authority, token, key)
    result = redeem(authority, token, key, envelope)
    row = D1ProvisionOperation.objects.get(owner=user)
    credential = D1WebAuthnCredential.objects.get(owner=user)
    raw_id = bytes(credential.credential_id)
    spki = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    binding = hashlib.sha256(len(raw_id).to_bytes(4, "big") + raw_id + spki).hexdigest()
    issuer = authority._key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    # Independent test oracle from the committed DB row and enrolled public key.
    payload = {
        "issuerSpki": base64.b64encode(issuer).decode("ascii"),
        "ticket": envelope["ticket"], "ticketSignature": envelope["signature"].hex(),
        "receipt": result["receipt"], "receiptSignature": result["receiptSignature"].hex(),
        "qualificationRedeemed": result["qualificationRedeemed"],
        "admissionAuthorized": result["admissionAuthorized"],
        "expected": {
            "owner": user.pk, "profile": row.profile_anchor, "origin": ORIGIN,
            "session": row.session_digest, "credential": row.credential_digest,
            "binding": binding, "birth": row.birth_nonce, "operation": row.operation_id,
            "expires": int(row.expires_at.timestamp() * 1000),
        },
    }
    assert row.redeemed and result["admissionAuthorized"] is False
    root = Path(__file__).resolve().parents[3]
    run = subprocess.run(
        ["node", str(root / "frontend/tool/d1_native_receipt_interop_probe.mjs")],
        input=json.dumps(payload), text=True, capture_output=True,
        timeout=30, check=False,
    )
    assert run.returncode == 0, run.stderr[:1000]
    assert "D1_NATIVE_RECEIPT_INTEROP_PASS" in run.stdout


def test_native_django_receipt_virtual_prf_journal(authority, settings):
    """Internal qualification only: real Django issuer, virtual browser PRF.
    The pipe is not a product HTTP endpoint or an admission authority.
    """
    import base64
    import json
    import os
    import selectors
    import subprocess
    import time
    from pathlib import Path
    from cryptography.hazmat.primitives import serialization
    from django.test import Client
    from core.models import D1VaultInventory

    if os.environ.get("IAMINA_D1_NATIVE_BROWSER_CI") != "1":
        pytest.skip("explicit isolated CI only")
    assert os.environ.get("GITHUB_ACTIONS") == "true"
    assert os.environ.get("DATABASE_URL") == (
        "postgresql://postgres:postgres@127.0.0.1:5432/iamina_phase1_ci")
    settings.IAMINA_D1_WEBAUTHN_HTTP_ENABLED = True
    settings.AUTH_ABUSE_LIMITS = {"d1_probe_ip": (100, 600), "d1_probe_account": (100, 600)}
    user = birth.create()
    token = login(user)
    def b64(raw):
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    def decode(value):
        assert isinstance(value, str) and 0 < len(value) <= 45000
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        assert b64(raw) == value
        return raw
    def options(o):
        return {"ceremonyId": o.ceremony_id, "proofChallenge": b64(o.proof_challenge),
                "credentialId": b64(o.credential_id)}
    issuer = authority._key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    root = Path(__file__).resolve().parents[3]
    actions = ["enroll/begin", "enroll/finish", "reserve/begin", "reserve/finish",
               "redeem/begin", "redeem/finish"]
    seen = []
    envelope = None
    done = False
    with subprocess.Popen(["node", str(root / "frontend/tool/d1_native_receipt_journal_probe.cjs")],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None,
                          text=True, bufsize=1) as proc:
        try:
            def send(value):
                proc.stdin.write(json.dumps(value) + "\n")
                proc.stdin.flush()
            send({"origin": ORIGIN, "owner": user.pk, "token": token,
                  "password": PASSWORD, "issuerSpki": b64(issuer)})
            deadline = time.monotonic() + 90
            with selectors.DefaultSelector() as sel:
                sel.register(proc.stdout, selectors.EVENT_READ)
                for _ in range(7):
                    left = deadline - time.monotonic()
                    assert left > 0 and sel.select(left), "qualification relay timeout"
                    line = proc.stdout.readline(200000)
                    assert line and line.endswith("\n")
                    msg = json.loads(line)
                    if msg == {"done": True}:
                        done = True
                        break
                    assert set(msg) == {"action", "body"}
                    action, body = msg["action"], msg["body"]
                    assert len(seen) < len(actions) and action == actions[len(seen)]
                    seen.append(action)
                    assert type(body) is dict
                    if action.startswith("enroll/"):
                        response = Client().post("/api/v1/d1/webauthn/" + action,
                            secure=True, HTTP_ORIGIN=ORIGIN, HTTP_AUTHORIZATION="Bearer " + token,
                            data=json.dumps(body), content_type="application/json")
                        assert response.status_code == 200
                        answer = response.json()
                        assert answer["admissionAuthorized"] is False
                    elif action == "reserve/begin":
                        assert body == {}
                        answer = options(authority.begin_reserve(token, PASSWORD))
                    elif action == "reserve/finish":
                        assert set(body) == {"ceremonyId", "assertion"}
                        envelope = authority.reserve(token, body["ceremonyId"], decode(body["assertion"]))
                        answer = {**envelope, "signature": b64(envelope["signature"])}
                    elif action == "redeem/begin":
                        assert body == {}
                        answer = options(authority.begin_redeem(token, PASSWORD))
                    else:
                        assert set(body) == {"ceremonyId", "assertion"}
                        result = authority.redeem(token, body["ceremonyId"], decode(body["assertion"]),
                            ticket=envelope["ticket"], signature=envelope["signature"])
                        assert result["admissionAuthorized"] is False
                        answer = {**result, "receiptSignature": b64(result["receiptSignature"]),
                                  "signCount": D1WebAuthnCredential.objects.get(owner=user).sign_count}
                    send(answer)
            assert done and proc.wait(timeout=10) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
    assert seen == actions
    assert D1ProvisionOperation.objects.get(owner=user).redeemed
    assert D1AccountBirth.objects.get(owner=user).provision_started
    assert not D1WebAuthnCeremony.objects.exists()
    assert not D1VaultInventory.objects.exists()
    for begin in (authority.begin_reserve, authority.begin_redeem):
        with pytest.raises(WebAuthnRefused):
            begin(token, PASSWORD)
    print("D1_NATIVE_DJANGO_RECEIPT_JOURNAL_PASS: real issuer, virtual PRF, isolated journal, reload replay refused, no product admission")
