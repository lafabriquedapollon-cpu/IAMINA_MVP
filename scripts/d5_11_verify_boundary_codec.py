"""Isolated cross-language numerical and v1-token compatibility checks.

No Django settings, database, native auth, writes or clinical authority.
Python token check mirrors the admitted-range donor snapshot predicate;
it is not a general-purpose codec or an admission endpoint.
"""
import json
import unittest
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from diabetes.contracts.glucose_boundary_candidate import classify_token
from diabetes.contracts.glucose_quantity_candidate import GlucoseQuantityCandidate

FIXTURES = Path(__file__).resolve().parents[1] / "frontend/test/fixtures/d5_11_boundaries.json"


class D5BoundaryCodecCandidate(unittest.TestCase):
    def test_shared_exact_partition_and_v1_token(self):
        source = FIXTURES.read_text(encoding="utf-8")
        expected_dart = "// Generated from d5_11_boundaries.json; verified byte-for-byte in CI.\nconst d5BoundaryFixtureJson = r'''" + source + "''';\n"
        self.assertEqual(
            FIXTURES.with_name("d5_11_boundaries_fixture.dart").read_text(encoding="utf-8"),
            expected_dart,
            "compiled Dart fixture must exactly match canonical JSON",
        )
        cases = json.loads(source)
        self.assertEqual(len(cases), 53)
        v1_count = 0
        accepted = 0
        admitted_v1 = 0
        for row in cases:
            with self.subTest(case=row["id"]):
                raw, unit = row["raw"], row["unit"]
                result = classify_token(raw, unit)
                expected = row["band"]
                if expected is None:
                    self.assertIsNone(result)
                else:
                    self.assertIsNotNone(result)
                    exact, band = result
                    self.assertEqual(band, expected)
                    self.assertEqual(exact, Decimal(row["exact"]))
                    # Independent exact rational arithmetic, no candidate factor import.
                    independent = Fraction(raw)
                    if unit == "mmol/L":
                        independent *= Fraction(1801559, 100000)
                    self.assertEqual(Fraction(exact), independent)
                    accepted += 1
                try:
                    GlucoseQuantityCandidate(raw, unit)
                    canonical_v1 = repr(float(raw)).removesuffix(".0") == raw
                except (ValueError, OverflowError, TypeError):
                    canonical_v1 = False
                self.assertEqual(canonical_v1, row["v1"])
                v1_count += canonical_v1
                admitted_v1 += canonical_v1 and result is not None
        self.assertEqual(v1_count, 34)
        self.assertEqual(admitted_v1, 30)
        self.assertEqual(accepted, 36)
        print("D5_11_PY_BOUNDARY_CODEC=PASS 53/53; v1=34; admitted_v1=30; numeric=36")


if __name__ == "__main__":
    unittest.main(verbosity=2)
