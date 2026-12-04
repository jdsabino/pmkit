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
