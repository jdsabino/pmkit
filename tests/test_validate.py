"""Phase 1: the validator on the two real workbooks plus targeted broken copies."""

import hashlib
import os
from collections import Counter
from datetime import date, datetime

import openpyxl
import pytest

from pmkit.cli import main
from pmkit.io.findings import Severity
from pmkit.io.validate import validate
from pmkit.io.workbook import open_workbook


def codes(result, severity=None):
    return Counter(f.code for f in result.findings if severity is None or f.severity is severity)


def run(path, **kw):
    return validate(open_workbook(path), **kw)


# --- template v3 as shipped ------------------------------------------------------------------

def test_template_has_no_errors(template_copy):
    r = run(template_copy)
    assert codes(r, Severity.ERROR) == Counter()


def test_template_expected_warnings(template_copy):
    r = run(template_copy)
    assert codes(r, Severity.WARNING) == Counter({"PLAN_BELOW_ENVELOPE": 1, "COMMITMENT_STALE": 1,
                                                  "NO_AVAILABILITY": 1})   # Test Rig


def test_template_overview_read_by_label(template_copy):
    r = run(template_copy)
    assert r.overview["sap_code"] == "XXX.XXX"
    assert r.overview["total_budget"] == 60000
    assert r.overview["t1_start"] == date(2026, 1, 1)


def test_template_allocations_recomputed_from_t_cells(template_copy):
    r = run(template_copy)
    by_id = {a.alloc_id: a for a in r.allocations}
    assert by_id["ALC-001"].planned_hours == 160 and by_id["ALC-001"].planned_cost == 7200
    assert by_id["ALC-004"].planned_hours == 0 and by_id["ALC-004"].planned_cost == 15000
    assert sum(a.planned_cost for a in r.allocations) == 30000
    assert sum(a.planned_hours for a in r.allocations) == 340


def test_commitment_not_stale_before_90_days(template_copy):
    r = run(template_copy, as_of=date(2026, 5, 1))
    assert "COMMITMENT_STALE" not in codes(r)


# --- the anonymised real workbook ------------------------------------------------------------

def test_anonymous_workbook_findings(anonymous_copy):
    r = run(anonymous_copy)
    c = codes(r)
    assert c["ORPHAN_TASK_ID"] == 8          # 4 Resource map rows + 4 Costs rows
    assert c["DUPLICATE_ID"] == 1            # DEL-002 twice
    assert c["PLAN_WINDOW_SHORT"] == 2       # T1 before start; T24 before end
    assert c["DELIVERABLE_NO_BASELINE"] == 11
    assert c["BUDGET_ENVELOPE_MISMATCH"] == 1
    assert c["OPENPYXL_NOTICE"] == 1         # Excel's x14 data validation


# --- targeted broken workbooks ---------------------------------------------------------------

def _edit(path, sheet, cell, value):
    """Edit a *test copy* to create a broken input. Never used on a source workbook."""
    wb = openpyxl.load_workbook(path)
    wb[sheet][cell] = value
    wb.save(path)


@pytest.mark.parametrize("sheet,cell,value,code", [
    ("WBS", "G2", 1.5, "PCT_OUT_OF_RANGE"),
    ("WBS", "G2", "#VALUE!", "EXCEL_ERROR_VALUE"),
    ("WBS", "D2", "soon", "BAD_DATE"),
    ("WBS", "E2", datetime(2025, 1, 1), "END_BEFORE_START"),
    ("Resource map", "B2", "Nobody", "UNKNOWN_RESOURCE"),
    ("Resource map", "C2", "XXX.XXX-tsk-99", "ORPHAN_TASK_ID"),
    ("Resource map", "K2", "lots", "NON_NUMERIC"),
    ("Costs", "K2", "Spent", "INVALID_ENUM"),
    ("Costs", "J2", 9999, "CHECK_FLAG"),
    ("Resources", "E2", None, "HOURLY_WITHOUT_RATE"),
    ("Resources", "G2", "Maybe", "INVALID_ENUM"),
    ("Deliverables", "A3", "DEL-001", "DUPLICATE_ID"),
    ("Budget Log", "C2", "Revision", "NO_BASELINE"),
    ("Overview", "B21", "Budget", "OVERVIEW_LABEL_MISMATCH"),
    ("WBS", "G3", None, "PCT_BLANK"),
    ("WBS", "N3", "XXX.XXX-tsk-42", "ORPHAN_PREDECESSOR"),
    ("Resource map", "AH2", 10, "ALLOCATION_OUTSIDE_TASK_WINDOW"),
    ("Costs", "B6", datetime(2026, 5, 1), "ROW_WITHOUT_ID"),
])
def test_broken_input_is_reported(template_copy, sheet, cell, value, code):
    _edit(template_copy, sheet, cell, value)
    r = run(template_copy)
    hits = [f for f in r.findings if f.code == code]
    assert hits, f"expected {code}, got {codes(r)}"
    assert hits[0].sheet in (sheet, "Overview")


def test_findings_name_sheet_row_and_field(template_copy):
    _edit(template_copy, "WBS", "G2", 1.5)
    f = next(f for f in run(template_copy).findings if f.code == "PCT_OUT_OF_RANGE")
    assert (f.sheet, f.row, f.field, f.value) == ("WBS", 2, "% Complete", 1.5)


# --- read-only guarantee (brief 3.1) -------------------------------------------------------

def test_cli_never_modifies_the_workbook(template_copy, tmp_path):
    before = (hashlib.sha256(template_copy.read_bytes()).hexdigest(),
              os.stat(template_copy).st_mtime_ns)
    main(["validate", str(template_copy), "--out", str(tmp_path / "o"), "--quiet"])
    after = (hashlib.sha256(template_copy.read_bytes()).hexdigest(),
             os.stat(template_copy).st_mtime_ns)
    assert before == after
