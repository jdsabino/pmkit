"""Phase 3: budget block, exercise 1 distribution, reconciliation. Figures are the brief's
worked example (template v3 as shipped) unless stated."""

import json
from datetime import date, datetime
from pathlib import Path

import openpyxl
import pytest

from pmkit.calc.budget import BudgetEntry, MoneyLine, Resource, compute_budget, reconcile
from pmkit.calc.plan import Allocation
from pmkit.cli import main
from pmkit.io.loader import load_project
from pmkit.report.project import project_document

SCHEMA = Path(__file__).parents[1] / "schema" / "project.schema.json"


@pytest.fixture
def doc(template_copy):
    return project_document(load_project(template_copy), None, "EUR")


def by(rows, key):
    return {r[key]: r for r in rows}


# --- the worked example ----------------------------------------------------------------------

def test_budget_totals(doc):
    b = doc["budget"]
    assert b["available"] is True
    assert (b["total_budget"], b["planned"], b["contingency"], b["headroom"]) == \
           (60000, 30000, 3000, 27000)
    assert (b["actual"], b["committed"], b["consumed"], b["remaining"]) == \
           (7575, 15000, 22575, 37425)
    assert b["budget_log_envelope"] == 60000
    assert b["actual_by_class"] == {"Hours": 7575}


def test_distribution_by_type(doc):
    t = by(doc["budget"]["distribution_by_type"], "type")
    assert (t["People"]["planned"], t["People"]["planned_pct"]) == (12000, 0.4)
    assert (t["Equipment"]["planned"], t["Equipment"]["planned_pct"]) == (3000, 0.1)
    assert (t["Subcontracting"]["planned"], t["Subcontracting"]["planned_pct"]) == (15000, 0.5)
    assert t["People"]["actual"] == 7575 and t["People"]["actual_hours"] == 155
    assert t["Subcontracting"]["committed"] == 15000
    assert sum(r["planned_pct"] for r in t.values()) == pytest.approx(1)


def test_distribution_by_resource(doc):
    r = by(doc["budget"]["distribution_by_resource"], "resource")
    assert {k: v["planned"] for k, v in r.items()} == \
           {"Acme Ltd": 15000, "Ana Silva": 7200, "Bruno Costa": 4800, "Test Rig": 3000}
    assert r["Ana Silva"]["actual"] == 5175 and r["Ana Silva"]["actual_hours"] == 115
    assert r["Acme Ltd"]["planned_hours"] == 0          # lumpsum: no capacity demand


def test_reconciliation(doc):
    rec = doc["budget"]["reconciliation"]
    assert rec["reported_balance"] == 31200
    assert (rec["ledger_balance_net_of_commitments"], rec["drift_net_of_commitments"]) == (37425, -6225)
    assert (rec["ledger_balance_actuals_only"], rec["drift_actuals_only"]) == (52425, -21225)


def test_project_block(doc):
    p = doc["project"]
    assert (p["periods_total"], p["periods_elapsed"]) == (12, 6)
    assert (p["currency"], p["currency_source"]) == ("EUR", "config")


def test_documents_match_schema(doc, anonymous_copy):
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA.read_text())
    jsonschema.validate(doc, schema)
    jsonschema.validate(project_document(load_project(anonymous_copy), None), schema)


# --- as_of and gating ------------------------------------------------------------------------

def test_as_of_excludes_later_lines(template_copy):
    d = project_document(load_project(template_copy, as_of=date(2026, 2, 28)), date(2026, 2, 28))
    b = d["budget"]
    assert (b["actual"], b["committed"]) == (7575, 0)     # PO dated 2026-03-15 is after as_of
    assert b["basis"]["lines_after_as_of_excluded"] == 1
    assert b["reconciliation"] is None and b["reconciliation_reason"] == "NO_REPORTED_BALANCE"
    assert d["project"]["periods_elapsed"] == 2


