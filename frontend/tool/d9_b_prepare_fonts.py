"""Stage six attested static fallback resources for isolated QA only.
Resolve only observed path digests against the pinned SDK registry.
No patient input, browser egress, or production bootstrap changes.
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
REGISTRY_SHA = "943175bcbce99ea2655d021008fa75dbcced31e5ee207203bada3d133e46e887"
EXPECTED = (
    ("/s/", "ecf64eb5fc71b541c9cd1d82fa2ba3086a57464162d3c47d2c4fab58c2bfbb22",
     "1880e91255718a7d7b4587a5525bc46b2e37b32d788850f09cc1bdf2ffd74851"),
    ("/qa-font-fallback/", "084b51064b5864d53467a6c88915a9af29da79514ab7f034b3d318e655a22b48",
     "08202e258ea583254c036cff46a7077bb5af4f82c41a6c0a6775f6e44d99f1aa"),
    ("/qa-font-fallback/", "015a7409a30a4b7b9652c1653287223b7338eb9c9db21468e22c1f9f8b82692a",
     "e4b7e47d39dc977a198121b39c448c698a5ccb33f14a48d945e25d122f6904e8"),
    ("/qa-font-fallback/", "c0a7d556f8a9ac7c7380827a94a9d5dde570837ad046e98e4a20094836b881c6",
     "53251baf8845f9b2c35517a8d157b76aa80ab871fa9848ff2374c7f5f0e4ef97"),
    ("/qa-font-fallback/", "433e5fdd5ffd993a78ce7b5895118216e5dcc4c2825d69bceac1b4166a86d17e",
     "928e12b560823ba9fe0de01abbdbf35c40fb4c4f27700d4b27b884240df84e1a"),
    ("/qa-font-fallback/", "67e864200c640522db7faa639756473c84566ad2ffe6208b414ba5e9ec817e3e",
     "ff36706720fd0d853059b1025d7d0928fa71d9eba8fd2a4afe86191fc3657eef"),
)
LIMIT = 8 * 1024 * 1024
registry_bytes = REGISTRY.read_bytes()
assert hashlib.sha256(registry_bytes).hexdigest() == REGISTRY_SHA
entries = re.findall(
    r"NotoFont\(\s*'([^']+)'\s*,\s*'([^']+)'\s*,?\s*\)",
    registry_bytes.decode("utf-8"),
)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Unexpected static font redirect")

opener = urllib.request.build_opener(NoRedirect)
resolved = []
for prefix, path_digest, pinned in EXPECTED:
    matches = [(family, suffix) for family, suffix in entries
               if hashlib.sha256((prefix + suffix).encode()).hexdigest() == path_digest]
    assert len(matches) == 1, ("static fallback registry match count", path_digest, len(matches))
    family, suffix = matches[0]
    assert re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)+\.(?:woff2|ttf)", suffix)
    assert all(part not in (".", "..") for part in suffix.split("/"))
    resolved.append((family, suffix, prefix, path_digest, pinned))
assert len({suffix for _, suffix, _, _, _ in resolved}) == len(EXPECTED)
fonts = []
total = 0
for family, suffix, prefix, path_digest, pinned in resolved:
    url = "https://fonts.gstatic.com/s/" + suffix
    req = urllib.request.Request(url, headers={"User-Agent": "IAMINA-synthetic-font-build"})
    with opener.open(req, timeout=30) as response:
        assert response.status == 200 and response.geturl() == url
        data = response.read(LIMIT + 1)
    assert 12 < len(data) <= LIMIT
    total += len(data)
    assert total <= len(EXPECTED) * LIMIT
    if suffix.endswith(".woff2"):
        assert data[:4] == b"wOF2"
        assert struct.unpack_from(">I", data, 8)[0] == len(data)
    else:
        assert data[:4] in (b"\x00\x01\x00\x00", b"OTTO")
    digest = hashlib.sha256(data).hexdigest()
    assert pinned is not None and digest == pinned, ("font integrity mismatch", family)
    out = ROOT / "qa-font-fallback" / suffix
    assert out.resolve().is_relative_to(ROOT.resolve())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    fonts.append({
        "family": family,
        "public_build_time_url": url,
        "observed_path_prefix": prefix,
        "observed_path_sha256": path_digest,
        "font_sha256": digest,
        "font_bytes": len(data),
        "digest_pinned": pinned is not None,
        "local_path": "qa-font-fallback/" + suffix,
    })
bootstrap = ROOT / "flutter_bootstrap.js"
source = bootstrap.read_text(encoding="utf-8")
old = "_flutter.loader.load();"
assert source.count(old) == 1
source = source.replace(old, '_flutter.loader.load({config:{fontFallbackBaseUrl:"./qa-font-fallback/"}});')
if os.environ.get("D9B_PHASE") == "1":
    # Preserve the Apple CPU rasterizer and stage its fallback locally too.
    apple = "_flutter.loader.load({config: {canvasKitForceCpuOnly: true}});"
    assert source.count(apple) == 1
    source = source.replace(apple, '_flutter.loader.load({config: {canvasKitForceCpuOnly: true,fontFallbackBaseUrl:"./qa-font-fallback/"}});')
bootstrap.write_text(source, encoding="utf-8")
PROOF.mkdir(exist_ok=True)
receipt = {
    "source_sha": os.environ["EXPECTED_SHA"],
    "flutter_sha": "cc0734ac716fbb8b90f3f9db8020958b1553afa7",
    "registry_sha256": REGISTRY_SHA,
    "fonts": fonts,
    "bootstrap_sha256": hashlib.sha256(bootstrap.read_bytes()).hexdigest(),
    "runtime_external_access": False,
}
(PROOF / "font-preparation.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
print("D9B_LOCAL_FONTS_PREPARED", json.dumps(receipt), flush=True)
