"""D1 server WebAuthn ceremony verification, without admission authority.

The caller MUST load expected challenges, origin and user handle from trusted
server state and consume the challenge/update the counter in one transaction.
Registration plus assertion proves possession of the enrolled key, not hardware
attestation, PRF support, account freshness, migration eligibility or a lease.
Never use this module alone to grant access to a vault.
"""
import base64
import io
import json
import re
import secrets
from dataclasses import dataclass
from urllib.parse import urlsplit

import cbor2
from webauthn import verify_authentication_response, verify_registration_response
from webauthn.helpers.cose import COSEAlgorithmIdentifier

_B64 = re.compile(r"[A-Za-z0-9_-]+")
_HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?")


class WebAuthnRefused(Exception):
    """Stable refusal; never expose authenticator data or parser errors."""


def _require(ok):
    if not ok:
        raise WebAuthnRefused("D1_WEBAUTHN_REFUSED")


def _unique(pairs):
    result = {}
    for k, v in pairs:
        _require(k not in result)
        result[k] = v
    return result


def _bad_constant(_value):
    raise WebAuthnRefused("D1_WEBAUTHN_REFUSED")


def _json(raw, maximum):
    _require(type(raw) is bytes and 0 < len(raw) <= maximum)
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                     parse_constant=_bad_constant)
    _require(type(obj) is dict)
    return obj


