"""Exact protected Review TLS policy; no ambient override or network fallback."""
import hashlib
import os
import stat
from pathlib import Path

NATIVE_TLS_APPROVED = True
POLICY_PATH = "/var/task/scripts/d1-openssl.cnf"
POLICY_SHA256 = "8db765b45d28352c93ca8ddf1b73e8c29942cfe6ce33d137660eedd460145f56"
TLS_CIPHERS = "ECDHE+AESGCM:ECDHE+CHACHA20:DHE+AESGCM:DHE+CHACHA20:@SECLEVEL=2"
_FORBIDDEN = frozenset(("SSL_CERT_FILE","SSL_CERT_DIR","OPENSSL_CONF_INCLUDE",
                        "OPENSSL_MODULES","OPENSSL_ENGINES"))


def _deny(marker):
    print(marker, flush=True)
    raise ValueError("IAMINA protected TLS policy refused")


def assert_protected_tls_policy():
    # The Vercel branch-scoped variable must be present before interpreter
    # startup. Never mutate it after any provider/OpenSSL import.
    if (os.environ.get("VERCEL") != "1"
            or os.environ.get("VERCEL_ENV") != "preview"
            or os.environ.get("VERCEL_PROJECT_ID") != "prj_Pn9FnyconF3h2w9gOU74iV98kJoU"
            or os.environ.get("IAMINA_D1_REGISTRATION_HTTP_ENABLED") != "1"
            or os.environ.get("IAMINA_D1_NATIVE_REVIEW_ENABLED") != "1"
            or NATIVE_TLS_APPROVED is not True):
        _deny("D1_TLS_POLICY_TARGET_REFUSED")
    if any(k.startswith("PG") or k in _FORBIDDEN or k == "SSLKEYLOGFILE"
           or (k.startswith("OPENSSL_") and k != "OPENSSL_CONF") for k in os.environ):
        _deny("D1_TLS_POLICY_OVERRIDE_REFUSED")
    supplied = os.environ.get("OPENSSL_CONF")
    if supplied != POLICY_PATH:
        # Bounded fixed classes only: no raw environment value, no probing.
        if supplied is None:
            marker = "ABSENT"
        elif supplied == "":
            marker = "EMPTY"
        elif supplied == "/dev/null":
            marker = "DEV_NULL"
        else:
            marker = "OTHER"
        _deny("D1_TLS_POLICY_PRESTART_"+marker)
    try:
        path = Path(POLICY_PATH)
        if path.resolve(strict=True) != path or path.is_symlink():
            _deny("D1_TLS_POLICY_FILE_REFUSED")
        for item in (path, path.parent, path.parent.parent):
            info = item.stat()
            if info.st_uid not in {0,os.geteuid()} or info.st_mode & 0o022:
                _deny("D1_TLS_POLICY_FILE_REFUSED")
        before = path.stat()
        if not stat.S_ISREG(before.st_mode) or before.st_size != 310:
            _deny("D1_TLS_POLICY_FILE_REFUSED")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if ((before.st_dev,before.st_ino,before.st_size) != (info.st_dev,info.st_ino,info.st_size)
                    or info.st_uid not in {0,os.geteuid()} or info.st_mode & 0o022
                    or not stat.S_ISREG(info.st_mode)):
                _deny("D1_TLS_POLICY_FILE_REFUSED")
            raw = os.read(fd, 311)
        finally:
            os.close(fd)
        if len(raw)!=310 or hashlib.sha256(raw).hexdigest()!=POLICY_SHA256:
            _deny("D1_TLS_POLICY_FILE_REFUSED")
    except (OSError, RuntimeError):
        _deny("D1_TLS_POLICY_FILE_REFUSED")
    # This runtime check corroborates the effective TLS policy, without
    # claiming it proves the provider's initialization order.
    import ssl
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if (context.minimum_version < ssl.TLSVersion.TLSv1_2
            or context.security_level < 2 or not ssl.HAS_TLSv1_3
            or context.verify_mode != ssl.CERT_REQUIRED or not context.check_hostname):
        _deny("D1_TLS_POLICY_CONTEXT_REFUSED")
    print("D1_TLS_POLICY_PIN_OK", flush=True)


def jwks_context(ca):
    import ssl
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.set_ciphers(TLS_CIPHERS)
    context.verify_mode = ssl.CERT_REQUIRED
    context.check_hostname = True
    context.load_verify_locations(cafile=ca)
    if (context.security_level < 2 or not ssl.HAS_TLSv1_3
            or context.verify_mode != ssl.CERT_REQUIRED or not context.check_hostname):
        _deny("D1_TLS_POLICY_JWKS_REFUSED")
    return context

_TLS12_CIPHERS = frozenset((
    "ECDHE-ECDSA-AES256-GCM-SHA384","ECDHE-RSA-AES256-GCM-SHA384",
    "ECDHE-ECDSA-AES128-GCM-SHA256","ECDHE-RSA-AES128-GCM-SHA256",
    "ECDHE-ECDSA-CHACHA20-POLY1305","ECDHE-RSA-CHACHA20-POLY1305",
    "DHE-DSS-AES256-GCM-SHA384","DHE-RSA-AES256-GCM-SHA384",
    "DHE-DSS-AES128-GCM-SHA256","DHE-RSA-AES128-GCM-SHA256",
    "DHE-RSA-CHACHA20-POLY1305",
))
_TLS13_CIPHERS = frozenset((
    "TLS_AES_256_GCM_SHA384","TLS_CHACHA20_POLY1305_SHA256","TLS_AES_128_GCM_SHA256",
))


def negotiated_tls_ok(info):
    # libpq may link a different OpenSSL: corroborate the negotiated protocol
    # and cipher before application queries; this is not a pre-handshake proof.
    try:
        if not info.ssl_in_use:
            return False
        protocol = info.ssl_attribute("protocol")
        cipher = info.ssl_attribute("cipher")
        return ((protocol == "TLSv1.2" and cipher in _TLS12_CIPHERS)
                or (protocol == "TLSv1.3" and cipher in _TLS13_CIPHERS))
    except Exception:
        return False
