"""D5-07: pure, non-wired counterpart of the staged Flutter glucose contract.

Engineering candidate only. No storage, identity, medical classification or
runtime API integration. Inputs are explicitly declared numeric source tokens,
not values reconstructed from a patient's display preference.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction

POLICY = "glucose-molar-mass-v1"
MG_DL_PER_MMOL_L = Decimal("18.01559")
UNITS = frozenset({"mg/dL", "mmol/L"})
_TOKEN = re.compile(r"[0-9]+(?:\.[0-9]+)?(?:[eE]([+-]?[0-9]+))?\Z")


def _finite_positive_double(value: Decimal) -> None:
    """Keep the existing Flutter double representability boundary."""
    try:
        binary = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError("Unrepresentable glucose quantity") from exc
    if not math.isfinite(binary) or binary <= 0:
        raise ValueError("Glucose quantity must be positive and representable")


def _source_value(token: str) -> Decimal:
    if not isinstance(token, str) or not 1 <= len(token) <= 32:
        raise ValueError("Explicit source numeric token required")
    match = _TOKEN.fullmatch(token)
    if match is None or (match[1] is not None and abs(int(match[1])) > 400):
        raise ValueError("Invalid glucose numeric token")
    value = Decimal(token)
    _finite_positive_double(value)
    return value


@dataclass(frozen=True)
class GlucoseQuantityCandidate:
    """Preserves declared source; never constructs evidence from a legacy row.

    This is a numerical candidate, not an authorization or envelope codec.
    Cross-language canonical serialization is still a separate integration gate.
    """

    original_token: str
    original_unit: str

    def __post_init__(self) -> None:
        if not isinstance(self.original_unit, str) or self.original_unit not in UNITS:
            raise ValueError("Explicit supported source unit required")
        _source_value(self.original_token)
        _finite_positive_double(self.canonical_mg_dl)

    @property
    def canonical_mg_dl(self) -> Decimal:
        value = _source_value(self.original_token)
        # The input is at most 32 characters and the factor has seven
        # significant digits; multiplication is exact at this precision.
        with localcontext() as context:
            context.prec = 80
            return value * MG_DL_PER_MMOL_L if self.original_unit == "mmol/L" else value

    def display(self, unit: str) -> str | None:
        if not isinstance(unit, str) or unit not in UNITS:
            raise ValueError("Explicit supported display unit required")
        # Exact rational arithmetic, mirroring the staged Dart BigInt
        # projection; do not feed a rounded display back into storage.
        value = Fraction(_source_value(self.original_token))
        factor = Fraction(MG_DL_PER_MMOL_L)
        if self.original_unit != unit:
            value = value * factor if self.original_unit == "mmol/L" else value / factor
        decimals = 1 if unit == "mmol/L" else 0
        scale = 10 ** decimals
        quotient, remainder = divmod(value.numerator * scale, value.denominator)
        rounded = quotient + int(2 * remainder >= value.denominator)
        if not rounded:
            return None  # Never render a positive reading as a fabricated zero.
        digits = str(rounded).zfill(decimals + 1)
        return digits if decimals == 0 else digits[:-1] + "." + digits[-1]
