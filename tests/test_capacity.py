"""Phase 5, exercise 4: per-resource, per-period capacity against Max FTE."""

import openpyxl
import pytest

from pmkit.calc.capacity import CapacityResource, compute_capacity
from pmkit.calc.plan import Allocation
from pmkit.io.loader import load_project
from pmkit.report.project import project_document


def capacity(path):
    return project_document(load_project(path), None)["capacity"]


def by_res(cap):
    return {r["resource"]: r for r in cap["by_resource"]}


def set_cells(path, sheet, cells):
    wb = openpyxl.load_workbook(path)
    for ref, v in cells.items():
        wb[sheet][ref] = v
    wb.save(path)


# --- the worked example ----------------------------------------------------------------------

def test_period_hours_and_people_fte(template_copy):
    c = capacity(template_copy)
    assert c["available"] and c["period_hours"] == 160       # 4 weeks x 40 h
    ana = by_res(c)["Ana Silva"]
    assert [p["fte"] for p in ana["by_period"]] == [0.375, 0.375, 0.25]
    assert ana["average_fte"] == 0.333                       # Excel's Capacity FTE
    assert (ana["peak_period"], ana["peak_fte"]) == (1, 0.375)


def test_ceiling_from_max_fte(template_copy):
    bruno = by_res(capacity(template_copy))["Bruno Costa"]
    assert bruno["max_fte"] == 0.5
    assert [(p["available_hours"], p["utilisation_pct"]) for p in bruno["by_period"]] == \
           [(80, 0.5), (80, 0.5)]
    assert bruno["overallocated"] is False


def test_instrument_in_hours_without_fte(template_copy):
    c = capacity(template_copy)
    rig = by_res(c)["Test Rig"]
    assert rig["unit"] == "hours" and rig["average_fte"] is None
    assert [p["hours"] for p in rig["by_period"]] == [50, 50]
    assert rig["max_fte_reason"] == "NO_AVAILABILITY"
    assert c["resources_without_availability"] == ["Test Rig"]
    assert [p["instrument_hours"] for p in c["by_period"]] == [0, 50, 50]


def test_lumpsum_consumes_no_capacity(template_copy):
    c = capacity(template_copy)
    assert c["excluded_lumpsum_resources"] == ["Acme Ltd"]
    assert "Acme Ltd" not in by_res(c)


def test_project_totals_by_period(template_copy):
    c = capacity(template_copy)
    assert [(p["people_hours"], p["people_fte"]) for p in c["by_period"]] == \
           [(100, 0.625), (100, 0.625), (40, 0.25)]


# --- over-allocation and availability ---------------------------------------------------------

def test_overallocation_is_per_period(template_copy):
    # Ana averages 0.333 FTE; with a 0.35 ceiling only T1 and T2 (0.375) are over.
    set_cells(template_copy, "Resources", {"F2": 0.35})
    c = capacity(template_copy)
    ana = by_res(c)["Ana Silva"]
    assert ana["average_fte"] < 0.35
    assert ana["overallocated_periods"] == [1, 2]
    assert c["overallocated_resources"] == ["Ana Silva"]


def test_instrument_availability(template_copy):
    # Test Rig available a quarter of the week: 40 h per period, 50 h planned -> over.
    set_cells(template_copy, "Resources", {"F4": 0.25})
    rig = by_res(capacity(template_copy))["Test Rig"]
    assert [p["utilisation_pct"] for p in rig["by_period"]] == [1.25, 1.25]
    assert rig["overallocated_periods"] == [2, 3]


def test_zero_ceiling_with_work_is_over_without_infinity():
    r = {"X": CapacityResource("X", "People", "Hourly", 0.0)}
    cap = compute_capacity([Allocation("A", "X", "T", "Hourly", 10, {1: 5})], r, 40, 4)
    (load,) = cap.resources[0].by_period
    assert load.utilisation is None and load.over


def test_bad_max_fte_blocks_capacity_only(template_copy):
    set_cells(template_copy, "Resources", {"F2": "full"})
    d = project_document(load_project(template_copy), None)
    assert d["capacity"]["available"] is False
    assert d["budget"]["available"] is True


def test_no_availability_warning(template_copy):
    codes = [f.code for f in load_project(template_copy).findings]
    assert codes.count("NO_AVAILABILITY") == 1
