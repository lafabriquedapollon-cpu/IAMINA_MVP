"""Fail-closed early reproduction of the two observed UX regressions."""
import hashlib
import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright
from d2_guest_ui_fue import PROOF, serve, visit_remaining

root = Path(os.environ["D2_AFTER_WEB"]).resolve()
PROOF.mkdir(parents=True, exist_ok=True)
results = []
with sync_playwright() as pw, serve(root) as origin:
    for engine, case in (("webkit", "pointer-guide"), ("chromium", "barriers")):
        with getattr(pw, engine).launch(headless=True) as browser:
            result = visit_remaining(browser, origin, case, "fr", (390, 844), require_brand=True)
            result.update(engine=engine, browser_version=browser.version,
                          source_sha=os.environ["EXPECTED_SHA"],
                          build_sha256=hashlib.sha256((root/"main.dart.js").read_bytes()).hexdigest())
            results.append(result)
            (PROOF/"ux-regression-preflight.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
            print("UX_REGRESSION_PREFLIGHT", engine, case, result["result"],
                  result.get("error", ""), result["blocked_requests"], flush=True)
assert len(results) == 2 and all(r["result"]=="PASS" for r in results), "UX regression preflight incomplete"
