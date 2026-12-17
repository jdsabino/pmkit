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
    schema = json.loads(SCHEMA.read_text())
    # `pmkit validate` emits the header and the validation block only.
    schema["required"] = ["schema_version", "generated_at", "as_of", "source_file", "validation"]
    jsonschema.validate(doc, schema)


def test_schema_frozen_at_1_0(template_copy):
    from pmkit import SCHEMA_VERSION
    from pmkit.io.loader import load_project
    from pmkit.report.project import project_document
    assert SCHEMA_VERSION == "1.0"
    assert project_document(load_project(template_copy), None)["schema_version"] == "1.0"
