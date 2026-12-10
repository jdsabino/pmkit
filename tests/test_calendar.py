"""Phase 8: deliverables, events and the merged calendar, flags recomputed against as_of."""

from collections import Counter
from datetime import date

import openpyxl
import pytest

from pmkit.calc.calendar import DeliverableInput, flag, variance_days
from pmkit.cli import main
from pmkit.io.loader import load_project
from pmkit.report.project import project_document


def doc(path, as_of=None, **kw):
    return project_document(load_project(path, as_of=as_of), as_of, **kw)


def _d(**kw):
    base = dict(id="D", row=2, code=None, name=None, kind="Deliverable", nature=None,
                task_id=None, baseline=None, forecast=None, actual=None, status=None, pct=None,
                responsible=None)
    base.update(kw)
    return DeliverableInput(**base)


def test_flags_match_excel_cached_values(template_copy):
    """The template's cached Flag / Days to Due / Variance, at its Report date (2026-06-30)."""
    wb = openpyxl.load_workbook(template_copy, data_only=True, read_only=True)
    cached = {r[0]: (r[10], r[13], r[14]) for r in wb["Deliverables"].iter_rows(
        min_row=2, max_row=5, values_only=True)}
    items = {i["id"]: i for i in doc(template_copy)["deliverables"]["items"]}
    assert set(items) == set(cached)
    for i, (var, days, flg) in cached.items():
        assert (items[i]["variance_days"], items[i]["days_to_due"], items[i]["flag"]) == \
            (var, days, flg)


def test_event_days_match_excel(template_copy):
    wb = openpyxl.load_workbook(template_copy, data_only=True, read_only=True)
    cached = {r[0]: (r[5], r[12]) for r in wb["Events"].iter_rows(min_row=2, max_row=5,
                                                                  values_only=True)}
    for e in doc(template_copy)["events"]["items"]:
        assert (e["project"], e["days_to_event"]) == cached[e["id"]]


def test_flags_move_with_as_of(template_copy):
    d = date(2026, 5, 1)
    items = {i["id"]: i["flag"] for i in doc(template_copy, d)["deliverables"]["items"]}
    assert items == {"DEL-001": "DONE", "MS-001": "DUE SOON", "DEL-002": "OK", "DEL-003": "OK"}


def test_due_soon_window(template_copy):
    items = {i["id"]: i["flag"] for i in doc(template_copy, due_soon_days=45)["deliverables"]["items"]}
    assert items["DEL-003"] == "DUE SOON"             # 31 days out


def test_calendar_merged_and_sorted(template_copy):
    cal = doc(template_copy)["calendar"]
    assert [c["id"] for c in cal["items"]] == [
        "EVT-001", "DEL-001", "EVT-002", "MS-001", "DEL-002", "EVT-003", "DEL-003", "EVT-004"]
    del1 = cal["items"][1]
    assert (del1["date"], del1["title"], del1["flag"]) == ("2026-03-28", "D1.1 - Requirements specification", "DONE")
    assert cal["sources_missing"] == []


def test_dateless_deliverables_are_no_date_not_overdue(anonymous_copy):
    d = doc(anonymous_copy)
    assert d["deliverables"]["available"] is True     # a duplicate ID does not block the list
    flags = Counter(i["flag"] for i in d["deliverables"]["items"])
    assert flags["NO DATE"] == 11 and flags["OVERDUE"] == 0
    assert d["calendar"]["items"][-1]["date"] is None # undated last


def test_cancelled_is_not_overdue():
    d = _d(baseline=date(2026, 1, 1), status="Cancelled")
    assert flag(d, date(2026, 6, 1)) == "CANCELLED"
    assert flag(_d(baseline=date(2026, 1, 1), actual=date(2026, 1, 3), status="Cancelled"),
                date(2026, 6, 1)) == "DONE"


def test_variance():
    assert variance_days(_d(baseline=date(2026, 1, 10), forecast=date(2026, 1, 25))) == 15
    assert variance_days(_d(baseline=date(2026, 1, 10), forecast=date(2026, 1, 25),
                            actual=date(2026, 1, 8))) == -2
    assert variance_days(_d(forecast=date(2026, 1, 25))) is None


def test_bad_date_blocks_deliverables_only(template_copy):
    wb = openpyxl.load_workbook(template_copy)
    wb["Deliverables"]["G2"] = "soon"                 # Baseline Date
    wb.save(template_copy)
    d = doc(template_copy)
    assert d["deliverables"]["available"] is False and d["deliverables"]["items"] is None
    assert d["events"]["available"] is True
    assert d["calendar"]["sources_missing"] == ["deliverables"]
    assert {c["source"] for c in d["calendar"]["items"]} == {"event"}


def test_cli_due_soon_flag(template_copy, tmp_path):
    assert main(["project", str(template_copy), "--out", str(tmp_path / "o"),
                 "--due-soon-days", "45"]) in (0, 1)
