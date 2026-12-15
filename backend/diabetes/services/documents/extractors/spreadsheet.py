"""
Spreadsheet extractor — Phase 12 Document Pulper.

Handles bounded CSV, XLSX and legacy XLS glucose exports.
"""
from __future__ import annotations

import csv
import io
import math
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import re
import logging
from typing import Dict, List, Optional, Tuple

from media.documents.security import DocumentSecurityError, validate_office_container

logger = logging.getLogger(__name__)

_GLUCOSE_MIN = 20.0
_GLUCOSE_MAX = 600.0
_MAX_ROWS = 100_000
_MAX_COLUMNS = 256
_MAX_SUMMARY_CHARS = 16_000

_LIBRELINK_GLUCOSE_COLS = [
    "historic glucose mg/dl", "scan glucose mg/dl",
    "glycémie historique mg/dl", "glycémie scannée mg/dl",
    "historic glucose mmol/l", "scan glucose mmol/l",
]
_LIBRELINK_TIME_COLS = ["device timestamp", "horodatage de l'appareil"]

_DEXCOM_GLUCOSE_COLS = ["glucose value (mg/dl)", "egv (mg/dl)"]
_DEXCOM_TIME_COLS = ["timestamp (yyyy-mm-ddthh:mm:ss)", "displaytime"]

_GENERIC_GLUCOSE_COLS = [
    "glucose", "glycemie", "glycémie", "blood sugar", "blood_sugar",
    "mg/dl", "mmol/l", "glukose", "glucosa",
]
_GENERIC_TIME_COLS = ["time", "date", "timestamp", "datetime", "horodatage", "heure"]


def extract_spreadsheet(
    file_bytes: bytes, filename: str, *, source_timezone: Optional[str] = None,
    source_date_order: Optional[str] = None,
) -> Tuple[List[Dict], str, str]:
    """Parse one bounded spreadsheet into normalized readings and a short summary."""
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else "csv"
    if ext == "csv":
        return _extract_csv(file_bytes, source_timezone=source_timezone, source_date_order=source_date_order)

    if ext == "xls":
        # BIFF readers expose cached formula results as ordinary values.
        # Do not admit legacy workbooks until literal-cell provenance is qualified.
        raise DocumentSecurityError("xls_legacy_unqualified")
    if ext == "xlsx":
        if source_timezone is not None or source_date_order is not None:
            raise DocumentSecurityError("xlsx_explicit_offset_required")
        return _extract_xlsx(file_bytes)
    return [], "unknown", "unsupported_spreadsheet_format"


def _extract_xlsx(file_bytes):
    """One visible worksheet, literal cells only, bounded by existing limits."""
    if len(file_bytes) > _CSV_MAX_BYTES:
        raise DocumentSecurityError("spreadsheet_size_limit")
    validate_office_container(file_bytes, "xlsx")
    from openpyxl import load_workbook
    book = load_workbook(io.BytesIO(file_bytes), read_only=True,
                         data_only=False, keep_links=False)
    try:
        if len(book.sheetnames) != 1 or len(book.worksheets) != 1:
            raise DocumentSecurityError("xlsx_multiple_sheets_unqualified")
        sheet = book.worksheets[0]
        if sheet.sheet_state != "visible":
            raise DocumentSecurityError("xlsx_hidden_sheet_unqualified")
        if (sheet.max_row or 0) > _MAX_ROWS + 20:
            raise DocumentSecurityError("spreadsheet_row_limit")
        if (sheet.max_column or 0) > _MAX_COLUMNS:
            raise DocumentSecurityError("spreadsheet_column_limit")
        # Do not trust the declared dimension to hide actual cells.
        sheet.reset_dimensions()
        def literal_rows():
            for row_index, cells in enumerate(sheet.iter_rows(), 1):
                if row_index > _MAX_ROWS + 20:
                    raise DocumentSecurityError("spreadsheet_row_limit")
                if len(cells) > _MAX_COLUMNS:
                    raise DocumentSecurityError("spreadsheet_column_limit")
                values = []
                for cell in cells:
                    value = cell.value
                    if cell.data_type in ("f", "e"):
                        raise DocumentSecurityError("xlsx_formula_or_error_cell")
                    if value is None:
                        values.append("")
                    elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
                        values.append(str(value))
                    elif isinstance(value, datetime):
                        # Native Excel datetimes have no explicit UTC offset.
                        values.append(value.isoformat())
                    else:
                        raise DocumentSecurityError("xlsx_cell_type_unqualified")
                yield row_index, values
        rows = iter(literal_rows())
        for row_index, fields in rows:
            if row_index > 20:
                break
            layout = _csv_layout(fields)
            if layout:
                return _extract_rows(rows, fields, layout, None, None, sheet_number=1)
        return [], "unknown", "xlsx_header_unknown_or_ambiguous"
    finally:
        book.close()


def _to_mgdl(value: float, unit: str) -> float:
    if "mmol" in unit.lower():
        return round(value * 18.018, 1)
    return value


