# pmkit JSON contract

Schema version **0.1** (skeleton). Frozen at 1.0 after the portfolio phase; from then on,
adding a field is a minor bump and renaming or removing one is a major bump.

## Conventions

- `_pct` is a fraction 0-1; `_days` calendar days; `_hours`; `_fte`; `_date` ISO date;
  `_per_period` money per period. Unsuffixed money is in `project.currency`.
- A value that cannot be computed is `null` with a sibling `<key>_reason` from the reason enum
  in `schema/project.schema.json`. Never 0, never absent.
- Every computed block carries a `basis` object: statuses included, denominator, weighting,
  blank rule, EV rule, method, as_of.

The machine-readable schema lives in `schema/`; tests validate every emitted document against it.
Blocks are documented here as each phase lands.

## Header (every document)

| Key | Type | Meaning |
| --- | --- | --- |
| `schema_version` | string | `MAJOR.MINOR` of this contract |
| `generated_at` | date-time, UTC | When pmkit ran |
| `as_of` | date or null | Analysis date: `--as-of`, else the workbook's Report date |
| `as_of_source` | `cli` \| `report_date` | Where `as_of` came from |
| `source_file` | string | Workbook file name |
| `source_sha256` | hex string | Hash of the workbook bytes that were read |
| `pmkit_version` | string | Package version |

## `validation`

| Key | Type | Meaning |
| --- | --- | --- |
| `status` | `ok` \| `warnings` \| `errors` | Worst severity present |
| `counts` | object | Number of findings per severity |
| `findings[]` | array | One per problem, sorted errors first |

Each finding: `severity` (`error` blocks dependent figures; `warning` and `info` never block),
`code` (stable, upper snake case), `sheet`, `row` (Excel row number as seen in Excel, or null for
whole-table or project-level findings), `field` (column header or Overview label), `value` (the
offending value, dates as ISO strings) and `message` (plain-language explanation).
