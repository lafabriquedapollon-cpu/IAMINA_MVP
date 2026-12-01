"""Stage the one attested public fallback font for the isolated QA build.

No patient data, browser network access, or production bootstrap changes.
The URL is recovered only from the pinned Flutter SDK's static registry,
by matching the previously recorded SHA-256 of its URL path.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import urllib.request

SDK = Path(os.environ["RUNNER_TEMP"]) / "flutter"
ROOT = Path(os.environ["RUNNER_TEMP"]) / "d9-a-web"
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d9-a-proof"
REGISTRY = SDK / "engine/src/flutter/lib/web_ui/lib/src/engine/font_fallback_data.dart"
PATH_DIGEST = "ecf64eb5fc71b541c9cd1d82fa2ba3086a57464162d3c47d2c4fab58c2bfbb22"
LIMIT = 8 * 1024 * 1024

registry_bytes = REGISTRY.read_bytes()
matches = []
for family, suffix in re.findall(
    r"NotoFont\(\s*'([^']+)'\s*,\s*'([^']+)'\s*,?\s*\)",
    registry_bytes.decode("utf-8"),
):
    if hashlib.sha256(("/s/" + suffix).encode()).hexdigest() == PATH_DIGEST:
        matches.append((family, suffix))
assert len(matches) == 1, ("static fallback registry match count", len(matches))
family, suffix = matches[0]
assert re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)+\.(?:woff2|ttf)", suffix)
assert all(part not in (".", "..") for part in suffix.split("/"))
url = "https://fonts.gstatic.com/s/" + suffix

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Unexpected static font redirect")

opener = urllib.request.build_opener(NoRedirect)
req = urllib.request.Request(url, headers={"User-Agent": "IAMINA-synthetic-font-build"})
with opener.open(req, timeout=30) as response:
    assert response.status == 200 and response.geturl() == url
    data = response.read(LIMIT + 1)
assert 12 < len(data) <= LIMIT
if suffix.endswith(".woff2"):
    assert data[:4] == b"wOF2"
    assert struct.unpack_from(">I", data, 8)[0] == len(data)
else:
    assert data[:4] in (b"\x00\x01\x00\x00", b"OTTO")
out = ROOT / "qa-font-fallback" / suffix
assert out.resolve().is_relative_to(ROOT.resolve())
out.parent.mkdir(parents=True, exist_ok=True)
out.write_bytes(data)
bootstrap = ROOT / "flutter_bootstrap.js"
source = bootstrap.read_text(encoding="utf-8")
old = "_flutter.loader.load();"
assert source.count(old) == 1
source = source.replace(old, '_flutter.loader.load({config:{fontFallbackBaseUrl:"./qa-font-fallback/"}});')
bootstrap.write_text(source, encoding="utf-8")
PROOF.mkdir(exist_ok=True)
receipt = {
    "source_sha": os.environ["EXPECTED_SHA"],
    "flutter_sha": "cc0734ac716fbb8b90f3f9db8020958b1553afa7",
    "registry_sha256": hashlib.sha256(registry_bytes).hexdigest(),
    "family": family,
    "public_build_time_url": url,
    "url_path_sha256": PATH_DIGEST,
    "font_sha256": hashlib.sha256(data).hexdigest(),
    "font_bytes": len(data),
    "local_path": "qa-font-fallback/" + suffix,
    "bootstrap_sha256": hashlib.sha256(bootstrap.read_bytes()).hexdigest(),
    "runtime_external_access": False,
}
(PROOF / "font-preparation.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
print("D9A_LOCAL_FONT_PREPARED", json.dumps(receipt), flush=True)
