"""Remove only the known hosted-review cleanup suffix from isolated CI artifacts.

This is not a production PWA build transformation. Fail closed on source or
compiled suffix drift. The browser and server guards remain independently active.
"""
import hashlib
from pathlib import Path
import sys

ANCHOR = "const IAMINA_HOSTED_REVIEW ="
LOADER = "_flutter.loader.load({config:{fontFallbackBaseUrl:new URL('assets/engine-font-fallback/',document.baseURI).href}});"
MARKER = "// H4_ISOLATED_QUALIFICATION_NO_SW_STARTUP"
CONTROLLER_GATE = (
    "if (navigator.serviceWorker?.controller != null) "
    "{ throw new Error('IAMINA_CUTOVER_CONTROLLED_DOCUMENT_REFUSED'); }"
)



def strip_startup(compiled, source):
    assert source.count(ANCHOR) == 1, "SW source anchor drift"
    assert compiled.count(ANCHOR) == 1, "SW compiled anchor drift"
    assert compiled.count(LOADER) == 1 and MARKER not in compiled
    suffix = source[source.index(ANCHOR):]
    assert "navigator.serviceWorker" in suffix
    assert "cleanupHostedReviewCaches" in suffix
    assert ".register(" not in suffix
    assert "release_probe=" not in suffix
    prefix, actual = compiled.split(ANCHOR, 1)
    assert (ANCHOR + actual).rstrip() == suffix.rstrip(), "SW suffix differs from tracked source"
    assert prefix.rstrip().endswith(LOADER), "Unexpected code between loader and SW startup"
    # Refuse before the generated loader can fetch/execute main.dart.js.
    # Do not unregister, clear caches, or try to escape an existing controller.
    # This only gates the received artifact; it cannot revoke a legacy page
    # that serves different bootstrap bytes or runs offline.
    assert CONTROLLER_GATE not in prefix, "duplicate controller gate"
    return prefix.replace(LOADER, CONTROLLER_GATE + "\n" + LOADER, 1) + MARKER + "\n"


def prepare(target, template):
    bootstrap = Path(target) / "flutter_bootstrap.js"
    source = Path(template).read_text(encoding="utf-8")
    original = bootstrap.read_text(encoding="utf-8")
    edited = strip_startup(original, source)
    bootstrap.write_text(edited, encoding="utf-8")
    print("H4_ISOLATED_SW_STARTUP_REMOVED", Path(target).name,
          hashlib.sha256(original.encode()).hexdigest(),
          hashlib.sha256(edited.encode()).hexdigest(), flush=True)


if __name__ == "__main__":
    assert len(sys.argv) == 4
    for target in sys.argv[1:3]:
        prepare(target, sys.argv[3])
