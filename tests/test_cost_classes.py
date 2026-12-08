"""Cost classes (8 Dec 2026): only Hours lines are tied to tasks; Materials, Trips and
Accommodation, Adjustments and Other are project-level costs unless a row names a task."""

from collections import Counter
from datetime import datetime

import openpyxl
import pytest

from pmkit.io.importers.company_export import CompanyExportAdapter
from pmkit.io.loader import load_project
from pmkit.io.workbook import RawTable
from pmkit.model.cost_class import class_for_costs_row, class_for_export
from pmkit.model.schema import DEFAULT_AUX_LISTS

CLASSES = DEFAULT_AUX_LISTS["Cost Class"]


def add_cost_class_column(path, rows: dict[int, dict]):
    """On a TEST COPY: add a 'Cost Class' column to tblCosts and write the given rows.

    rows maps Excel row -> {header: value}; headers are those of tblCosts plus 'Cost Class'.
    """
    wb = openpyxl.load_workbook(path)
    ws = wb["Costs"]
    ws["P1"] = "Cost Class"
    ws.tables["tblCosts"].ref = "A1:P201"
    headers = {ws.cell(1, c).value: c for c in range(1, 17)}
    for r, values in rows.items():
        for h, v in values.items():
            ws.cell(r, headers[h], v)
    wb.save(path)


def codes(project):
    return Counter(f.code for f in project.findings)


def lines_for(project, excel_row):
    return [x for x in project.actuals.lines if x.line.origin == "costs" and x.line.row == excel_row]


# --- pure rules ------------------------------------------------------------------------------

@pytest.mark.parametrize("explicit,mode,hours,expected", [
    ("Trips and Accommodation", "Hourly", 8, "Trips and Accommodation"),   # typed class wins
    (None, "Hourly", 8, "Hours"),
    (None, "Hourly", None, "Other"),
    (None, "Lumpsum", None, "Other"),
    (None, None, None, "Other"),
])
def test_class_for_costs_row(explicit, mode, hours, expected):
    assert class_for_costs_row(explicit, mode, hours) == expected


@pytest.mark.parametrize("cost_type,expected", [
    ("Personnel Costs", ("Hours", True)),
    ("Trips and Accommodation", ("Trips and Accommodation", True)),
    ("Adjustments", ("Adjustments", True)),
    ("Project Costs", ("Other", False)),
    (None, ("Other", False)),
])
def test_class_for_export(cost_type, expected):
    assert class_for_export(cost_type, CLASSES) == expected


# --- Costs table with the new column ---------------------------------------------------------

def test_template_without_column_is_info_only(template_copy):
    p = load_project(template_copy)
    absent = [f for f in p.findings if f.code == "COLUMN_ABSENT"]
    assert len(absent) == 1 and absent[0].severity.value == "info"
    assert p.validation.findings and not [f for f in p.findings if f.severity.value == "error"]


def test_trip_and_adjustment_are_project_level(template_copy):
    add_cost_class_column(template_copy, {
        6: {"Cost ID": "CST-0005", "Date": datetime(2026, 4, 2), "Amount": 640,
            "Status": "Actual", "Cost Class": "Trips and Accommodation", "Notes": "Flight to Munich"},
        7: {"Cost ID": "CST-0006", "Date": datetime(2026, 5, 31), "Amount": -120,
            "Status": "Actual", "Cost Class": "Adjustments"},
    })
    p = load_project(template_copy)
    for row, cls in ((6, "Trips and Accommodation"), (7, "Adjustments")):
        (x,) = lines_for(p, row)
        assert (x.line.cost_class, x.task_id, x.route) == (cls, None, "project_level")
    c = codes(p)
    assert "UNALLOCATED_ACTUALS" not in c          # project-level by design, not a gap
    assert "MISSING_VALUE" not in c                # no resource needed for a trip
    assert p.actuals.by_class() == {"Hours": 7575, "Trips and Accommodation": 640,
                                    "Adjustments": -120}
    assert p.actuals.assignment_summary()["project_level"] == 520


