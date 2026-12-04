"""Read Overview key/value cells by the label in column B, address as fallback."""

from __future__ import annotations

from typing import Any

from openpyxl.utils.cell import coordinate_from_string

from pmkit.io.findings import Finding, Severity
from pmkit.io.workbook import RawWorkbook, as_date, as_number, is_blank, is_excel_error
from pmkit.model.schema import OVERVIEW_FIELDS, OVERVIEW_SHEET, Kind

LABEL_COL = 2   # B
VALUE_COL = 3   # C


def read_overview(wb: RawWorkbook) -> tuple[dict[str, Any], list[Finding]]:
    findings: list[Finding] = []
    values: dict[str, Any] = {}
    ws = wb.sheet(OVERVIEW_SHEET)
    if ws is None:
        findings.append(Finding(Severity.ERROR, "MISSING_SHEET", OVERVIEW_SHEET, None, None, None,
                                "The Overview sheet is missing."))
        return values, findings

    label_rows: dict[str, int] = {}
    for row in range(1, ws.max_row + 1):
        label = ws.cell(row, LABEL_COL).value
        if isinstance(label, str) and label.strip():
            label_rows.setdefault(label.strip().lower(), row)

    for f in OVERVIEW_FIELDS:
        row = label_rows.get(f.label.lower())
        if row is None and f.address:
            _, addr_row = coordinate_from_string(f.address)
            found = ws.cell(addr_row, LABEL_COL).value
            if f.required:
                findings.append(Finding(
                    Severity.ERROR, "OVERVIEW_LABEL_MISMATCH", OVERVIEW_SHEET, addr_row, f.label, found,
                    f"Expected the label '{f.label}' in column B; B{addr_row} reads {found!r}. "
                    f"Value not read."))
            continue
        if row is None:
            continue  # optional field without a fixed address, e.g. Currency
        raw = ws.cell(row, VALUE_COL).value
        cell = f"C{row}"
        if is_excel_error(raw):
            findings.append(Finding(Severity.ERROR, "EXCEL_ERROR_VALUE", OVERVIEW_SHEET, row, f.label,
                                    raw, f"{f.label} ({cell}) holds an Excel error."))
            continue
        if is_blank(raw):
            if f.required:
                findings.append(Finding(Severity.ERROR, "MISSING_VALUE", OVERVIEW_SHEET, row, f.label,
                                        None, f"{f.label} ({cell}) is blank."))
            continue
        value: Any = raw
        if f.kind is Kind.DATE:
            value = as_date(raw)
            if value is None:
                findings.append(Finding(Severity.ERROR, "BAD_DATE", OVERVIEW_SHEET, row, f.label, raw,
                                        f"{f.label} ({cell}) is not a date."))
                continue
        elif f.kind in (Kind.NUMBER, Kind.PCT):
            value = as_number(raw)
            if value is None:
                findings.append(Finding(Severity.ERROR, "NON_NUMERIC", OVERVIEW_SHEET, row, f.label, raw,
                                        f"{f.label} ({cell}) is not a number."))
                continue
        elif f.kind is Kind.TEXT:
            # SAP codes may be typed as numbers (11111111); keep them as text without ".0".
            value = str(int(raw)) if isinstance(raw, float) and raw.is_integer() else str(raw)
        values[f.key] = value
    return values, findings
