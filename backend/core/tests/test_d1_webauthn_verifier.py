"""Real ES256 signatures and WebAuthn wire objects; no mocked verifier."""
import base64
import hashlib
import json
import unittest
from dataclasses import replace

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from core.d1_webauthn_verifier import (
    WebAuthnRefused, verify_assertion, verify_enrollment,
)

ORIGIN = "https://iamina-web.example.invalid"
RP = "iamina-web.example.invalid"
CREATE = b"c" * 32
PROVE = b"p" * 32
NEXT = b"n" * 32
HANDLE = b"h" * 32
CID = b"synthetic-credential"


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def wire(value):
    return json.dumps(value, separators=(",", ":")).encode()


def client(typ, challenge, origin=ORIGIN, **extra):
    return wire({"type": typ, "challenge": b64(challenge),
                 "origin": origin, "crossOrigin": False, **extra})


def header(rp, flags, counter):
    return hashlib.sha256(rp.encode()).digest() + bytes([flags]) + counter.to_bytes(4, "big")


def envelope(cid, response):
    return wire({"id": b64(cid), "rawId": b64(cid), "type": "public-key",
                 "response": response})


class WebAuthnVerifierTest(unittest.TestCase):
    def setUp(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.other = ec.generate_private_key(ec.SECP256R1())
        point = self.key.public_key().public_numbers()
        self.cose = {1: 2, 3: -7, -1: 1, -2: point.x.to_bytes(32, "big"),
                     -3: point.y.to_bytes(32, "big")}

    def registration(self, *, cid=CID, inner=CID, challenge=CREATE, rp=RP,
                     flags=0x45, count=0, cose=None, data=None, fmt="none", tail=b""):
        auth = header(rp, flags, count) + bytes(16) + len(inner).to_bytes(2, "big")
        auth += inner + cbor2.dumps(self.cose if cose is None else cose) + tail
        return envelope(cid, {"clientDataJSON": b64(data or client("webauthn.create", challenge)),
                              "attestationObject": b64(cbor2.dumps(
                                  {"fmt": fmt, "attStmt": {}, "authData": auth}))})

    def assertion(self, *, challenge=PROVE, cid=CID, rp=RP, flags=5, count=1,
                  key=None, handle=HANDLE, data=None, tail=b""):
        raw = data or client("webauthn.get", challenge)
        auth = header(rp, flags, count) + tail
        sig = (key or self.key).sign(auth + hashlib.sha256(raw).digest(),
                                    ec.ECDSA(hashes.SHA256()))
        return envelope(cid, {"clientDataJSON": b64(raw), "authenticatorData": b64(auth),
                              "signature": b64(sig),
                              "userHandle": None if handle is None else b64(handle)})

    def enroll(self, registration=None, assertion=None, **kwargs):
        args = dict(create_challenge=CREATE, proof_challenge=PROVE,
                    origin=ORIGIN, user_handle=HANDLE)
        args.update(kwargs)
        return verify_enrollment(registration or self.registration(),
                                 assertion or self.assertion(), **args)

    def test_registered_key_and_counter(self):
        binding = self.enroll()
        self.assertEqual(binding.credential_id, CID)
        self.assertEqual(binding.sign_count, 1)
        self.assertEqual(cbor2.loads(binding.public_key), self.cose)
        self.assertEqual(verify_assertion(self.assertion(challenge=NEXT, count=2),
                                         challenge=NEXT, binding=binding), 2)

    def test_zero_counter_and_optional_user_handle(self):
        binding = self.enroll(assertion=self.assertion(count=0, handle=None))
        self.assertEqual(binding.sign_count, 0)
        self.assertEqual(verify_assertion(self.assertion(challenge=NEXT, count=0, handle=None),
                                         challenge=NEXT, binding=binding), 0)

    def test_enrollment_refuses_wrong_registration(self):
        for name, reg in [
            ("id mismatch", self.registration(inner=b"other")),
            ("challenge", self.registration(challenge=NEXT)),
            ("rp", self.registration(rp="other.example.invalid")),
            ("uv", self.registration(flags=0x41)),
            ("up", self.registration(flags=0x44)),
            ("flags", self.registration(flags=0x47)),
            ("curve", self.registration(cose={**self.cose, -1: 2})),
            ("algorithm", self.registration(cose={**self.cose, 3: -35})),
            ("trailing", self.registration(tail=b"\x00")),
            ("fmt", self.registration(fmt="packed")),
            ("cross origin", self.registration(data=client(
                "webauthn.create", CREATE, crossOrigin=True))),
        ]:
            with self.subTest(name=name), self.assertRaises(WebAuthnRefused):
                self.enroll(registration=reg)

    def test_enrollment_requires_distinct_signed_proof(self):
        for name, assertion in [
            ("wrong signing key", self.assertion(key=self.other)),
            ("wrong challenge", self.assertion(challenge=CREATE)),
            ("credential ID", self.assertion(cid=b"other")),
            ("wrong handle", self.assertion(handle=b"other")),
            ("invalid rp", self.assertion(rp="other.example.invalid")),
            ("no UV", self.assertion(flags=1)),
        ]:
            with self.subTest(name=name), self.assertRaises(WebAuthnRefused):
                self.enroll(assertion=assertion)
        with self.assertRaises(WebAuthnRefused):
            self.enroll(proof_challenge=CREATE, assertion=self.assertion(challenge=CREATE))

    def test_assertion_refuses_replay_origin_and_corruption(self):
        binding = self.enroll()
        for name, assertion in [
            ("replay", self.assertion(challenge=NEXT, count=1)),
            ("counter rollback", self.assertion(challenge=NEXT, count=0)),
            ("wrong challenge", self.assertion(count=2)),
            ("wrong key", self.assertion(challenge=NEXT, count=2, key=self.other)),
            ("wrong id", self.assertion(challenge=NEXT, count=2, cid=b"other")),
            ("wrong handle", self.assertion(challenge=NEXT, count=2, handle=b"other")),
            ("wrong origin", self.assertion(count=2, data=client(
                "webauthn.get", NEXT, origin="https://evil.example.invalid"))),
            ("cross origin", self.assertion(count=2, data=client(
                "webauthn.get", NEXT, crossOrigin=True))),
            ("top origin", self.assertion(count=2, data=client(
                "webauthn.get", NEXT, topOrigin=ORIGIN))),
            ("string cross origin", self.assertion(count=2, data=client(
                "webauthn.get", NEXT, crossOrigin="false"))),
            ("duplicate", self.assertion(count=2, data=client(
                "webauthn.get", NEXT)[:-1] + b',"origin":"https://evil.example.invalid"}')),
            ("trailing", self.assertion(challenge=NEXT, count=2, tail=b"\x00")),
            ("attested data flag", self.assertion(challenge=NEXT, count=2, flags=0x45)),
            ("bad backup flags", self.assertion(challenge=NEXT, count=2, flags=0x15)),
            ("no presence", self.assertion(challenge=NEXT, count=2, flags=4)),
        ]:
            with self.subTest(name=name), self.assertRaises(WebAuthnRefused):
                verify_assertion(assertion, challenge=NEXT, binding=binding)
        with self.assertRaises(WebAuthnRefused):
            verify_assertion(self.assertion(challenge=NEXT, count=2), challenge=NEXT,
                             binding=replace(binding, origin=ORIGIN + "/"))

    def test_extensions_parsed_but_do_not_confer_prf_or_attestation(self):
        binding = self.enroll(registration=self.registration(flags=0xc5,
                              tail=cbor2.dumps({"example": True})),
                              assertion=self.assertion(flags=0x85,
                              tail=cbor2.dumps({"example": True})))
        self.assertEqual(binding.sign_count, 1)
        self.assertFalse(hasattr(binding, "admission_authorized"))
        self.assertFalse(hasattr(binding, "attestation_verified"))
        self.assertFalse(hasattr(binding, "prf"))
        with self.assertRaises(WebAuthnRefused):
            verify_assertion(self.assertion(challenge=NEXT, count=2, flags=0x85,
                             tail=b"\xa2\x61a\xf5\x61a\xf4"), challenge=NEXT, binding=binding)


if __name__ == "__main__":
    unittest.main()