def test_wrong_export_blocks_budget_keeping_every_key(anonymous_copy):
    b = project_document(load_project(anonymous_copy), None)["budget"]
    assert b["available"] is False and b["reason"] == "VALIDATION_ERROR"
    assert [f["code"] for f in b["blocking_findings"]] == ["PROJECT_CODE_MISMATCH"]
    assert b["actual"] is None and "distribution_by_type" in b


def test_orphan_task_alone_does_not_block_budget(template_copy):
    wb = openpyxl.load_workbook(template_copy)
    wb["Resource map"]["C2"] = "XXX.XXX-tsk-99"
    wb.save(template_copy)
    assert project_document(load_project(template_copy), None)["budget"]["available"] is True


def test_missing_rate_blocks_budget(template_copy):
    wb = openpyxl.load_workbook(template_copy)
    wb["Resources"]["E2"] = None
    wb.save(template_copy)
    b = project_document(load_project(template_copy), None)["budget"]
    assert b["available"] is False
    assert "HOURLY_WITHOUT_RATE" in [f["code"] for f in b["blocking_findings"]]


def test_currency_from_overview_label(template_copy):
    wb = openpyxl.load_workbook(template_copy)
    wb["Overview"]["B23"], wb["Overview"]["C23"] = "Currency", "CHF"
    wb.save(template_copy)
    p = project_document(load_project(template_copy), None, "EUR")["project"]
    assert (p["currency"], p["currency_source"]) == ("CHF", "overview")


def test_no_currency_is_null_with_reason(template_copy):
    p = project_document(load_project(template_copy), None)["project"]
    assert (p["currency"], p["currency_reason"]) == (None, "NOT_SET")


# --- pure function edge cases ----------------------------------------------------------------

RES = {"Ana": Resource("Ana", "People", "Hourly")}


def test_project_level_costs_fall_in_the_no_resource_row():
    lines = [MoneyLine(date(2026, 1, 5), "Actual", 640, None, "Trips and Accommodation"),
             MoneyLine(date(2026, 1, 6), "Actual", -40, None, "Adjustments"),
             MoneyLine(date(2026, 1, 7), "Forecast", 999, None, "Other")]
    b = compute_budget(1000, 0, [], RES, lines, [], date(2026, 6, 30))
    none_row = [r for r in b.by_type if r.key is None][0]
    assert none_row.actual == 600 and b.actual == 600
    assert b.forecast == 999 and b.consumed == 600       # forecast never consumed
    assert b.actual_by_class == {"Adjustments": -40, "Trips and Accommodation": 640}


def test_planned_pct_null_when_nothing_planned():
    b = compute_budget(1000, 0, [], RES, [MoneyLine(None, "Actual", 5, "Ana", "Hours", 1)], [], None)
    assert all(r.planned_pct is None for r in b.by_resource)


def test_revision_after_as_of_not_in_envelope():
    entries = [BudgetEntry(date(2026, 1, 1), "Baseline", 1000),
               BudgetEntry(date(2026, 9, 1), "Revision", 200)]
    b = compute_budget(1000, 0, [], RES, [], entries, date(2026, 6, 30))
    assert b.budget_log_envelope == 1000


def test_latest_reported_balance_is_used():
    entries = [BudgetEntry(date(2026, 3, 31), "Reported Balance", 900),
               BudgetEntry(date(2026, 6, 30), "Reported Balance", 700)]
    lines = [MoneyLine(date(2026, 2, 1), "Actual", 100, "Ana", "Hours"),
             MoneyLine(date(2026, 5, 1), "Actual", 200, "Ana", "Hours")]
    rec = reconcile(1000, lines, entries, date(2026, 12, 31))
    assert (rec.entry_date, rec.ledger_balance_actuals_only, rec.drift_actuals_only) == \
           (date(2026, 6, 30), 700, 0)


def test_cli_project_writes_json(template_copy, tmp_path):
    assert main(["project", str(template_copy), "--out", str(tmp_path), "--currency", "EUR",
                 "--overwrite"]) == 0
    d = json.loads((tmp_path / "template-v3.json").read_text())
    assert d["budget"]["remaining"] == 37425