def _b64(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode(value, maximum):
    _require(type(value) is str and 0 < len(value) <= (maximum * 4 + 2) // 3
             and _B64.fullmatch(value) is not None)
    raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    _require(0 < len(raw) <= maximum and _b64(raw) == value)
    return raw


def _origin(value):
    _require(type(value) is str and value.isascii() and 0 < len(value) <= 255)
    u = urlsplit(value)
    host = u.hostname or ""
    _require(u.scheme == "https" and _HOST.fullmatch(host) is not None
             and "." in host and not u.username and not u.password and u.port is None
             and value == "https://" + host)
    return host


def _challenge(value):
    _require(type(value) is bytes and len(value) == 32)


def _client(value, *, typ, origin, challenge):
    raw = _decode(value, 8192)
    obj = _json(raw, 8192)
    _require(obj.get("type") == typ and obj.get("origin") == origin
             and obj.get("challenge") == _b64(challenge)
             and obj.get("crossOrigin", False) is False and "topOrigin" not in obj
             and "tokenBinding" not in obj)
    return raw


def _cbor(stream):
    return cbor2.CBORDecoder(stream, max_depth=16, allow_indefinite=False,
                             allow_duplicate_keys=False).decode()


def _one_cbor(raw):
    stream = io.BytesIO(raw)
    obj = _cbor(stream)
    _require(not stream.read(1))
    return obj


def _cose(obj):
    _require(type(obj) is dict and all(type(k) is int for k in obj)
             and set(obj) == {1, 3, -1, -2, -3}
             and all(type(obj[k]) is int for k in (1, 3, -1))
             and obj[1] == 2 and obj[3] == -7 and obj[-1] == 1
             and all(type(obj[k]) is bytes and len(obj[k]) == 32 for k in (-2, -3)))


def _auth_data(raw, *, create, cid=None):
    _require(type(raw) is bytes and 37 <= len(raw) <= 4096)
    flags = raw[32]
    _require(flags & 5 == 5 and not flags & 0x22
             and (not flags & 0x10 or flags & 8)
             and bool(flags & 0x40) is create)
    if create:
        _require(len(raw) >= 55)
        size = int.from_bytes(raw[53:55], "big")
        _require(0 < size <= 1024 and len(raw) > 55 + size
                 and raw[55:55 + size] == cid)
        stream = io.BytesIO(raw[55 + size:])
        cose = _cbor(stream)
        _cose(cose)
    else:
        stream = io.BytesIO(raw[37:])
        cose = None
    if flags & 0x80:
        _require(type(_cbor(stream)) is dict)
    _require(not stream.read(1))
    return cose


def _credential(raw, *, create):
    obj = _json(raw, 32768)
    _require(set(obj) == {"id", "rawId", "type", "response"}
             and obj["type"] == "public-key" and obj["id"] == obj["rawId"])
    cid = _decode(obj["id"], 1024)
    response = obj["response"]
    _require(type(response) is dict)
    if create:
        _require(set(response) == {"clientDataJSON", "attestationObject"})
    else:
        required = {"clientDataJSON", "authenticatorData", "signature"}
        _require(set(response) in (required, required | {"userHandle"}))
    return obj, cid, response


@dataclass(frozen=True, slots=True)
class CredentialBinding:
    """Store only after successful two-ceremony verification under owner lock."""
    origin: str
    credential_id: bytes
    public_key: bytes
    user_handle: bytes
    sign_count: int


def _verify_assertion(raw, *, challenge, binding):
    _require(type(binding) is CredentialBinding)
    rp = _origin(binding.origin)
    _challenge(challenge)
    _challenge(binding.user_handle)
    _require(type(binding.credential_id) is bytes and 0 < len(binding.credential_id) <= 1024
             and type(binding.public_key) is bytes and 0 < len(binding.public_key) <= 256
             and type(binding.sign_count) is int and 0 <= binding.sign_count <= 0xffffffff)
    _cose(_one_cbor(binding.public_key))
    obj, cid, response = _credential(raw, create=False)
    _require(secrets.compare_digest(cid, binding.credential_id))
    _client(response["clientDataJSON"], typ="webauthn.get",
            origin=binding.origin, challenge=challenge)
    auth = _decode(response["authenticatorData"], 4096)
    _auth_data(auth, create=False)
    _decode(response["signature"], 80)
    handle = response.get("userHandle")
    if handle is not None:
        _require(secrets.compare_digest(_decode(handle, 64), binding.user_handle))
    verified = verify_authentication_response(
        credential=obj, expected_challenge=challenge, expected_rp_id=rp,
        expected_origin=binding.origin, credential_public_key=binding.public_key,
        credential_current_sign_count=binding.sign_count, require_user_verification=True)
    _require(verified.user_verified is True and verified.credential_id == cid)
    return verified.new_sign_count


def verify_assertion(raw, *, challenge, binding):
    """Return verified counter, not authority. Caller must persist under lock."""
    try:
        return _verify_assertion(raw, challenge=challenge, binding=binding)
    except Exception:
        raise WebAuthnRefused("D1_WEBAUTHN_REFUSED") from None


def verify_enrollment(registration, assertion, *, create_challenge, proof_challenge,
                      origin, user_handle, diagnostic=False):
    """Require no-attestation registration AND a distinct signed assertion."""
    stage = "D1_WA_ENROLL_VERIFY_SERVER_CHALLENGES"
    try:
        rp = _origin(origin)
        _challenge(create_challenge)
        _challenge(proof_challenge)
        _challenge(user_handle)
        _require(create_challenge != proof_challenge)
        stage = "D1_WA_ENROLL_VERIFY_REGISTRATION_ENVELOPE"
        obj, cid, response = _credential(registration, create=True)
        stage = "D1_WA_ENROLL_VERIFY_CLIENT_CHALLENGE"
        _client(response["clientDataJSON"], typ="webauthn.create",
                origin=origin, challenge=create_challenge)
        stage = "D1_WA_ENROLL_VERIFY_ATTESTATION_CBOR"
        attestation = _one_cbor(_decode(response["attestationObject"], 8192))
        _require(type(attestation) is dict
                 and set(attestation) == {"fmt", "attStmt", "authData"}
                 and attestation["fmt"] == "none" and attestation["attStmt"] == {})
        stage = "D1_WA_ENROLL_VERIFY_AUTH_DATA"
        cose = _auth_data(attestation["authData"], create=True, cid=cid)
        stage = "D1_WA_ENROLL_VERIFY_REGISTRATION_LIBRARY"
        verified = verify_registration_response(
            credential=obj, expected_challenge=create_challenge,
            expected_rp_id=rp, expected_origin=origin, require_user_presence=True,
            require_user_verification=True,
            supported_pub_key_algs=[COSEAlgorithmIdentifier.ECDSA_SHA_256])
        stage = "D1_WA_ENROLL_VERIFY_REGISTRATION_POSTCONDITION"
        _require(verified.user_verified is True and verified.credential_id == cid
                 and _one_cbor(verified.credential_public_key) == cose)
        binding = CredentialBinding(origin, cid, verified.credential_public_key,
                                    user_handle, verified.sign_count)
        stage = "D1_WA_ENROLL_VERIFY_ASSERTION"
        counter = _verify_assertion(assertion, challenge=proof_challenge, binding=binding)
        return CredentialBinding(origin, cid, binding.public_key, user_handle, counter)
    except Exception:
        if diagnostic is True:
            try:
                print(stage, flush=True)
            except Exception:
                pass
        raise WebAuthnRefused("D1_WEBAUTHN_REFUSED") from None
