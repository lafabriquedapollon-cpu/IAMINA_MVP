"""W01 config guard regression: negative mutations must fail closed."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from sys import path as sys_path

ROOT = Path(__file__).resolve().parents[2]
sys_path.insert(0, str(ROOT / "scripts"))
from check_web_topology_contract import check_web_topology  # noqa: E402


class W01WebTopologyContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for rel in [
            "frontend/vercel.json",
            "backend/vercel.json",
            "vercel.json",
            "backend/api/index.py",
            "frontend/vercel_build.sh",
            "frontend/api/index.js",
        ]:
            destination = self.root / rel
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, destination)

    def _edit_json(self, rel: str, change) -> None:
        path = self.root / rel
        config = json.loads(path.read_text(encoding="utf-8"))
        change(config)
        path.write_text(json.dumps(config), encoding="utf-8")

    def test_all_manifests_pass_with_no_deploy(self) -> None:
        self.assertEqual(check_web_topology(self.root), [])

    def test_accidental_frontend_git_deployment_is_blocked(self) -> None:
        self._edit_json("frontend/vercel.json", lambda cfg: cfg["git"].update(deploymentEnabled=True))
        self.assertTrue(any("frontend/vercel.json" in e for e in check_web_topology(self.root)))

    def test_missing_backend_function_fails_closed(self) -> None:
        self._edit_json("backend/vercel.json", lambda cfg: cfg.pop("functions"))
        self.assertTrue(any("Django WSGI" in e for e in check_web_topology(self.root)))

    def test_frontend_build_must_not_embed_db_secret(self) -> None:
        with (self.root / "frontend/vercel_build.sh").open("a", encoding="utf-8") as f:
            f.write("\nDATABASE_URL=should_never_be_here\n")
        self.assertTrue(any("SQL credentials" in e for e in check_web_topology(self.root)))

    def test_same_origin_bridge_route_must_precede_spa(self) -> None:
        self._edit_json("frontend/vercel.json", lambda cfg: cfg["rewrites"].reverse())
        self.assertTrue(any("API relay" in e for e in check_web_topology(self.root)))

    def test_missing_oidc_bridge_fails_closed(self) -> None:
        entry = self.root / "frontend/api/index.js"
        entry.write_text("unsafe placeholder", encoding="utf-8")
        self.assertTrue(any("OIDC API bridge" in e for e in check_web_topology(self.root)))

    def test_protected_dev_rejects_legacy_origin_and_enabled_admission(self) -> None:
        path = self.root / "frontend/vercel_build.sh"
        original = path.read_text(encoding="utf-8")
        mutations = (
            ("https://iamina-dev-unrouted.invalid", "https://iamina-certified.vercel.app"),
            ("IAMINA_D1_CUTOVER_CANDIDATE=true", "IAMINA_D1_CUTOVER_CANDIDATE=false"),
            ("IAMINA_D1_SYNTHETIC_ENTRY=false", "IAMINA_D1_SYNTHETIC_ENTRY=true"),
            ("IAMINA_D2_GUEST_CANDIDATE=true", "IAMINA_D2_GUEST_CANDIDATE=false"),
            ("ENABLE_FIREBASE_MIGRATION=false", "ENABLE_FIREBASE_MIGRATION=true"),
            ("IAMINA_REMOTE_ACCOUNT_ENROLLMENT=false", "IAMINA_REMOTE_ACCOUNT_ENROLLMENT=true"),
            ("IAMINA_REMOTE_ACCOUNT_SIGN_IN=false", "IAMINA_REMOTE_ACCOUNT_SIGN_IN=true"),
            ("IAMINA_REMOTE_ACCOUNT_LOGIN_ENABLED=false", "IAMINA_REMOTE_ACCOUNT_LOGIN_ENABLED=true"),
            ("--dart-define=IAMINA_W01_SESSION_PROBE=false", "--dart-define=IAMINA_W01_SESSION_PROBE=true"),
            ("  exit 0\nfi", "  :\nfi"),
            ("preview|production) ;;", "*) ;;"),
            ("    exit 64", "    :"),
        )
        for before, after in mutations:
            with self.subTest(before=before):
                self.assertIn(before, original)
                path.write_text(original.replace(before, after, 1), encoding="utf-8")
                self.assertTrue(any("protected DEV" in e for e in check_web_topology(self.root)))

    def test_protected_dev_rejects_overriding_define(self) -> None:
        path = self.root / "frontend/vercel_build.sh"
        original = path.read_text(encoding="utf-8")
        marker = "    --dart-define=IAMINA_W01_SESSION_PROBE=false"
        self.assertIn(marker, original)
        path.write_text(original.replace(marker, marker + " --dart-define=IAMINA_REMOTE_ACCOUNT_SIGN_IN=true", 1), encoding="utf-8")
        self.assertTrue(any("protected DEV" in e for e in check_web_topology(self.root)))

    def test_backend_region_needs_explicit_review(self) -> None:
        self._edit_json("backend/vercel.json", lambda cfg: cfg.update(regions=["fra1"]))
        self.assertTrue(any("region baseline" in e for e in check_web_topology(self.root)))


if __name__ == "__main__":
    unittest.main()