# Shared deterministic spreadsheet validation.
_CSV_DEXCOM = _DEXCOM_GLUCOSE_COLS + ["glucose value (mmol/l)", "egv (mmol/l)"]
_CSV_MAX_BYTES = 15 * 1024 * 1024  # existing upload bound; not a clinical rule


def _csv_layout(fields):
    cols = [field.strip().casefold() for field in fields]
    if len(set(cols)) != len(cols) or len(cols) > _MAX_COLUMNS:
        return None
    libre = [c for c in _LIBRELINK_GLUCOSE_COLS if c in cols]
    dexcom = [c for c in _CSV_DEXCOM if c in cols]
    generic = [c for c in _GENERIC_GLUCOSE_COLS if c in cols]
    if sum(bool(group) for group in (libre, dexcom, generic)) != 1:
        return None
    if libre:
        times = [c for c in _LIBRELINK_TIME_COLS if c in cols]
        if len(times) == 1 and "record type" in cols:
            return "libre", times[0], libre
    elif dexcom:
        times = [c for c in _DEXCOM_TIME_COLS if c in cols]
        if len(times) == 1 and len(dexcom) == 1 and "event type" in cols:
            return "dexcom", times[0], dexcom
    elif generic:
        times = [c for c in _GENERIC_TIME_COLS if c in cols]
        if len(times) == 1 and len(generic) == 1:
            return "generic", times[0], generic
    return None


def _csv_unit(column, row):
    implicit = "mmol/L" if "mmol/l" in column else "mg/dL" if "mg/dl" in column else None
    explicit = row.get("unit", "").strip().casefold()
    if explicit:
        supplied = {"mg/dl": "mg/dL", "mmol/l": "mmol/L"}.get(explicit)
        if supplied is None or (implicit is not None and supplied != implicit):
            return None
        return supplied
    return implicit


_ISO_CLOCK = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?\Z")
_LOCAL_CLOCK = re.compile(r"([0-9]{1,2})([-/])([0-9]{1,2})\2([0-9]{4}) ([0-9]{1,2}):([0-9]{2})(?::([0-9]{2}))?(?: (AM|PM))?\Z", re.IGNORECASE)


def _source_zone(name):
    if not name:
        return None
    if not isinstance(name, str) or len(name) > 128:
        raise ValueError("invalid_source_timezone")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("invalid_source_timezone") from None


def _csv_timestamp(raw, zone=None, date_order=None):
    """Resolve a source clock without guessing locale, timezone or DST fold."""
    if _ISO_CLOCK.fullmatch(raw):
        offset = re.search(r"([+-])([0-9]{2}):([0-9]{2})$", raw)
        if offset and (int(offset[2]) >= 24 or int(offset[3]) >= 60):
            return None, "timestamp_invalid"
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None, "timestamp_invalid"
        if parsed.tzinfo is not None:
            return raw, None
    else:
        match = _LOCAL_CLOCK.fullmatch(raw)
        if not match:
            return None, "timestamp_invalid_or_missing"
        if date_order not in ("DMY", "MDY"):
            return None, "date_order_required"
        first, _, second, year, hour, minute, seconds, meridiem = match.groups()
        month, day = (first, second) if date_order == "MDY" else (second, first)
        hour = int(hour)
        if meridiem:
            if not 1 <= hour <= 12:
                return None, "timestamp_invalid"
            hour = hour % 12 + (12 if meridiem.upper() == "PM" else 0)
        try:
            parsed = datetime(int(year), int(month), int(day), hour, int(minute), int(seconds or 0))
        except ValueError:
            return None, "timestamp_invalid"
    if zone is None:
        return None, "timezone_required"
    # Round-trip both folds through UTC: no candidate = gap, two distinct
    # instants = ambiguous fold. Never choose a fold based on row order.
    instants = {}
    for fold in (0, 1):
        aware = parsed.replace(tzinfo=zone, fold=fold)
        utc = aware.astimezone(timezone.utc)
        if utc.astimezone(zone).replace(tzinfo=None) == parsed:
            instants[utc] = aware
    if len(instants) != 1:
        return None, "dst_gap" if not instants else "dst_fold"
    return next(iter(instants.values())).isoformat(), None


def _extract_csv(file_bytes, *, source_timezone=None, source_date_order=None):
    """Parse synthetic CSV layouts; explicit source clock metadata only."""
    if source_date_order not in (None, "DMY", "MDY"):
        raise ValueError("invalid_source_date_order")
    zone = _source_zone(source_timezone)
    if len(file_bytes) > _CSV_MAX_BYTES:
        raise DocumentSecurityError("spreadsheet_size_limit")
    try:
        text = file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = file_bytes.decode("latin-1")
    # Detect a real header, not a title that happens to contain 'glucose'.
    # Scan only a bounded prefix; match entire field names.
    candidates = []
    for delimiter in (",", ";", "\t"):
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
        try:
            for _ in range(20):
                fields = next(reader, None)
                if fields is None:
                    break
                layout = _csv_layout(fields)
                if layout:
                    candidates.append((reader, fields, layout))
                    break
        except csv.Error:
            continue
    if len(candidates) != 1:
        return [], "unknown", "csv_header_unknown_or_ambiguous"
    reader, fields, layout = candidates[0]
    def numbered_rows():
        while True:
            source_row = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                return
            yield source_row, values
    return _extract_rows(numbered_rows(), fields, layout, zone, source_date_order)


