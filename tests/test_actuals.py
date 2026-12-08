"""Phase 2: the raw-actuals export, task assignment and the merged ledger."""

from datetime import date, datetime

import pytest

from pmkit.calc.assign import assign
from pmkit.calc.plan import Allocation
from pmkit.cli import main
from pmkit.io.importers.company_export import CompanyExportAdapter, parse_document_date
from pmkit.io.loader import load_project
from pmkit.io.workbook import RawTable

HEADERS = ["Project Code", "Project Title", "Document Date", "Cost Type", "Employee Name",
           "Supplier", "Actual Quantity", "Actual Costs"]
OVERVIEW = {"sap_code": "6060977"}
RESOURCES = {"Ana": {"Cost Mode": "Hourly"}, "Project Costs": {"Cost Mode": "Lumpsum"}}


def table(*rows):
    return RawTable("Export", "raw-actuals", HEADERS,
                    [(i + 2, dict(zip(HEADERS, r))) for i, r in enumerate(rows)])


def read(*rows):
    return CompanyExportAdapter().read(table(*rows), OVERVIEW, RESOURCES)


def codes(result):
    return [f.code for f in result.findings]


# --- date parsing ----------------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    (20250119, date(2025, 1, 19)),
    (20250119.0, date(2025, 1, 19)),
    ("20250119", date(2025, 1, 19)),
    (datetime(2025, 1, 19), date(2025, 1, 19)),
    (20251340, None),
    ("19/01/2025", None),
    (None, None),
])
def test_parse_document_date(raw, expected):
    assert parse_document_date(raw) == expected


# --- adapter rules ---------------------------------------------------------------------------

def test_personnel_line_becomes_hours_and_amount():
    r = read((6060977, "P", 20250119, "Personnel Costs", "Ana", None, 8, 400))
    (line,) = r.lines
    assert (line.date, line.resource, line.hours, line.amount, line.status, line.source) == \
           (date(2025, 1, 19), "Ana", 8, 400, "Actual", "Import")


def test_project_costs_line_has_no_hours_and_keeps_supplier():
    r = read((6060977, "P", 20250506, "Project Costs", "Ana", "Thorlabs GmbH", 1, 900))
    (line,) = r.lines
    assert line.resource == "Project Costs" and line.hours is None
    assert "Thorlabs GmbH" in line.note


def test_totals_row_is_control_total_not_a_line():
    r = read((6060977, "P", 20250119, "Personnel Costs", "Ana", None, 1, 10),
             (None, None, None, None, None, None, None, None),
             (None, None, None, None, "Project Costs", None, 700.8, 10))
    assert len(r.lines) == 1 and r.control_total == 10
    assert "IMPORT_TOTAL_MISMATCH" not in codes(r)


def test_control_total_mismatch_warns():
    r = read((6060977, "P", 20250119, "Personnel Costs", "Ana", None, 1, 10),
             (None, None, None, None, None, None, None, 99))
    assert "IMPORT_TOTAL_MISMATCH" in codes(r)


def test_wrong_project_code_is_one_error():
    r = read((1, "P", 20250119, "Personnel Costs", "Ana", None, 1, 10),
             (1, "P", 20250120, "Personnel Costs", "Ana", None, 1, 10))
    assert codes(r).count("PROJECT_CODE_MISMATCH") == 1


def test_unknown_people_are_grouped_into_one_finding():
    r = read(*[(6060977, "P", 20250119, "Personnel Costs", f"X{i}", None, 1, 10) for i in range(30)])
    assert codes(r).count("UNKNOWN_RESOURCE") == 1
    assert len(r.lines) == 30          # still counted in project totals


def test_bad_date_skips_line():
    r = read((6060977, "P", "soon", "Personnel Costs", "Ana", None, 1, 10))
    assert r.lines == [] and "BAD_DATE" in codes(r)


def test_exact_repeats_are_kept_and_noted():
    row = (6060977, "P", 20250119, "Personnel Costs", "Ana", None, 1, 10)
    r = read(row, row)
    assert len(r.lines) == 2 and "EXPORT_DUPLICATE_LINES" in codes(r)


# --- assignment ------------------------------------------------------------------------------

ALLOCS = [
    Allocation("A1", "Ana", "T-1", "Hourly", 50, {1: 30, 2: 10}),
    Allocation("A2", "Ana", "T-2", "Hourly", 50, {1: 10}),
    Allocation("A3", "Bo", "T-3", "Hourly", 50, {5: 8}),
]


def test_given_task_wins():
    assert [(s.task_id, s.fraction, s.route) for s in assign("Ana", 1, "T-9", ALLOCS)] == \
           [("T-9", 1.0, "given")]


def test_pro_rata_to_planned_hours_in_period():
    shares = assign("Ana", 1, None, ALLOCS)
    assert [(s.task_id, s.fraction, s.route) for s in shares] == \
           [("T-1", 0.75, "period_plan"), ("T-2", 0.25, "period_plan")]


def test_single_task_when_no_plan_that_period():
    assert assign("Bo", 9, None, ALLOCS)[0].task_id == "T-3"
    assert assign("Bo", 9, None, ALLOCS)[0].route == "single_task"


def test_unallocated_when_ambiguous_or_unknown():
    assert assign("Ana", 7, None, ALLOCS)[0].route == "unallocated"
    assert assign("Zed", 1, None, ALLOCS)[0].route == "unallocated"
    assert assign(None, 1, None, ALLOCS)[0].route == "unallocated"


# --- the real workbooks ----------------------------------------------------------------------

def test_template_without_export_keeps_costs_rows(template_copy):
    a = load_project(template_copy).actuals
    assert not a.export_present
    actual = sum(x.amount for x in a.lines if x.line.status == "Actual")
    committed = sum(x.amount for x in a.lines if x.line.status == "Committed")
    assert (actual, committed) == (7575, 15000)
    assert a.assignment_summary() == {"given": 7575, "period_plan": 0, "single_task": 0,
                                      "unallocated": 0, "project_level": 0}


def test_anonymous_export(anonymous_copy):
    a = load_project(anonymous_copy).actuals
    exported = [x for x in a.lines if x.line.origin == "export"]
    assert a.export_present and len(exported) == 119
    assert a.control_total == pytest.approx(164915.42)
    assert sum(x.amount for x in exported) == 1190
    assert a.superseded_rows == [2, 3, 4]        # Costs rows with Source = Import
    codes_ = {f.code for f in a.findings}
    assert {"PROJECT_CODE_MISMATCH", "IMPORT_TOTAL_MISMATCH", "IMPORT_ROWS_SUPERSEDED",
            "UNKNOWN_RESOURCE", "UNALLOCATED_ACTUALS"} <= codes_
    # Emp1 is planned on exactly one real task.
    emp1 = [x for x in exported if x.line.resource == "Emp1"]
    assert {(x.task_id, x.route) for x in emp1} == {("6066573-tsk-1", "single_task")}


def test_actuals_cli_writes_csv(anonymous_copy, tmp_path):
    out = tmp_path / "ledger.csv"
    assert main(["actuals", str(anonymous_copy), "--csv", str(out)]) == 0
    lines = out.read_text().splitlines()
    assert lines[0].startswith("origin,sheet,row,date,period,status,source,cost_class")
    assert len(lines) == 1 + 120
