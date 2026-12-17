"""D11-04: narrow generic documentary-statistics extraction.

This is a condition-owned helper for the existing Pulper, not a vendor adapter,
new pipeline or clinical calculation. The explicit
generic layout is used by synthetic fixtures only until integration qualified.
Numeric values are decimal strings; source thresholds are descriptive only.
"""
from datetime import date
import hashlib
import json
from decimal import Decimal
import re

from core.contracts.document_extraction import ExtractedField, ExtractedRecord, FieldProvenance

REPORTED_STATISTICS_VERSION = "2"
REPORTED_STATISTICS_SCHEMA = "reported-statistics-v2"
REPORTED_STATISTICS_TYPE = "reported_glucose_statistics"
_NUM = r"[0-9]+(?:[.,][0-9]+)?"
_UNIT = r"(?:mg/dL|mmol/L)"
_HEADERS = {"Reported glucose statistics", "Statistiques glycémiques rapportées"}
_LABELS = {
    "period_start": r"Period start|Début de période",
    "period_end": r"Period end|Fin de période",
    "mean_glucose": r"Mean glucose|Glucose moyen",
    "coverage": r"Coverage|Couverture",
    "gmi": r"GMI",
    "cv": r"CV",
    "method": r"Method|Méthode",
}
_METRICS = {"mean_glucose", "coverage", "gmi", "cv", "tir", "tar", "tbr"}


def is_reported_statistics_profile(raw_text: str) -> bool:
    """Recognize only the explicit generic document header."""
    lines = raw_text.splitlines()
    return bool(lines and lines[0].strip() in _HEADERS)


def is_unqualified_aggregate_report(raw_text: str) -> bool:
    """Identify explicit AGP report signatures for rejection, never admission.

    A vendor name alone or an isolated lab HbA1c is not enough. Unknown
    signatures are not claimed to be detected by this bounded guard.
    """
    if not raw_text:
        return False
    text = " ".join(raw_text.casefold().split())
    vendor = re.search(r"\b(?:libreview|dexcom clarity|capturagp|linx|pancares)\b", text)
    profile = re.search(
        r"\b(?:agp|ambulatory glucose profile|profil glycémique ambulatoire|"
        r"profil de glucose ambulatoire|profil ambulatoire du glucose)\b", text
    )
    section = re.search(
        r"\b(?:time in ranges?|glucose statistics and targets|glucose metrics|"
        r"temps dans les plages|statistiques glycémiques)\b", text
    )
    explicit_report = re.search(
        r"\b(?:agp report|rapport agp|ambulatory glucose profile|"
        r"profil glycémique ambulatoire|profil de glucose ambulatoire|"
        r"profil ambulatoire du glucose)\b", text
    )
    return bool((vendor and profile) or (explicit_report and section))


