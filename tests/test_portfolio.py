"""Phase 9: portfolio. Discovery, shared resources file, cross-project capacity, roll-ups."""

import json
import shutil
from datetime import date
from pathlib import Path

import openpyxl
import pytest
from openpyxl.worksheet.table import Table

from pmkit.calc.portfolio_capacity import spread_to_months
from pmkit.cli import main
from pmkit.io.discover import discover
from pmkit.io.global_resources import read_global_resources

FIXTURES = Path(__file__).parent / "fixtures"
SCHEMA = Path(__file__).parents[1] / "schema" / "portfolio.schema.json"


def make_project(folder: Path, sap: str, ana_hours: float | None = None, currency=None) -> Path:
    folder.mkdir(parents=True)
    path = folder / f"{folder.name}.xlsx"
    shutil.copy(FIXTURES / "template-v3.xlsx", path)
    wb = openpyxl.load_workbook(path)
    wb["Overview"]["C5"] = sap
    if ana_hours is not None:                         # ALC-001: Ana on T1..T3
        for col in "KLM":
            wb["Resource map"][f"{col}2"] = ana_hours
    if currency:
        ov = wb["Overview"]
        ov["B40"], ov["C40"] = "Currency", currency
    wb.save(path)
    (folder / "aux").mkdir()
    shutil.copy(FIXTURES / "template-v3.xlsx", folder / "aux" / "old-version.xlsx")
    return path


