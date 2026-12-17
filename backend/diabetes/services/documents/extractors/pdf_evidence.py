"""Narrow deterministic admission of explicitly labelled digital PDF facts.

No unit conversions, reference-range interpretation or clinical decisions.
Unqualified layouts, ambiguous labels, non-lab facts and legacy batches fail closed.
The model proposes fields; the original extracted text independently validates them.
"""
import re
from .reported_statistics import (
    is_reported_statistics_output, reported_statistics_blocker,
    is_reported_statistics_profile, is_unqualified_aggregate_report,
)
from decimal import Decimal, InvalidOperation

PDF_EVIDENCE_VERSION = "3"
_RULES = {
    "hba1c_pct": (r"HbA1c|hémoglobine glyquée|hemoglobin A1c", r"%"),
    "fasting_glucose_mgdl": (r"fasting glucose|glycémie à jeun", r"mg/dL"),
    "total_cholesterol_mgdl": (r"total cholesterol|cholestérol total", r"mg/dL"),
    "hdl_mgdl": (r"HDL(?: cholesterol)?|cholestérol HDL", r"mg/dL"),
    "ldl_mgdl": (r"LDL(?: cholesterol)?|cholestérol LDL", r"mg/dL"),
    "triglycerides_mgdl": (r"triglycerides|triglycérides", r"mg/dL"),
    "creatinine_umol": (r"creatinine|créatinine", r"(?:µ|μ|u)mol/L"),
}
_NUMBER = r"[0-9]+(?:[.,][0-9]+)?"
_DATE_LABEL = r"report date|date du bilan"
_REF = re.compile(r"text:L([0-9]{4})")

def _match_field(name, line):
    if name == "report_date":
        return re.fullmatch(rf"\s*(?:{_DATE_LABEL})\s*:?\s*(?P<number>[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})\s*", line, re.IGNORECASE)
    label, unit = _RULES[name]
    return re.fullmatch(rf"\s*(?:{label})\s*:?\s*(?P<number>{_NUMBER})\s*(?:{unit})\s*", line, re.IGNORECASE)

def _equal(name, value, literal):
    if name == "report_date":
        return isinstance(value, str) and value == literal
    try:
        return Decimal(str(value)) == Decimal(literal.replace(",", "."))
    except (InvalidOperation, ValueError):
        return False

def pdf_commit_blocker(output):
    """Revalidate from trusted staged source text, not an LLM evidence flag."""
    if is_reported_statistics_output(output):
        return reported_statistics_blocker(output)
    if output.source_format not in ("pdf", "pdf_scanned"):
        return None
    if (output.source_format != "pdf" or output.extractor != "media.pdf.pdfplumber"
            or output.extractor_version != PDF_EVIDENCE_VERSION):
        return "pdf_reimport_required"
    if output.errors:
        return "pdf_review_required"
    if output.document_type != "lab_report" or output.glucose_readings or output.medications or output.clinical_notes:
        return "pdf_profile_unqualified"
    if not output.raw_text or not output.source_sha256:
        return "pdf_source_missing"
    if (is_reported_statistics_profile(output.raw_text)
            or is_unqualified_aggregate_report(output.raw_text)):
        return "pdf_profile_unqualified"
    lines = output.raw_text.splitlines()
    count = 0
    for name in (*_RULES, "report_date"):
        value = getattr(output.lab_values, name)
        label = _DATE_LABEL if name == "report_date" else _RULES[name][0]
        candidates = [(i, line) for i, line in enumerate(lines, 1)
                      if re.match(rf"\s*(?:{label})(?=\s|:|$)", line, re.IGNORECASE)]
        if value is None:
            if candidates:
                return "pdf_field_missing_or_ambiguous"
            continue
        if name != "report_date":
            count += 1
        evidence = output.lab_values.evidence.get(name)
        ref = _REF.fullmatch(evidence.source_ref or "") if evidence else None
        if not evidence or not evidence.verified or not ref or not evidence.raw_value:
            return "pdf_evidence_missing"
        if not candidates or len(candidates) != 1:
            return "pdf_field_missing_or_ambiguous"
        i, line = candidates[0]
        match = _match_field(name, line)
        if (not match or int(ref.group(1)) != i
                or evidence.raw_value not in line
                or not _equal(name, value, match.group("number"))):
            return "pdf_evidence_mismatch"
        # A substring may be a different number (e.g. 2 within 7.2).
        # Require the entire literal number, optionally its explicit unit/label.
        raw = evidence.raw_value.strip()
        number = match.group("number")
        if raw not in (number, line.strip()):
            if name == "report_date" or not re.fullmatch(
                    rf"{re.escape(number)}\s*(?:{_RULES[name][1]})", raw, re.IGNORECASE):
                return "pdf_evidence_mismatch"
    return None if count else "pdf_profile_unqualified"