def extract_reported_statistics(raw_text: str, source_sha256: str) -> ExtractedRecord:
    """Return one structurally verified record or raise a bounded error code.

    Input must be native extracted PDF text, with original line order. No LLM,
    clinical targets, inferred dates/units, continuous readings, or conversions.
    The returned record is NOT clinical authority or authorized persistence.
    """
    if not raw_text or len(raw_text) > 20_000:
        raise ValueError("reported_statistics_text_unqualified")
    lines = raw_text.splitlines()
    if not is_reported_statistics_profile(raw_text):
        raise ValueError("reported_statistics_profile_unqualified")
    fields = {}
    bounds = {}

    def add(code, value, raw, index, unit=None):
        if code in fields:
            raise ValueError("reported_statistics_duplicate")
        ref = f"text:L{index:04d}"
        fields[code] = ExtractedField(
            code=code, value=value, raw_value=raw, unit=unit, verified=True,
            source_ref=ref,
            provenance=FieldProvenance(
                source_sha256=source_sha256, source_ref=ref,
                extractor="diabetes.reported_statistics", extractor_version=REPORTED_STATISTICS_VERSION,
                schema_version=REPORTED_STATISTICS_SCHEMA, evidence_verified=True,
            ),
        )

    def number(code, raw, index, unit):
        value = raw.replace(",", ".")
        if unit == "%" and not Decimal("0") <= Decimal(value) <= Decimal("100"):
            raise ValueError("reported_statistics_percentage_invalid")
        add(code, value, raw, index, unit)

    for index, line in enumerate(lines[1:], 2):
        line = line.strip()
        if not line:
            continue
        matched = False
        for code in ("period_start", "period_end"):
            match = re.fullmatch(rf"(?:{_LABELS[code]}):\s*([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})", line)
            if match:
                raw = match.group(1)
                try:
                    date.fromisoformat(raw)
                except ValueError:
                    raise ValueError("reported_statistics_period_invalid") from None
                add(code, raw, raw, index)
                matched = True
                break
        if matched:
            continue
        match = re.fullmatch(rf"(?:{_LABELS['method']}):\s*(AGP)", line)
        if match:
            add("method", match.group(1), match.group(1), index)
            continue
        match = re.fullmatch(rf"(?:{_LABELS['mean_glucose']}):\s*({_NUM})\s+({_UNIT})", line)
        if match:
            number("mean_glucose", match.group(1), index, match.group(2))
            continue
        for code in ("coverage", "gmi", "cv"):
            match = re.fullmatch(rf"(?:{_LABELS[code]}):\s*({_NUM})\s*%", line)
            if match:
                number(code, match.group(1), index, "%")
                matched = True
                break
        if matched:
            continue
        match = re.fullmatch(rf"TIR \[({_NUM});({_NUM})\] ({_UNIT}):\s*({_NUM})\s*%", line)
        if match:
            lo, hi, unit, value = match.groups()
            lower, upper = Decimal(lo.replace(",", ".")), Decimal(hi.replace(",", "."))
            if lower >= upper:
                raise ValueError("reported_statistics_threshold_invalid")
            number("tir", value, index, "%")
            number("tir_lower", lo, index, unit)
            number("tir_upper", hi, index, unit)
            bounds["tir"] = (lower, upper, unit)
            continue
        match = re.fullmatch(rf"(TBR|TAR) ([<>])({_NUM}) ({_UNIT}):\s*({_NUM})\s*%", line)
        if match:
            name, op, threshold, unit, value = match.groups()
            code = name.lower()
            if op != ("<" if code == "tbr" else ">"):
                raise ValueError("reported_statistics_comparator_invalid")
            number(code, value, index, "%")
            number(code+"_threshold", threshold, index, unit)
            add(code+"_comparator", op, op, index)
            bounds[code] = (Decimal(threshold.replace(",", ".")), unit)
            continue
        raise ValueError("reported_statistics_line_unqualified")

    if not {"period_start", "period_end"} <= fields.keys():
        raise ValueError("reported_statistics_period_missing")
    if (fields["period_start"].value > fields["period_end"].value
            or date.fromisoformat(fields["period_end"].value) > date.today()):
        raise ValueError("reported_statistics_period_invalid")
    if not (_METRICS & fields.keys()):
        raise ValueError("reported_statistics_metrics_missing")
    if "tir" in bounds:
        lower, upper, unit = bounds["tir"]
        if ("tbr" in bounds and bounds["tbr"] != (lower, unit)) or (
                "tar" in bounds and bounds["tar"] != (upper, unit)):
            raise ValueError("reported_statistics_threshold_conflict")
    # The profile has one explicit period, one value per metric. Do not sum
    # percentages, infer missing values, or create time series.
    return ExtractedRecord(record_type="reported_glucose_statistics",
                           source_ref="text:L0001", fields=tuple(fields.values()))


def is_reported_statistics_output(output) -> bool:
    return (output.reported_statistics is not None
            or output.document_type == REPORTED_STATISTICS_TYPE)


def reported_statistics_blocker(output):
    """Re-extract from staged original text; do not trust cached evidence flags."""
    if not is_reported_statistics_output(output):
        return None
    if (output.document_type != REPORTED_STATISTICS_TYPE or output.source_format != "pdf"
            or output.extractor != "diabetes.reported_statistics"
            or output.extractor_version != REPORTED_STATISTICS_VERSION
            or output.schema_version != REPORTED_STATISTICS_SCHEMA):
        return "reported_statistics_reimport_required"
    if output.errors:
        return "reported_statistics_review_required"
    if (output.glucose_readings or output.medications or output.clinical_notes
            or output.lab_values.evidence
            or any(value is not None for key, value in vars(output.lab_values).items()
                   if key != "evidence")):
        return "reported_statistics_mixed_facts"
    try:
        expected = extract_reported_statistics(output.raw_text, output.source_sha256)
    except (ValueError, TypeError, AttributeError):
        return "reported_statistics_source_invalid"
    if output.reported_statistics != expected:
        return "reported_statistics_evidence_mismatch"
    return None


