"""Each `pmkit project` run is kept as a dated file in the same folder (8 Dec 2026)."""

import json
from datetime import datetime

from pmkit.cli import main, snapshot_path


def test_name_has_local_date_and_time(tmp_path):
    p = snapshot_path(tmp_path, "proj", datetime(2026, 12, 9, 9, 5, 7))
    assert p.name == "proj_2026-12-09_090507.json"


def test_never_reuses_an_existing_name(tmp_path):
    now = datetime(2026, 12, 9, 9, 5, 7)
    (tmp_path / "proj_2026-12-09_090507.json").write_text("{}")
    assert snapshot_path(tmp_path, "proj", now).name == "proj_2026-12-09_090507-2.json"


def test_runs_accumulate(template_copy, tmp_path):
    out = tmp_path / "out"
    for _ in range(3):
        assert main(["project", str(template_copy), "--out", str(out)]) == 0
    files = sorted(out.glob("template-v3_*.json"))
    assert len(files) == 3
    assert all(json.loads(f.read_text())["budget"]["remaining"] == 37425 for f in files)


def test_overwrite_keeps_one_file(template_copy, tmp_path):
    out = tmp_path / "out"
    for _ in range(2):
        main(["project", str(template_copy), "--out", str(out), "--overwrite"])
    assert [f.name for f in out.iterdir()] == ["template-v3.json"]
