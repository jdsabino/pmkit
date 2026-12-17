# pmkit JSON contract

Schema version **1.0**, frozen on 17 Dec 2026 (pmkit 1.0.0). From here on:

- **Adding a field** is a minor bump: 1.1, 1.2 and so on. A viewer built for 1.0 keeps working.
- **Renaming or removing a field, or changing what it means**, is a major bump to 2.0.
- `schema_version` in every document is the contract version. `pmkit_version` is the version
  of the software that produced the document. A viewer chooses how to render by
  `schema_version`.

Documents written by pmkit before 1.0.0 all say `0.1`, even though their shapes differ.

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

## Blocks that can be unavailable

Every computed block carries `available` (boolean), `reason` (`VALIDATION_ERROR` or null) and
`blocking_findings[]` (code, sheet, row, field of each error that stopped it). When
`available` is false every other key of the block is still present, valued null. A block is
only blocked by errors in the inputs it uses: an orphan Task ID, for instance, does not block
the budget, because no budget figure depends on tasks.

## `project`

`sap_code`, `name`, `description`, `start_date`, `end_date`, `report_date`, `period_type`,
`t1_start`, `hours_per_week`, `weeks_per_period`, `total_budget`, `contingency_pct` as typed on
Overview. `periods_total` counts periods from the one holding the start date to the one holding
the end date; `periods_elapsed` counts whole periods of the project ended on or before `as_of`.
`currency` comes from an optional `Currency` label on Overview (`currency_source: "overview"`),
else from `--currency` / config (`"config"`), else null with `currency_reason: "NOT_SET"`.

## `budget` (exercise 1)

| Key | Meaning |
| --- | --- |
| `total_budget` | Overview Total budget (the envelope) |
| `budget_log_envelope` | Baseline + Revisions on or before `as_of`, for comparison |
| `planned`, `planned_hours` | Recomputed from the Resource map T cells (lumpsum T cells are money, no hours) |
| `contingency`, `planned_with_contingency`, `headroom` | `planned × contingency_pct`; `total_budget − planned − contingency` |
| `actual`, `committed`, `consumed`, `remaining` | Actual only; Committed only; their sum; `total_budget − consumed` |
| `forecast_rows_total` | Forecast lines, never part of any other figure |
| `actual_by_class` | Actual money per cost class (Hours, Materials, Trips and Accommodation, Adjustments, Other, ...) |
| `distribution_by_type[]` | Per resource type: `planned`, `planned_hours`, `planned_pct` (of total planned), `actual`, `committed`, `actual_hours`, `cost_mode` when the whole type shares one |
| `distribution_by_resource[]` | The same per resource, plus its `type` |
| `reconciliation` | Latest Reported Balance on or before `as_of` against the ledger at that date, both net of commitments and actuals only, with the drift (reported − ledger) for each; null with `reconciliation_reason: "NO_REPORTED_BALANCE"` when there is none |
| `basis` | Statuses per figure, sources, formulas, and how many lines dated after `as_of` were left out |

Lines with no known resource (project-level cost classes, employees missing from Resources)
are grouped in one distribution row whose `type` and `resource` are null, so the rows always
add up to the totals.

## `burn` (exercise 2; actual burn is added in a later phase)

| Key | Meaning |
| --- | --- |
| `required_linear_per_period` | `total_budget / periods_total`: the constant spend per period that exhausts the envelope over the project |
| `required_to_go_per_period` | `(total_budget − consumed) / periods_remaining`, consumed = Actual + Committed; negative when already overspent; null with `required_to_go_reason: "NO_REMAINING_PERIODS"` after the last period |
| `periods_total`, `periods_elapsed`, `periods_remaining` | As in `project`; remaining = total − elapsed |

Shares the budget's gating: when `budget.available` is false, so is `burn`.

## `capacity` (exercise 4, this project only)

`period_hours` = weeks per period × hours per week (flat). Per resource in `by_resource[]`:
`unit` is `fte` for People and `hours` for instruments and other hourly resources (their
`fte` fields are null); `max_fte` is the ceiling on this project, read for instruments as
availability (1 = a full working week), null with `max_fte_reason: "NO_AVAILABILITY"` when
blank; `planned_hours`, `periods_used`, `average_fte` (Excel's Capacity FTE, which hides
peaks), `peak_*`, and `by_period[]` with `hours`, `fte`, `available_hours`, `utilisation_pct`
(hours ÷ available; above 1 is over) and `overallocated`. Over-allocation is judged per period,
never on the average. `by_period[]` at block level sums people hours, people FTE and instrument
hours. `excluded_lumpsum_resources` lists lumpsum resources, which consume no capacity.
Cross-project load (the same person on several projects) comes with the portfolio.

