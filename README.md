# pmkit

Read-only analytics layer over project-control workbooks (template v3). Reads workbooks,
validates them, computes PM analytics and emits schema-versioned JSON. It never writes to a
source workbook.

```
pip install -e ".[dev]"     # -e matters: switching branches then changes what runs
pytest
pmkit --version           # the minor version is the plan phase, e.g. 0.4 = Phase 4
pmkit validate path/to/project.xlsx --out out/      # findings, sheet/row/field, JSON
pmkit actuals path/to/project.xlsx --csv ledger.csv # export + Costs merged, task assignment
pmkit project path/to/project.xlsx --out out/ --currency EUR  # project JSON, one dated file per run
```

Actuals: when the workbook has an `Export` table on the `raw-actuals` sheet (the company
export pasted as-is), it is read in full as the record of imported actuals; Costs rows marked
`Source = Import` are then ignored so nothing counts twice. Export lines carry no task, so each
is assigned by rule: pro rata to the resource's planned hours in that period, else its only
planned task, else "unallocated" (project totals only).

Cost classes: Hours, Materials, Trips and Accommodation, Adjustments, Other (extendable with a
`Cost Class` list on Aux). Only **Hours** lines are tied to tasks. The other classes are
project-level costs by design (they still count in every project total), unless a Costs row
names a Task ID itself. Costs takes an optional `Cost Class` column; without it, a row for an
hourly resource with hours is Hours and anything else is Other. Export lines: `Personnel Costs`
is Hours, a Cost Type that already is a class name is used as is, and anything else is Other.

The plan, phases and contract outline live in the project's plan document; the JSON
contract is in `docs/json-schema.md` and `schema/`.

Every `pmkit project` run writes a new file, `<workbook>_<YYYY-MM-DD_HHMMSS>.json` (local time),
into the `--out` folder, so earlier runs are kept as snapshots of the plan over time. Use
`--overwrite` to write a single `<workbook>.json` that is replaced on each run instead.

Progress (exercise 6) reports four cost-weighted measures and CPI, per task and for the
project. A blank % Complete is treated as not assessed and the task is left out of value and
schedule progress; pass `--blank-pct zero` to count it as 0% instead.

Required capacity (exercise 3) works backwards from the budget: the hours and people FTE
needed to spend it at the plan's blended rate, for the whole project and for what is left,
next to the team's total Max FTE.

Deliverables and events are reported with their flags recomputed against the as-of date, and
merged into one calendar sorted by date. A cancelled deliverable is flagged CANCELLED rather
than OVERDUE. `--due-soon-days` changes the DUE SOON window (default 30).

## Portfolio

```
pmkit portfolio path/to/projects --out path/to/runs [--as-of 2026-06-30] [--resources file.xlsx]
```

The projects folder holds one subfolder per project, each with its tracking workbook at the
top level and any auxiliary files in subfolders. When a project folder holds more than one
workbook, `pc-<folder name>.xlsx` is used. On Windows, put paths with spaces in quotes
(`--out "C:\OneDrive - TNO\runs"`); a backslash before a space is refused. Put `resources.xlsx` at the root (start from `docs/resources-template.xlsx`). It needs a
table named `tblGlobalResources` with the columns Resource Name, Type, Available FTE, From, To
and Notes. Available FTE is the person's or instrument's total availability across all
projects. Add more than one row, with From/To dates, when that availability changes over time.

Each run writes a new dated folder with `portfolio.json` and every project's JSON. The main
output is `capacity`: each person's and instrument's load per month, summed over every
project, against that availability.

A run can report errors even when `pmkit validate` finds none in any workbook. Those come from
checks across projects or on the shared resources file, such as two projects with the same SAP
code, or two project workbooks at the top of one folder. The terminal lists them under
"Portfolio checks" and marks the project they concern.

Settings can also go in `pmkit.toml` at the root: `output_dir`, `resources_file`, `currency`,
`blank_pct`, `due_soon_days` and `workbooks`. A `workbooks` list replaces the folder scan.
Command-line options take precedence.

Actual burn (exercise 5) gives the spend curve per period (planned, actual, committed and
their cumulatives), the actual linear and trailing rates, and how they compare with the
required rates. Rates count Actual lines only, so a purchase order logged as Committed does
not inflate them. `--trailing-periods` sets the trailing window (default 3).

Forecasting (exercise 7) shows three estimates at completion side by side: remaining plan,
CPI-based and spend curve, each with its assumptions. The headline is the remaining plan until
CPI is mature (3 periods of actuals and 50% value progress), then CPI-based. The completion
date comes from Earned Schedule.

Every project document also carries a `crosscheck` block. It compares pmkit's figures with
the values Excel shows, at the workbook's Report date, and explains the known differences,
such as inclusive task durations. Any other difference becomes a `CROSSCHECK_MISMATCH`
warning. A workbook saved without recalculation gets a `STALE_OR_MISSING_CACHE` warning.

Thresholds that are judgement calls can be changed: `--burn-tolerance` (default 0.10: a burn
rate within 10% of required is on track) and `--comparison-thresholds ON_TRACK BREACH`
(default 0.05 0.15, for the gaps between progress measures). The same settings go in
pmkit.toml as `burn_tolerance`, `comparison_on_track` and `comparison_breach`.