def make_resources(path: Path, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Resources"
    ws.append(["Resource Name", "Type", "Available FTE", "From", "To", "Notes"])
    for r in rows:
        ws.append(list(r) + [None] * (6 - len(r)))
    ws.add_table(Table(displayName="tblGlobalResources", ref=f"A1:F{len(rows) + 1}"))
    wb.save(path)


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "projects"
    for i, sap in enumerate(("P-100", "P-200", "P-300")):
        make_project(r / f"Project {sap}", sap, ana_hours=96)      # 0.6 FTE at 160 h/month
    (r / "Empty folder").mkdir()
    make_resources(r / "resources.xlsx", [
        ("Ana Silva", "People", 1),
        ("Bruno Costa", "People", 0.5),
        ("Test Rig", "Equipment", 0.25, date(2026, 1, 1), date(2026, 2, 28)),
        ("Test Rig", "Equipment", 1, date(2026, 3, 1), None),
    ])
    return r


def run(root, tmp_path, *extra):
    out = tmp_path / "out"
    code = main(["portfolio", str(root), "--out", str(out), "--as-of", "2026-06-30", *extra])
    runs = sorted(out.iterdir())
    return code, runs[-1], json.loads((runs[-1] / "portfolio.json").read_text())


def by_res(doc):
    return {r["resource"]: r for r in doc["capacity"]["by_resource"]}


# --- discovery ---------------------------------------------------------------------------

def test_discovery_takes_top_level_workbook_only(root):
    d = discover(root)
    assert [p.parent.name for p in d.workbooks] == ["Project P-100", "Project P-200", "Project P-300"]
    assert all("aux" not in p.parts for p in d.workbooks)
    assert [f.code for f in d.findings] == ["NO_PROJECT_WORKBOOK"]


def test_two_workbooks_in_one_folder_is_ambiguous(root):
    shutil.copy(FIXTURES / "template-v3.xlsx", root / "Project P-100" / "copy.xlsx")
    d = discover(root)
    assert len(d.workbooks) == 2
    assert "AMBIGUOUS_PROJECT_WORKBOOK" in {f.code for f in d.findings}


def test_pc_folder_name_wins_when_a_folder_has_several_workbooks(root):
    folder = root / "Project P-100"
    shutil.copy(folder / "Project P-100.xlsx", folder / "PC-project_p-100.xlsx")
    d = discover(root)
    assert folder / "PC-project_p-100.xlsx" in d.workbooks and len(d.workbooks) == 3
    codes = {f.code for f in d.findings}
    assert "PROJECT_WORKBOOK_BY_NAME" in codes and "AMBIGUOUS_PROJECT_WORKBOOK" not in codes


def test_folder_of_earlier_runs_is_not_a_project(root, tmp_path):
    run(root, tmp_path)
    shutil.copytree(tmp_path / "out", root / "portfolio-files")   # runs kept under the root
    d = discover(root)
    assert "portfolio-files" not in {f.value for f in d.findings}


def test_backslash_escaped_spaces_are_refused(root, tmp_path, capsys):
    out = str(tmp_path / "One\\ -\\ Drive")
    assert main(["portfolio", str(root), "--out", out]) == 2
    assert "quotes" in capsys.readouterr().err
    assert not (tmp_path / "One\\ -\\ Drive").exists()


def test_lock_files_and_underscore_folders_are_skipped(root):
    (root / "Project P-100" / "~$Project P-100.xlsx").write_bytes(b"lock")
    make_project(root / "_archive", "P-999")
    assert len(discover(root).workbooks) == 3


# --- the key case: 0.6 FTE on three projects ----------------------------------------------

def test_person_at_point_six_on_three_projects_is_overallocated(root, tmp_path):
    code, folder, doc = run(root, tmp_path)
    ana = by_res(doc)["Ana Silva"]
    jan = ana["by_month"][0]
    assert jan["month"] == "2026-01"
    assert jan["by_project"] == {"P-100": 96, "P-200": 96, "P-300": 96}
    assert (jan["hours"], jan["fte"], jan["available_fte"]) == (288, 1.8, 1)
    assert jan["utilisation_pct"] == 1.8 and jan["overallocated"] is True
    assert ana["overallocated_months"] == ["2026-01", "2026-02", "2026-03"]
    assert "Ana Silva" in doc["capacity"]["overallocated_resources"]
    # ... while each project on its own is fine.
    for p in doc["projects"]:
        assert "Ana Silva" not in p["overallocated_resources"]


def test_instrument_availability_over_time(root, tmp_path):
    rig = by_res(run(root, tmp_path)[2])["Test Rig"]
    assert rig["unit"] == "hours"
    m = {x["month"]: x for x in rig["by_month"]}
    assert m["2026-02"]["hours"] == 150               # 50 h x 3 projects
    assert m["2026-02"]["available_hours"] == 40      # 0.25 x 160
    assert m["2026-02"]["overallocated"] is True
    assert m["2026-03"]["available_hours"] == 160 and m["2026-03"]["overallocated"] is False


def test_resource_missing_from_global_file(root, tmp_path):
    make_resources(root / "resources.xlsx", [("Ana Silva", "People", 1)])
    doc = run(root, tmp_path)[2]
    bruno = by_res(doc)["Bruno Costa"]
    assert bruno["availability_reason"] == "NOT_IN_GLOBAL_FILE"
    assert bruno["by_month"][0]["available_hours"] is None and not bruno["overallocated"]
    codes = {f["code"] for f in doc["validation"]["findings"]}
    assert "GLOBAL_RESOURCE_UNKNOWN" in codes


def test_no_global_file(root, tmp_path):
    (root / "resources.xlsx").unlink()
    doc = run(root, tmp_path)[2]
    assert by_res(doc)["Ana Silva"]["availability_reason"] == "NO_GLOBAL_FILE"
    assert "GLOBAL_RESOURCES_MISSING" in {f["code"] for f in doc["validation"]["findings"]}


# --- roll-ups, calendar, validation, output -----------------------------------------------

def test_rollups(root, tmp_path):
    doc = run(root, tmp_path)[2]
    b = doc["rollups"]["budget"]
    assert b["total_budget"] == 180000 and len(b["projects_included"]) == 3
    assert b["consumed"] == 3 * 22575
    burn = doc["rollups"]["burn"]
    assert burn["period_type"] == "Month" and burn["required_linear_per_period"] == 15000


def test_mixed_currency_is_not_summed(tmp_path):
    r = tmp_path / "projects"
    make_project(r / "A", "P-1", currency="EUR")
    make_project(r / "B", "P-2", currency="CHF")
    b = run(r, tmp_path)[2]["rollups"]["budget"]
    assert b["reason"] == "MIXED_CURRENCY" and b["total_budget"] is None


def test_calendar_merged_across_projects(root, tmp_path):
    cal = run(root, tmp_path)[2]["calendar"]
    assert len(cal) == 3 * 8
    assert [c["project"] for c in cal[:3]] == ["P-100", "P-200", "P-300"]   # same date, by key
    assert all(c["days_to_date"] is not None for c in cal if c["date"])


def test_validation_is_consolidated_with_project_key(root, tmp_path):
    doc = run(root, tmp_path)[2]
    projects = {f["project"] for f in doc["validation"]["findings"]}
    assert {"P-100", "P-200", "P-300", None} <= projects


def test_duplicate_sap_code(tmp_path):
    r = tmp_path / "projects"
    make_project(r / "A", "P-1")
    make_project(r / "B", "P-1")
    code, folder, doc = run(r, tmp_path)
    assert code == 1
    assert [p["key"] for p in doc["projects"]] == ["P-1", "P-1@B"]
    assert "DUPLICATE_PROJECT" in {f["code"] for f in doc["validation"]["findings"]}


def test_portfolio_errors_validate_cannot_see_are_printed(tmp_path, capsys):
    """Each workbook validates without errors, yet the run has errors: the terminal says why."""
    r = tmp_path / "projects"
    make_project(r / "A", "P-1")
    make_project(r / "B", "P-1")                       # same SAP code as A
    c = make_project(r / "C", "P-3")
    shutil.copy(c, r / "C" / "C - copy.xlsx")          # two project workbooks in one folder
    capsys.readouterr()
    code, _, doc = run(r, tmp_path)
    out = capsys.readouterr().out
    assert code == 1
    assert {p["validation_status"] for p in doc["projects"]} != {"errors"}
    dup = next(f for f in doc["validation"]["findings"] if f["code"] == "DUPLICATE_PROJECT")
    assert dup["project"] == "P-1@B" and "A/" in dup["message"] and "B/" in dup["message"]
    assert "+1 portfolio error" in out
    assert "DUPLICATE_PROJECT" in out and "AMBIGUOUS_PROJECT_WORKBOOK" in out
    assert "portfolio: errors" in out


def test_clean_portfolio_prints_no_portfolio_errors(root, tmp_path, capsys):
    capsys.readouterr()
    run(root, tmp_path)
    out = capsys.readouterr().out
    assert "portfolio error" not in out and "DUPLICATE_PROJECT" not in out


def test_dated_run_folder_keeps_every_run(root, tmp_path):
    _, first, doc = run(root, tmp_path)
    _, second, _ = run(root, tmp_path)
    assert first != second and first.exists()
    assert sorted(p.name for p in (first / "projects").iterdir()) == \
        ["P-100.json", "P-200.json", "P-300.json"]
    assert doc["projects"][0]["output_file"] == "projects/P-100.json"


def test_out_inside_a_project_folder_is_refused(root):
    assert main(["portfolio", str(root), "--out", str(root / "Project P-100" / "out")]) == 2


def test_config_file(root, tmp_path):
    (root / "pmkit.toml").write_text('output_dir = "_runs"\nblank_pct = "zero"\n')
    assert main(["portfolio", str(root), "--as-of", "2026-06-30"]) == 0
    run_dir = next((root / "_runs").iterdir())
    doc = json.loads((run_dir / "projects" / "P-100.json").read_text())
    assert doc["progress"]["blank_pct"] == "zero"
    assert len(discover(root).workbooks) == 3         # the output folder is not a project


def test_portfolio_matches_schema(root, tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    doc = run(root, tmp_path)[2]
    jsonschema.validate(doc, json.loads(SCHEMA.read_text()))


# --- pure pieces --------------------------------------------------------------------------

def test_spread_weeks_over_months():
    s = spread_to_months(date(2026, 1, 29), date(2026, 2, 4), 70)   # 3 days Jan, 4 days Feb
    assert s == {"2026-01": pytest.approx(30), "2026-02": pytest.approx(40)}


def test_global_file_overlap(tmp_path):
    p = tmp_path / "r.xlsx"
    make_resources(p, [("Ana", "People", 1, date(2026, 1, 1), date(2026, 6, 30)),
                       ("Ana", "People", 0.5, date(2026, 6, 1), None)])
    g = read_global_resources(p)
    assert "AVAILABILITY_OVERLAP" in {f.code for f in g.findings}
    assert g.resources["Ana"].fte_on(date(2026, 6, 15)) == 1
