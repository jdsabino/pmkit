"""Cross-check against Excel's cached values."""

from datetime import date, time, timedelta

import openpyxl

from pmkit.io.loader import load_project
from pmkit.report.crosscheck import Collector, _jsonable, crosscheck
from pmkit.report.project import project_document


def test_template_matches_except_known_differences(template_copy):
    d = project_document(load_project(template_copy), None)
    c = d["crosscheck"]
    assert c["as_of"] == "2026-06-30"
    assert c["summary"]["mismatch"] == 0 and c["summary"]["missing_cache"] == 0
    assert c["summary"]["match"] > 60
    explained = {(i["field"], i["explanation"]) for i in c["items"]}
    assert explained == {("Duration", "INCLUSIVE_DURATION"),
                         ("Schedule progress", "INCLUSIVE_DURATION")}
    sched = next(i for i in c["items"] if i["field"] == "Schedule progress")
    assert (sched["excel"], sched["pmkit"]) == (0.455672, 0.45625)


def test_checked_at_report_date_whatever_as_of(template_copy):
    d = project_document(load_project(template_copy, as_of=date(2026, 3, 1)), date(2026, 3, 1))
    assert d["crosscheck"]["as_of"] == "2026-06-30"
    assert d["crosscheck"]["summary"]["mismatch"] == 0


def test_dateless_deliverables_explained(anonymous_copy):
    c = project_document(load_project(anonymous_copy), None)["crosscheck"]
    assert c["summary"]["mismatch"] == 0
    codes = {i["explanation"] for i in c["items"]}
    assert codes == {"EXCEL_ZERO_DATE"}
    overdue = next(i for i in c["items"] if i["field"] == "Overdue")
    assert (overdue["excel"], overdue["pmkit"]) == (11, 0)


def test_unexplained_difference_is_a_warning(template_copy):
    p = load_project(template_copy)
    row, values = p.validation.tables["tblResourceMap"].rows[0]
    values["Planned Cost"] = 9999                       # as if Excel's cache were stale
    d = project_document(p, None)
    assert d["crosscheck"]["summary"]["mismatch"] == 1
    f = [x for x in d["validation"]["findings"] if x["code"] == "CROSSCHECK_MISMATCH"]
    assert len(f) == 1 and (f[0]["sheet"], f[0]["row"], f[0]["field"]) == \
        ("Resource map", row, "Planned Cost")


def test_saved_without_recalculation(template_copy):
    wb = openpyxl.load_workbook(template_copy)          # openpyxl drops cached values on save
    wb["WBS"]["G2"] = 0.9
    wb.save(template_copy)
    d = project_document(load_project(template_copy), None)
    assert d["crosscheck"]["summary"]["mismatch"] == 0
    assert d["crosscheck"]["summary"]["missing_cache"] > 0
    stale = {f["sheet"] for f in d["validation"]["findings"] if f["code"] == "STALE_OR_MISSING_CACHE"}
    assert {"WBS", "Resource map"} <= stale
    assert d["progress"]["value_progress"] is not None  # pmkit's own figures are unaffected


def test_no_report_date(template_copy):
    p = load_project(template_copy)
    p.validation.overview.pop("report_date")
    block, findings = crosscheck(p, project_document(p, date(2026, 6, 30), with_crosscheck=False))
    assert (block["available"], block["reason"], findings) == (False, "NO_REPORT_DATE", [])


def test_collector_text_and_numbers():
    c = Collector()
    c.add("Events", 2, "E1", "Project", 11111111, "11111111")
    c.add("X", 3, None, "Due", date(2026, 3, 31), "2026-03-31")
    c.add("X", 4, None, "Cost", 100.004, 100.0, 0.01)
    c.add("X", 5, None, "Cost", None, 0.0, 0.01)        # nothing on either side: not checked
    assert [k.status for k in c.checks] == ["match", "match", "match"]


def test_times_and_durations_are_serialisable():
    assert [_jsonable(v) for v in (time(12, 30), timedelta(hours=30), 1.23456789, None)] == \
        ["12:30:00", "1 day, 6:00:00", 1.234568, None]
