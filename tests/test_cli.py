import json

from pmkit.cli import main


def test_no_command_prints_help(capsys):
    assert main([]) == 0
    assert "validate" in capsys.readouterr().out


def test_unimplemented_command_exits_nonzero():
    assert main(["portfolio"]) == 2


def test_validate_template_writes_json(template_copy, tmp_path, capsys):
    out = tmp_path / "out"
    assert main(["validate", str(template_copy), "--out", str(out), "--quiet"]) == 0
    doc = json.loads((out / f"{template_copy.stem}.validation.json").read_text())
    assert doc["as_of"] == "2026-06-30"
    assert doc["as_of_source"] == "report_date"
    assert doc["validation"]["status"] == "warnings"
    assert doc["validation"]["counts"]["error"] == 0


def test_validate_exits_1_on_errors(anonymous_copy):
    assert main(["validate", str(anonymous_copy), "--quiet"]) == 1


def test_project_writes_json_for_dateless_deliverables(anonymous_copy, tmp_path):
    # Excel caches 0 as the Due Date of a deliverable with no dates; openpyxl reads it as 00:00.
    main(["project", str(anonymous_copy), "--out", str(tmp_path / "out"), "--overwrite"])
    doc = json.loads((tmp_path / "out" / "pc-anonymous.json").read_text(encoding="utf-8"))
    due = [i for i in doc["crosscheck"]["items"] if i["field"] == "Due Date"]
    assert len(due) == 11
    assert {(i["excel"], i["pmkit"], i["explanation"]) for i in due} == \
        {("1899-12-30", None, "EXCEL_ZERO_DATE")}