def test_materials_row_naming_a_task_keeps_it(template_copy):
    add_cost_class_column(template_copy, {
        6: {"Cost ID": "CST-0005", "Date": datetime(2026, 4, 2), "Amount": 300,
            "Status": "Actual", "Cost Class": "Materials", "Task ID": "XXX.XXX-tsk-2"},
    })
    (x,) = lines_for(load_project(template_copy), 6)
    assert (x.task_id, x.route) == ("XXX.XXX-tsk-2", "given")


def test_hours_line_needs_a_resource(template_copy):
    add_cost_class_column(template_copy, {
        6: {"Cost ID": "CST-0005", "Date": datetime(2026, 4, 2), "Hours": 5, "Amount": 225,
            "Status": "Actual", "Cost Class": "Hours"},
    })
    f = [f for f in load_project(template_copy).findings if f.code == "MISSING_VALUE"]
    assert f and (f[0].sheet, f[0].row, f[0].field) == ("Costs", 6, "Resource Name")


def test_unknown_class_is_rejected(template_copy):
    add_cost_class_column(template_copy, {2: {"Cost Class": "Coffee"}})
    assert codes(load_project(template_copy))["INVALID_ENUM"] == 1


def test_check_flag_only_for_hours(template_copy):
    # A person's trip is not hours x rate, so it must not trip the CHECK comparison.
    add_cost_class_column(template_copy, {
        6: {"Cost ID": "CST-0005", "Date": datetime(2026, 4, 2), "Resource Name": "Ana Silva",
            "Hours": 1, "Amount": 640, "Status": "Actual", "Cost Class": "Trips and Accommodation"},
    })
    assert "CHECK_FLAG" not in codes(load_project(template_copy))


def test_aux_list_extends_classes(template_copy):
    wb = openpyxl.load_workbook(template_copy)
    aux = wb["Aux"]
    aux["AC1"] = "Cost Class"
    for i, v in enumerate(list(CLASSES) + ["Conference fees"], start=2):
        aux.cell(i, 29, v)
    wb.save(template_copy)
    add_cost_class_column(template_copy, {
        6: {"Cost ID": "CST-0005", "Date": datetime(2026, 4, 2), "Amount": 450,
            "Status": "Actual", "Cost Class": "Conference fees"},
    })
    p = load_project(template_copy)
    assert "INVALID_ENUM" not in codes(p)
    (x,) = lines_for(p, 6)
    assert x.route == "project_level"


# --- export ----------------------------------------------------------------------------------

HEADERS = ["Project Code", "Project Title", "Document Date", "Cost Type", "Employee Name",
           "Supplier", "Actual Quantity", "Actual Costs"]


def test_export_classes():
    rows = [(1, "P", 20250119, "Personnel Costs", "Ana", None, 8, 400),
            (1, "P", 20250120, "Trips and Accommodation", "Ana", "Lufthansa", 1, 650),
            (1, "P", 20250121, "Adjustments", None, None, None, -50),
            (1, "P", 20250122, "Project Costs", "Ana", "Thorlabs GmbH", 1, 900)]
    t = RawTable("Export", "raw-actuals", HEADERS,
                 [(i + 2, dict(zip(HEADERS, r))) for i, r in enumerate(rows)])
    r = CompanyExportAdapter().read(t, {"sap_code": "1"}, {"Ana": {"Cost Mode": "Hourly"}}, CLASSES)
    assert [(l.cost_class, l.resource, l.hours) for l in r.lines] == [
        ("Hours", "Ana", 8), ("Trips and Accommodation", None, None),
        ("Adjustments", None, None), ("Other", None, None)]
    unmapped = [f for f in r.findings if f.code == "EXPORT_COST_TYPE_UNMAPPED"]
    assert len(unmapped) == 1 and "Project Costs (1)" in unmapped[0].value


def test_anonymous_export_project_costs_are_project_level(anonymous_copy):
    a = load_project(anonymous_copy).actuals
    project_costs = [x for x in a.lines if x.line.origin == "export" and x.line.cost_class == "Other"]
    assert len(project_costs) == 6 and {x.route for x in project_costs} == {"project_level"}
