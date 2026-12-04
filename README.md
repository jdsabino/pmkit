# pmkit

Read-only analytics layer over project-control workbooks (template v3). Reads workbooks,
validates them, computes PM analytics and emits schema-versioned JSON. It never writes to a
source workbook.

```
pip install -e ".[dev]"
pytest
pmkit --version
```

The plan, phases and contract outline live in the project's plan document; the JSON
contract is in `docs/json-schema.md` and `schema/`.
