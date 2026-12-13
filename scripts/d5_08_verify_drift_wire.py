"""Read actual Dart/Drift test output, not hand-authored backend fixtures."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from uuid import UUID

from diabetes.contracts.glucose_quantity_candidate import (
    GlucoseQuantityCandidate, MG_DL_PER_MMOL_L, POLICY,
)
from diabetes.contracts.log_entry import (
    GLUCOSE_MIN_MG_DL, GLUCOSE_MAX_MG_DL,
    LogInputValidationError, validate_mg_dl,
)

KEYS = {"version", "client_uuid", "original_value", "original_unit",
        "provenance", "conversion_policy"}


def consume(row):
    e = row["envelope"]
    assert isinstance(e, dict) and set(e) == KEYS
    assert e["version"] == "v1" and e["conversion_policy"] == POLICY
    assert e["provenance"] == "user_entered"
    assert e["client_uuid"] == row["uuid"]
    assert str(UUID(row["uuid"])) == row["uuid"] and UUID(row["uuid"]).version == 4
    assert row["status"] == "d5_candidate_local"
    q = GlucoseQuantityCandidate(e["original_value"], e["original_unit"])
    # Drift persists binary64. Compare the same binary operation exactly;
    # exact Decimal projection is independently compared below.
    raw = float(q.original_token)
    expected = raw * float(MG_DL_PER_MMOL_L) if q.original_unit == "mmol/L" else raw
    assert math.isfinite(expected) and row["canonical"] == expected
    assert q.display("mg/dL") == row["mgDisplay"]
    assert q.display("mmol/L") == row["mmolDisplay"]
    # Existing Dart classification: check against unchanged boundaries,
    # not a proposed clinical decision or a new backend safety authority.
    safety = "level2Low" if expected < 54 else "level1Low" if expected < 70 else "nonLow"
    assert row["entrySafety"] == safety
    try:
        assert validate_mg_dl(expected) == expected
        accepted = True
    except LogInputValidationError:
        accepted = False
    assert accepted == (GLUCOSE_MIN_MG_DL <= expected <= GLUCOSE_MAX_MG_DL)
    return accepted


def main():
    rows = json.loads(Path(sys.argv[1]).read_text())
    assert len(rows) == 14 and len({r["uuid"] for r in rows}) == 14
    accepted = sum(consume(row) for row in rows)
    assert accepted == 12
    assert GLUCOSE_MIN_MG_DL == 30.0 and GLUCOSE_MAX_MG_DL == 600.0
    print("D5_08_DART_DRIFT_PYTHON_WIRE=PASS 14/14; existing Django bounds 12 accepted / 2 refused")


if __name__ == "__main__":
    main()
