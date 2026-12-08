"""Adapter for the company-system export pasted into the raw-actuals sheet (table Export).

Seen in the sample (pc-anonymous.xlsx): Project Code, Project Title, Document Date as
YYYYMMDD whole numbers, Cost Type (Personnel Costs / Project Costs), Employee Name,
Supplier, Actual Quantity, Actual Costs; blank pre-sized rows; one trailing totals row
with no code and no date. Every line is an actual: the export has no status, no task
and no transaction ID.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime

from pmkit.io.findings import Finding, Severity
from pmkit.io.importers.base import ActualLine, ImportResult
from pmkit.io.workbook import RawTable, as_number, is_blank, is_excel_error
from pmkit.model.cost_class import HOURS, class_for_export
from pmkit.model.schema import DEFAULT_AUX_LISTS

PERSONNEL = "Personnel Costs"
PROJECT_COSTS = "Project Costs"
SHEET = "raw-actuals"


def parse_document_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, int) and 19000101 <= value <= 29991231:
        try:
            return date(value // 10000, value // 100 % 100, value % 100)
        except ValueError:
            return None
    return None


def _code(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip() or None


class CompanyExportAdapter:
    name = "company_export"

    def read(self, table: RawTable | None, overview: dict, resources: dict[str, dict],
             classes: tuple[str, ...] = DEFAULT_AUX_LISTS["Cost Class"]) -> ImportResult:
        result = ImportResult()
        if table is None:
            return result
        sap = overview.get("sap_code")
        unknown_people: dict[str, list[int]] = defaultdict(list)
        wrong_code: list[tuple[int, str]] = []
        totals: list[tuple[int, float]] = []
        seen: Counter = Counter()
        unmapped: Counter = Counter()

        for row, v in table.rows:
            if all(is_blank(x) for x in v.values()):
                continue
            code = _code(v.get("Project Code"))
            raw_date = v.get("Document Date")
            amount_raw = v.get("Actual Costs")
            if code is None and is_blank(raw_date):
                amount = as_number(amount_raw)
                if amount is not None:
                    totals.append((row, amount))
                    continue
            if any(is_excel_error(x) for x in v.values()):
                result.findings.append(Finding(Severity.ERROR, "EXCEL_ERROR_VALUE", SHEET, row,
                                               None, None, "Export line holds an Excel error."))
                continue
            d = parse_document_date(raw_date)
            if d is None:
                result.findings.append(Finding(Severity.ERROR, "BAD_DATE", SHEET, row,
                                               "Document Date", raw_date,
                                               "Document Date is not a YYYYMMDD date; line skipped."))
                continue
            amount = as_number(amount_raw)
            if amount is None:
                result.findings.append(Finding(Severity.ERROR, "NON_NUMERIC", SHEET, row,
                                               "Actual Costs", amount_raw,
                                               "Actual Costs is not a number; line skipped."))
                continue
            if sap and code and code != sap:
                wrong_code.append((row, code))

            cost_type = str(v.get("Cost Type") or "").strip()
            employee = str(v.get("Employee Name") or "").strip() or None
            supplier = str(v.get("Supplier") or "").strip() or None
            qty = as_number(v.get("Actual Quantity"))
            cost_class, mapped = class_for_export(cost_type, classes)
            if not mapped:
                unmapped[cost_type or "(blank)"] += 1
            hours: float | None = None
            if cost_class == HOURS:
                resource = employee
                hours = qty
                if employee and employee not in resources:
                    unknown_people[employee].append(row)
            elif cost_type == PROJECT_COSTS and PROJECT_COSTS in resources:
                resource = PROJECT_COSTS
            else:
                resource = None     # project-level cost: no resource needed

            note = " / ".join(x for x in (supplier, employee if cost_class != HOURS else None) if x)
            key = tuple(v.get(h) for h in table.headers)
            seen[key] += 1
            result.lines.append(ActualLine("export", SHEET, row, d, resource, None, hours, amount,
                                           "Actual", "Import", None, note or None, cost_class))

        result.present = bool(result.lines)
        if unmapped:
            listed = ", ".join(f"{k} ({n})" for k, n in unmapped.most_common())
            result.findings.append(Finding(
                Severity.INFO, "EXPORT_COST_TYPE_UNMAPPED", SHEET, None, "Cost Type", listed,
                f"Cost Type(s) {listed} are not one of the cost classes ({', '.join(classes)}); "
                f"counted as Other at project level."))
        if wrong_code:
            rows = [r for r, _ in wrong_code]
            codes = sorted({c for _, c in wrong_code})
            result.findings.append(Finding(
                Severity.ERROR, "PROJECT_CODE_MISMATCH", SHEET, rows[0], "Project Code",
                ", ".join(codes),
                f"{len(rows)} export line(s) carry project code {', '.join(codes)}, but the SAP code "
                f"on Overview is {sap}. Is this the right export?"))
        if unknown_people:
            names = sorted(unknown_people, key=lambda n: unknown_people[n][0])
            n_rows = sum(len(r) for r in unknown_people.values())
            shown = ", ".join(names[:10]) + (f" and {len(names) - 10} more" if len(names) > 10 else "")
            result.findings.append(Finding(
                Severity.WARNING, "UNKNOWN_RESOURCE", SHEET, unknown_people[names[0]][0],
                "Employee Name", len(names),
                f"{len(names)} employee name(s) on {n_rows} line(s) are not in Resources: {shown}. "
                f"Their cost counts in project totals but in no task, and their hours in no "
                f"capacity figure."))
        if len(totals) > 1:
            result.findings.append(Finding(
                Severity.WARNING, "IMPORT_MULTIPLE_TOTALS", SHEET, totals[1][0], None, len(totals),
                "More than one totals row found; only the last is used as the control total."))
        if totals:
            row, control = totals[-1]
            result.control_total = control
            summed = sum(line.amount for line in result.lines)
            if round(summed - control, 2) != 0:
                result.findings.append(Finding(
                    Severity.WARNING, "IMPORT_TOTAL_MISMATCH", SHEET, row, "Actual Costs", control,
                    f"The export's totals row says {control:,.2f}, but the {len(result.lines)} lines "
                    f"read sum to {summed:,.2f}. Lines may be missing or filtered."))
        dups = sum(c - 1 for c in seen.values() if c > 1)
        if dups:
            result.findings.append(Finding(
                Severity.INFO, "EXPORT_DUPLICATE_LINES", SHEET, None, None, dups,
                f"{dups} line(s) are exact repeats of another line. Kept: the export has no "
                f"transaction ID to tell a repeat from a genuine second posting."))
        return result
