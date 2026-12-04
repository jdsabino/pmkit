import json
from pathlib import Path

import pytest

from pmkit.cli import main

jsonschema = pytest.importorskip("jsonschema")
SCHEMA = Path(__file__).parents[1] / "schema" / "project.schema.json"


@pytest.mark.parametrize("fixture", ["template_copy", "anonymous_copy"])
def test_validation_output_matches_schema(fixture, request, tmp_path):
    path = request.getfixturevalue(fixture)
    main(["validate", str(path), "--out", str(tmp_path), "--quiet"])
    doc = json.loads((tmp_path / f"{path.stem}.validation.json").read_text())
    jsonschema.validate(doc, json.loads(SCHEMA.read_text()))
