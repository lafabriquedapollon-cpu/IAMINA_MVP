"""D5-11 isolated numeric partition, no active clinical authority."""
from decimal import Decimal
from diabetes.contracts.glucose_quantity_candidate import GlucoseQuantityCandidate
from diabetes.contracts.log_entry import GLUCOSE_MIN_MG_DL, GLUCOSE_MAX_MG_DL

def classify_token(raw, unit):
    try:
        exact = GlucoseQuantityCandidate(raw, unit).canonical_mg_dl
    except ValueError:
        return None
    if not Decimal(str(GLUCOSE_MIN_MG_DL)) <= exact <= Decimal(str(GLUCOSE_MAX_MG_DL)):
        return None
    band = ("L2" if exact < 54 else "L1" if exact < 70 else
            "IN" if exact <= 180 else "H1" if exact <= 250 else "H2")
    return exact, band

# Synthetic query only; never imported by active KPIs.
SQL_BAND = """CASE
    WHEN value IS NULL OR value NOT BETWEEN 30 AND 600 THEN NULL
    WHEN value < 54 THEN 'L2'
    WHEN value < 70 THEN 'L1'
    WHEN value <= 180 THEN 'IN'
    WHEN value <= 250 THEN 'H1'
    ELSE 'H2' END"""