def _extract_rows(rows, fields, layout, zone, source_date_order, *, sheet_number=None):
    kind, time_col, glucose_cols = layout
    keys = [f.strip().casefold() for f in fields]
    originals = dict(zip(keys, fields))
    readings = []
    counts = Counter()
    local_times = Counter()
    try:
        for index, (source_row, values) in enumerate(rows):
            if index == _MAX_ROWS:
                raise DocumentSecurityError("spreadsheet_row_limit")
            if sheet_number is not None:
                # Empty trailing Excel cells are blanks, not shifted columns.
                # Any populated extra column remains a blocking width error.
                if len(values) < len(keys):
                    values = values + [""] * (len(keys) - len(values))
                elif len(values) > len(keys) and not any(values[len(keys):]):
                    values = values[:len(keys)]
            if len(values) != len(keys):
                counts["row_width"] += 1
                continue
            row = dict(zip(keys, values))
            if kind == "dexcom" and row["event type"].strip().casefold() != "egv":
                counts["non_egv"] += 1
                continue
            allowed = glucose_cols
            if kind == "libre":
                record_type = row["record type"].strip()
                if record_type not in ("0", "1"):
                    counts["non_glucose_event"] += 1
                    continue
                allowed = [c for c in glucose_cols if ("historic" in c or "historique" in c) == (record_type == "0")]
            populated = [c for c in glucose_cols if row[c].strip()]
            if len(populated) != 1 or populated[0] not in allowed:
                counts["glucose_missing_or_conflicting"] += 1
                continue
            column = populated[0]
            unit = _csv_unit(column, row)
            if unit is None:
                counts["unit_missing_or_conflicting"] += 1
                continue
            raw_value = row[column]
            try:
                val = float(raw_value.strip().replace(",", "."))
            except ValueError:
                counts["non_numeric_glucose"] += 1
                continue
            # Preserve existing conversion/range policy; D5 approval is separate.
            val_mgdl = _to_mgdl(val, unit)
            if not math.isfinite(val_mgdl) or not (_GLUCOSE_MIN <= val_mgdl <= _GLUCOSE_MAX):
                counts["out_of_existing_range"] += 1
                continue
            raw_time = row[time_col]
            timestamp, time_error = _csv_timestamp(raw_time.strip(), zone, source_date_order)
            if time_error:
                counts[time_error] += 1
            if timestamp is None:
                counts["timestamp_requires_review"] += 1
                if raw_time.strip():
                    local_times[(raw_time.strip(), column)] += 1
            readings.append({
                "value_mgdl": val_mgdl, "timestamp": timestamp, "context": None,
                "original_value": val, "original_unit": unit,
                "_source_row": source_row, "_glucose_column": originals[column],
                "_timestamp_column": originals[time_col], "_raw_glucose": raw_value,
                "_raw_timestamp": raw_time or None,
                **({"_source_sheet": sheet_number} if sheet_number is not None else {}),
            })
    except csv.Error:
        return [], "unknown", "csv_malformed"
    counts["repeated_unresolved_wall_time_groups"] = sum(n > 1 for n in local_times.values())
    counts["extracted"] = len(readings)
    # Do not include raw clinical values or file contents in the summary.
    summary = ";".join(f"{key}={value}" for key, value in sorted(counts.items()))
    return readings, "glucose_log" if kind == "generic" else "cgm_export", summary


def csv_commit_blocker(output):
    """Preflight for the CSV path, before any persistent report/reading write.

    Caller must still enforce patient ownership, explicit batch confirmation,
    atomic persistence and the existing clinical/privacy gates.
    """
    if output.source_format not in ("csv", "excel"):
        return None
    expected_version = "3" if output.source_format == "csv" else "4"
    if output.extractor != "diabetes.spreadsheet" or output.extractor_version != expected_version:
        return "csv_reimport_required" if output.source_format == "csv" else "excel_reimport_required"
    if output.errors or not output.glucose_readings or not output.is_usable:
        return "csv_review_required"
    for reading in output.glucose_readings:
        stamp = reading.timestamp
        if not isinstance(stamp, str) or _csv_timestamp(stamp)[0] is None:
            return "csv_timestamp_unresolved"
        if reading.original_unit not in ("mg/dL", "mmol/L"):
            return "csv_unit_unresolved"
        evidence = reading.evidence.get("timestamp")
        if evidence is None or not evidence.verified or not evidence.raw_value or not evidence.source_ref:
            return "csv_timestamp_provenance_missing"
        if output.source_format == "excel":
            value = reading.evidence.get("value_mgdl")
            if not evidence.source_ref.startswith("sheet:1;row:") or not value or not value.verified or not value.source_ref.startswith("sheet:1;row:"):
                return "excel_cell_provenance_missing"
    return None
