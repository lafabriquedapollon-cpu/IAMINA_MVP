"""D5-07 preparation: reuse independent fixtures, no Django/database/network."""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from dataclasses import FrozenInstanceError
from decimal import Decimal, localcontext
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "backend/diabetes/contracts/glucose_quantity_candidate.py"
spec = importlib.util.spec_from_file_location("d5_candidate", MODULE)
assert spec is not None and spec.loader is not None
candidate = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = candidate
spec.loader.exec_module(candidate)
Quantity = candidate.GlucoseQuantityCandidate
FACTOR = candidate.MG_DL_PER_MMOL_L
FIXTURES = ROOT / "frontend/test/fixtures"


class D5UnificationPreparation(unittest.TestCase):
    def test_numeric_oracles(self):
        cases = json.loads((FIXTURES / "d5_01_glucose_oracles.json").read_text())["cases"]
        self.assertEqual(len(cases), 14)
        for row in cases:
            with self.subTest(row=row):
                q = Quantity(row["raw"], row["sourceUnit"])
                self.assertEqual(q.canonical_mg_dl, Decimal(row["mgDl"]))
                self.assertEqual(q.original_token, row["raw"])
                self.assertEqual(q.original_unit, row["sourceUnit"])

    def test_display_oracles(self):
        cases = json.loads((FIXTURES / "d5_05_display_oracles.json").read_text())["cases"]
        self.assertEqual(len(cases), 19)
        for row in cases:
            with self.subTest(row=row):
                q = Quantity(row["raw"], row["sourceUnit"])
                original = q.canonical_mg_dl
                for _ in range(5):
                    self.assertEqual(q.display(row["displayUnit"]), row["display"])
                    q.display(row["sourceUnit"])
                    self.assertEqual(q.canonical_mg_dl, original)
                    self.assertEqual(q.original_token, row["raw"])

    def test_reject_invalid_or_ambiguous_source(self):
        for raw in (None, 90, True, "", "0", "-1", "NaN", "Infinity",
                    "1e999999999999999999999999999", "1e309", "1e-400",
                    " 90", "90 ", "90,98", "1_000", "1" * 33):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                Quantity(raw, "mg/dL")
        for unit in (None, "", "mg/dl", "mmol", "g/L", "unknown", []):
            with self.subTest(unit=unit), self.assertRaises(ValueError):
                Quantity("90", unit)
        with self.assertRaises(ValueError):
            Quantity("1e308", "mmol/L")

    def test_immutable_source_and_display_unit_refusal(self):
        q = Quantity("7.83", "mmol/L")
        with self.assertRaises(FrozenInstanceError):
            q.original_token = "8"
        with self.assertRaises(ValueError):
            q.display("unknown")
        self.assertEqual(q.canonical_mg_dl, Decimal("141.0620697"))

    def test_known_divergence_remains_visible(self):
        q = Quantity("90.98", "mg/dL")
        self.assertEqual(q.display("mmol/L"), "5.1")
        self.assertEqual(q.canonical_mg_dl, Decimal("90.98"))
        self.assertEqual(format(Decimal("90.98") / Decimal("18.018"), ".1f"), "5.0")

    def test_boundary_crossing_requires_integration_review(self):
        # Diagnostic only: existing constants, not proposed clinical rules.
        # Show why a factor replacement cannot be represented as threshold
        # parity: an input close to any boundary can cross it.
        thresholds = (30, 54, 70, 600)
        old_factors = (Decimal("18.0"), Decimal("18.016"), Decimal("18.018"))
        count = 0
        with localcontext() as context:
            context.prec = 60
            for threshold in thresholds:
                t = Decimal(threshold)
                for old in old_factors:
                    raw = (t / old + t / FACTOR) / 2
                    before, after = raw * old, raw * FACTOR
                    with self.subTest(boundary=threshold, old=str(old)):
                        self.assertNotEqual(before < t, after < t)
                        self.assertTrue(min(before, after) < t < max(before, after))
                    count += 1
        self.assertEqual(count, 12)

    def test_historical_value_is_not_source_evidence(self):
        # An absent unit cannot be substituted with a display setting.
        for raw in ("5", "90.98", "103.25"):
            with self.assertRaises(ValueError):
                Quantity(raw, None)
        self.assertEqual(candidate.POLICY, "glucose-molar-mass-v1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