## `progress` (exercise 6)

Four measures, cost-weighted (`weighting: "cost"`), all fractions (0.47 = 47%):

| Key | Definition |
| --- | --- |
| `budget_progress` | (Actual + Committed, every line) ÷ Overview Total budget |
| `value_progress` | Σ(pct × planned_cost) ÷ Σ(planned_cost), over assessed tasks |
| `effort_progress` | Actual hours of every hourly resource, people and equipment ÷ planned hours; `effort_progress_people` counts People only |
| `schedule_progress` | Σ(duration × pct) ÷ Σ(duration), duration = End − Start + 1 calendar days (inclusive; the workbook's Overview omits the + 1) |
| `cpi` | earned value ÷ every Actual line; null when actual cost is 0, never infinity |
| `cpi_tasks_only` | earned value ÷ Actual lines assigned to a WBS task (leaves out trips, adjustments and other project-level classes) |
| `unweighted_mean_pct` | plain mean of % Complete, shown only for comparison |

There are only two independent inputs: the Costs ledger (budget, effort) and the human
% Complete (value, schedule). Value and schedule share an input, so their agreement is not
corroboration; the informative comparisons are value vs budget and value vs effort.

`blank_pct` (`exclude` by default, `zero` with `--blank-pct zero`): with `exclude`, a blank
% Complete means not assessed; the task drops out of value, schedule and earned value and is
listed in `excluded_tasks`, while its costs still count in budget, effort and CPI.

`tasks[]` gives per task: dates, inclusive `duration_days`, `pct_complete` (null with
`pct_reason: "NOT_ASSESSED"`), planned cost and hours, `earned_value`, actual cost, committed,
actual hours, `effort_progress` and `cpi` (null with `cpi_reason` `NO_ACTUAL_COST` or
`NOT_ASSESSED`). At task level value progress is just `pct_complete`.

Tautology check: when % Complete is within 2 percentage points of actual ÷ planned hours
(`PCT_TRACKS_EFFORT`) or actual ÷ planned cost (`PCT_TRACKS_COST`) on at least 80% of at least
three comparable tasks, a warning is added to `validation`. It flags a symptom only.

Gating: errors on the budget's inputs, on WBS Task ID, dates or % Complete, or on Resource map
or Costs Task ID block the whole block.

## `required_capacity` (exercise 3)

The capacity needed to spend the budget at the planned blended rate, as a sanity check on
whether the budget is deliverable with the team.

| Key | Meaning |
| --- | --- |
| `blended_rate` | planned hourly cost ÷ planned hours, hourly resources only (people and equipment); `blended_rate_people` and `blended_rate_other` split it |
| `planned_lumpsum`, `lumpsum_to_come` | fixed-price plan, and the part of it not yet consumed (per resource) |
| `period_hours` | weeks per period × hours per week |
| `team_max_fte` | sum of Max FTE of the People allocated on the project (null with `NO_AVAILABILITY` if any is blank) |
| `planned_people_fte` | the plan's own average people FTE over the project |
| `whole_project`, `to_go` | each: `envelope`, `required_hours`, `required_people_hours`, `required_other_hours`, `required_people_fte`, `periods`, `reason` |

`whole_project.envelope` = total budget − planned lumpsum (contingency is not held back);
`to_go.envelope` = total budget − consumed − lumpsum still to come, over the remaining periods.
Required hours = envelope ÷ blended rate, split between people and other hourly resources in
the plan's hour mix; required people FTE = required people hours ÷ (periods × period hours).
Compare `required_people_fte` with `team_max_fte`. Blocked when either `budget` or `capacity`
is blocked.

## `deliverables`, `events`, `calendar`

Excel's Due Date, Variance, Days to Due, Flag and Days to Event are recomputed against
`as_of` (brief 6.3); the cached Excel values are not read.

`deliverables.items[]`: `due_date` = Forecast if set, else Baseline (Baseline is contractual
and never moves); `variance_days` = Actual − Baseline, else Forecast − Baseline (positive is
late; null without a baseline); `days_to_due` = due − as_of; `flag` is `DONE` (Actual Date
set), `CANCELLED` (Status Cancelled, pmkit's addition; Excel shows OVERDUE), `NO DATE`,
`OVERDUE`, `DUE SOON` (within `--due-soon-days`, default 30) or `OK`. `pct_complete` is
informational; WBS % Complete drives progress.

`events.items[]`: the event fields, `project` = Overview SAP code (the key for merging events
across projects), `days_to_event` = Start − as_of.

`calendar.items[]`: deliverables and events on one timeline: `source`, `project`, `id`, `date`
(a deliverable's Actual Date when done, else its due date; an event's Start Date), `end_date`,
`type` (Deliverable / Milestone, or the Event Type), `title`, `status`, `flag`,
`days_to_date`. Sorted by date, undated items last. The calendar is always available; a
blocked source is left out and named in `sources_missing`.

# Portfolio document (`schema/portfolio.schema.json`)

`pmkit portfolio <root> --out <dir>` scans the immediate subfolders of `<root>`. In each one it
takes the single workbook at the top level that contains `tblWBS`; when there are several, it
takes the one named `pc-<folder name>.xlsx` (case, spaces, `-` and `_` ignored). It never looks
inside subfolders, and it skips folders whose name starts with `_` or `.` and folders that hold
earlier portfolio runs. Each run writes a new dated
folder, `<dir>/<YYYY-MM-DD_HHMMSS>/`, holding `portfolio.json` and `projects/<key>.json` (the
full project documents). Every project is computed at the same `as_of`, which is `--as-of`, or
today when it is not given (`as_of_source: "today"`).

| Key | Meaning |
| --- | --- |
| `projects[]` | One summary per project. `key` is the Overview SAP code; the folder name is used when the code is missing, and `<code>@<folder>` when two projects share a code (`DUPLICATE_PROJECT`). Each summary has its validation status and counts, budget figures, the to-go burn rate, the four progress measures and CPI, the required people FTE to go next to `team_max_fte`, counts of deliverable flags, the resources over-allocated within that project, and `output_file` |
| `validation` | Every project's findings, each tagged with `project`, plus the portfolio's own findings. A portfolio finding about one project (`DUPLICATE_PROJECT`, `NO_SAP_CODE`) carries that project's key; the others have `project: null`. Portfolio findings never appear in `pmkit validate`, so a run can have errors while every workbook validates clean; the terminal lists them under "Portfolio checks" |
| `rollups.budget` | Total budget, planned, actual, committed, consumed and remaining, summed over projects whose budget is available. These are null with `MIXED_CURRENCY` when the projects use different currencies |
| `rollups.burn` | Sums of the required linear and to-go rates. These are null with `MIXED_PERIOD_TYPE` or `MIXED_CURRENCY` |
| `capacity.by_resource[]` | One entry per resource across every project: `projects`, `planned_hours`, the peak month, `overallocated_months`, and `by_month[]`. Each month has `hours`, `by_project`, `fte` (People only), `available_fte`, `available_hours`, `utilisation_pct` and `overallocated` |
| `calendar[]` | Every project's calendar entries on one timeline, sorted by date, then by project |

Cross-project capacity is computed per calendar month. Each project's planned periods are
spread over months in proportion to the days they share, so projects with different period
types still add up. `month_hours` comes from `--month-hours`, otherwise from the monthly
projects' own weeks per period × hours per week, otherwise 160. Availability comes from the
shared resources file (`<root>/resources.xlsx`, or `--resources`). That file holds a table
`tblGlobalResources` with the columns Resource Name, Type, Available FTE, From, To and Notes.
Available FTE is the total across all projects; for an instrument, it is the share of working
time the instrument can be used. A resource can have several rows with From/To dates when its
availability changes over time, and the value on the 15th of each month is the one used. A
resource that is not in the file shows `availability_reason: "NOT_IN_GLOBAL_FILE"` and is never
flagged as over-allocated.

Portfolio finding codes:

- `ROOT_NOT_FOUND`, `AMBIGUOUS_PROJECT_WORKBOOK`, `DUPLICATE_PROJECT`, `AVAILABILITY_OVERLAP` (errors)
- `NO_SAP_CODE`, `GLOBAL_RESOURCES_MISSING`, `GLOBAL_RESOURCE_UNKNOWN`, `RESOURCE_TYPE_MISMATCH` (warnings)
- `NO_PROJECT_WORKBOOK`, `PROJECT_WORKBOOK_BY_NAME` (info)

## `actual_burn` (exercise 5)

Rates use **Actual lines only**: a Committed PO consumes budget but must not raise the burn
rate (brief 6.2). Committed is still shown per period and in `consumed_to_date`.

| Key | Meaning |
| --- | --- |
| `actual_linear_per_period` | actual to date ÷ `periods_elapsed` (the same count as `burn`); null with `NO_ACTUALS` on an empty ledger |
| `actual_trailing_per_period` | actual in the last `trailing_n` complete periods ÷ `trailing_n` (`--trailing-periods`, default 3); null with `INSUFFICIENT_HISTORY` before `trailing_n` periods have ended |
| `vs_required_linear` | the linear rate against `burn.required_linear_per_period` |
| `vs_required_to_go` | the trailing rate (current pace) against `burn.required_to_go_per_period` (pace needed from now) |
| `series[]` | per T period: `planned` (Resource map), `actual`, `committed`, `actual_change` and `actual_change_pct` (period over period), `cum_planned`, `cum_actual`, `cum_consumed`, `complete` (ended by as_of) and `in_future` (starts after as_of) |

Each `vs_*` has `actual_per_period`, `required_per_period`, `difference` (actual − required),
`difference_pct` (actual ÷ required − 1) and `state` (`over`, `under` or `on`). Actuals dated
before T1 enter `cum_actual` from the first period (`actual_before_t1`); undated actuals count in
the totals only (`actual_undated`). Shares the budget's gating.

## `forecast` (exercise 7)

Three cost methods shown side by side and never averaged (decision 4.2). BAC is the planned
cost; AC is every Actual line; EV is `progress.earned_value`.

| Method | EAC | Refused when |
| --- | --- | --- |
| `remaining_plan` | AC + (BAC − EV) | never |
| `cpi_based` | AC + (BAC − EV) ÷ CPI | CPI is null (`NO_ACTUAL_COST`) |
| `curve` | AC + trailing actual rate × periods remaining | fewer than 6 periods of actuals (`INSUFFICIENT_HISTORY`) |

Every ETC is at least the open commitments (`etc_floored_at_commitments`), because a PO already
raised gets paid whatever the method says. Each method also gives `vac` (BAC − EAC),
`vac_envelope` (total budget − EAC), `hours_to_complete`, `implied_fte_to_complete` (people
share of those hours over the remaining periods), `assumptions[]` and `subjective_inputs[]`
(% Complete for the two EV-based methods).

`headline_method` is `remaining_plan` until CPI is mature, meaning at least 3 periods of actuals
and value progress of 0.5 or more; after that it is `cpi_based`. `eac`, `etc` and `vac` at
block level are the headline method's. `confidence` is `low` until CPI is mature and `medium`
after that.

`earned_schedule` (Lipke 2003): `es_periods` is the point in the plan's time-phased value that
EV has reached. `at_periods` is the time elapsed, counting the current period by days.
`spi_t` = ES ÷ AT, `planned_duration_periods` is the number of periods until planned value
reaches BAC, and `ieac_t_periods` = planned duration ÷ SPI(t). `forecast_completion_date` is
that many periods after the start of T1. The block is blocked when `budget`, `progress` or
`actual_burn` is blocked.

## `crosscheck` (Excel's cached values)

pmkit never takes Excel's formula results as inputs. This block compares them with pmkit's own
figures, which are recomputed at the workbook's Report date (`as_of` here). That is the date
Excel's formulas use, whatever `--as-of` is. The cells checked are:

- **WBS:** Duration, Planned and Actual Hours, Planned and Actual Cost, Committed, Earned Value
- **Resource map:** Planned Hours, Planned Cost, Periods Used, Capacity FTE
- **Deliverables:** Due Date, Variance, Days to Due, Flag
- **Events:** Project, Days to Event
- **Overview:** the computed plan, consumption, progress and deliverable cells, found by their labels

`summary` counts each check as `match`, `explained`, `mismatch` or `missing_cache`. `items[]`
lists every check that is not a match, with `sheet`, `row`, `id`, `field`, both values and
`explanation`. `explanations` maps each explanation code to its text:

| Code | Why the numbers differ |
| --- | --- |
| `INCLUSIVE_DURATION` | pmkit counts End − Start + 1 days; the workbook omits the + 1 |
| `ACTUALS_FROM_EXPORT` | pmkit reads raw-actuals and assigns lines to tasks; Excel sums the Costs sheet |
| `LINES_AFTER_REPORT_DATE` | Excel sums every Costs row; pmkit leaves out lines dated after the Report date |
| `BLANK_PCT_EXCLUDED` | a blank % Complete is not assessed in pmkit |
| `EXCEL_ZERO_DATE` | a deliverable with no date is read by the workbook's formulas as day 0, so Excel shows it OVERDUE |
| `CANCELLED_FLAG` | pmkit flags a cancelled deliverable CANCELLED; Excel shows OVERDUE |

Each unexplained difference adds a `CROSSCHECK_MISMATCH` warning to `validation`, with its
sheet, row and field. If a table's always-filled formula columns are blank on every row, the
workbook was saved without calculated values (for example by a script). That case adds one
`STALE_OR_MISSING_CACHE` warning for the sheet, and its cells count as `missing_cache`, not as
mismatches. Neither warning changes pmkit's own figures.

## Fields added for the design layer (0.13.0)

| Field | Meaning |
| --- | --- |
| `project.time_elapsed_pct` | share of the project's calendar days elapsed at as_of, both ends inclusive, 0..1; `time_elapsed_pct_periods` = periods_elapsed ÷ periods_total; null with `time_elapsed_reason` |
| `budget.planned_pct_of_total`, `planned_with_contingency_pct_of_total` | planned (with contingency) ÷ total budget; null with `planned_pct_reason: "NO_BUDGET"` |
| `actual_burn.series[]` | now spans every period from the project's first to its last, extended to any plan or actual outside them. `period` is the T number (0 or below before T1), `project_period` is 1 for the period holding the Start date (the count of `periods_elapsed`), plus `in_project` and `in_plan` |
| `actual_burn.series[].required`, `cum_required` | the required linear rate in every project period (0 outside), and its running sum, which reaches total_budget at the end |
| `actual_burn.series[].cum_required_to_go` | from the period at `periods_elapsed`: consumed to date + required to-go rate × project periods since; null before |
| `actual_burn.actual_before_start` | replaces `actual_before_t1`: actuals dated before the series' first period |
| `actual_burn.basis.state_tolerance` | `state` is `on` when \|actual ÷ required − 1\| ≤ this (default 0.10, `--burn-tolerance`, `burn_tolerance` in pmkit.toml) |
| `progress.<measure>_reason` | why a measure is null: `NO_BUDGET`, `NOT_ASSESSED`, `NO_PLANNED_COST`, `NO_PLANNED_HOURS`, `NO_TASK_DATES`, `NO_DURATION`, `NO_ACTUAL_COST` |
| `progress.budget_progress_actual`, `_committed`, `_committed_stale` | budget progress split into Actual and Committed (they sum to `budget_progress`), and the part on commitments flagged `COMMITMENT_STALE` |
| `progress.comparisons[]` | per pair (value−budget, value−effort, value−schedule): `gap_pct` = a − b, `status` (`on_track` up to 0.05, `attention` up to 0.15, `breach` above; symmetric; `--comparison-thresholds`, `comparison_on_track` / `comparison_breach` in pmkit.toml), `reason` when a side is null, `independent` (false for value−schedule), `meaning` |
| `progress.tasks[].budget_progress` | (task actual + committed) ÷ task planned cost; null with `budget_progress_reason: "NO_PLANNED_COST"` |
| `validation.findings[].affects` | the blocks or measures a finding bears on: for errors, every block it blocks; for warnings, a fixed table in `pmkit/model/affects.py`; `[]` when context only. Paths name a block or a field (`progress.cpi`, `progress.tasks[].cpi`) so a viewer can match on a prefix |

`forecast.methods[].refused_reason` gains `NO_EARNED_VALUE`: the CPI-based method is refused when cost has been spent and nothing earned (CPI 0).
