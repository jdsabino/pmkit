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