def _review_digest(payload):
    """Canonical integrity checksum, not an authentication signature."""
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")).hexdigest()


def statistics_snapshot(record):
    """Bounded JSON contract: decimal strings and original source references."""
    provenance = record.fields[0].provenance
    payload = {
        "status": "reported_by_document",
        "schema_version": REPORTED_STATISTICS_SCHEMA,
        "source_sha256": provenance.source_sha256,
        "fields": {
            f.code: {"value": f.value, "raw_value": f.raw_value,
                     "unit": f.unit, "source_ref": f.source_ref,
                     "evidence_verified": f.provenance.evidence_verified}
            for f in record.fields
        },
    }
    payload["review_sha256"] = _review_digest(payload)
    return payload


_STORED_FIELD_UNITS = {
    "period_start": {None}, "period_end": {None}, "method": {None},
    "mean_glucose": {"mg/dL", "mmol/L"},
    "coverage": {"%"}, "gmi": {"%"}, "cv": {"%"},
    "tir": {"%"}, "tar": {"%"}, "tbr": {"%"},
    "tir_lower": {"mg/dL", "mmol/L"}, "tir_upper": {"mg/dL", "mmol/L"},
    "tar_threshold": {"mg/dL", "mmol/L"}, "tbr_threshold": {"mg/dL", "mmol/L"},
    "tar_comparator": {None}, "tbr_comparator": {None},
}


def stored_statistics_snapshot(report):
    """Fail closed on damaged/unsupported snapshots at both list and export.

    The source bytes were intentionally discarded. A checksum detects a changed
    snapshot, not a malicious writer able to replace the data and its checksum.
    Do not re-label or repair an untrusted stored record.
    """
    if report.document_type != REPORTED_STATISTICS_TYPE or report.source_format != "pdf":
        return None
    proof = report.extraction_provenance
    if not isinstance(proof, dict):
        return None
    digest = report.source_sha256
    if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or proof.get("source_sha256") != digest
            or proof.get("extractor") != "diabetes.reported_statistics"
            or proof.get("extractor_version") != REPORTED_STATISTICS_VERSION
            or proof.get("schema_version") != REPORTED_STATISTICS_SCHEMA):
        return None
    data = proof.get("reported_statistics")
    if (not isinstance(data, dict)
            or set(data) != {"status", "schema_version", "source_sha256", "fields", "review_sha256"}
            or data["status"] != "reported_by_document"
            or data["schema_version"] != REPORTED_STATISTICS_SCHEMA
            or data["source_sha256"] != digest):
        return None
    fields = data["fields"]
    if (not isinstance(fields, dict) or not fields.keys() <= _STORED_FIELD_UNITS.keys()
            or not {"period_start", "period_end"} <= fields.keys()
            or not _METRICS & fields.keys()):
        return None
    for code, field in fields.items():
        if (not isinstance(field, dict)
                or set(field) != {"value", "raw_value", "unit", "source_ref", "evidence_verified"}
                or not isinstance(field["value"], str)
                or not isinstance(field["raw_value"], str)
                or not field["value"] or not field["raw_value"]
                or (field["unit"] is not None and not isinstance(field["unit"], str))
                or field["unit"] not in _STORED_FIELD_UNITS[code]
                or not isinstance(field["source_ref"], str)
                or not re.fullmatch(r"text:L[0-9]{4,5}", field["source_ref"])
                or field["evidence_verified"] is not True):
            return None
    review = data["review_sha256"]
    payload = {key: value for key, value in data.items() if key != "review_sha256"}
    if (not isinstance(review, str) or not re.fullmatch(r"[0-9a-f]{64}", review)
            or review != _review_digest(payload)):
        return None
    return data
