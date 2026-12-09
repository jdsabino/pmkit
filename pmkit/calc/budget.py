"""Exercise 1 and the budget block: envelope, plan, consumption, distribution,
reconciliation against the company system's reported balance.

Pure: plain values in, plain values out. Money statuses (brief 6.2):
actual = Actual only; committed = Committed only; consumed = actual + committed;
Forecast rows are reported on their own and never summed into either.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from pmkit.calc.plan import Allocation

STATUSES = ("Actual", "Committed", "Forecast")


@dataclass(frozen=True)
class Resource:
    name: str
    type: str | None
    cost_mode: str | None


@dataclass(frozen=True)
class MoneyLine:
    """One ledger line (or task share of one) as the budget needs it."""
    date: date | None
    status: str
    amount: float
    resource: str | None
    cost_class: str
    hours: float | None = None


@dataclass(frozen=True)
class BudgetEntry:
    date: date | None
    entry_type: str      # Baseline | Revision | Reported Balance
    amount: float


@dataclass
class Totals:
    actual: float = 0.0
    committed: float = 0.0
    forecast: float = 0.0
    actual_hours: float = 0.0

    def add(self, line: MoneyLine) -> None:
        if line.status == "Actual":
            self.actual += line.amount
            self.actual_hours += line.hours or 0.0
        elif line.status == "Committed":
            self.committed += line.amount
        elif line.status == "Forecast":
            self.forecast += line.amount


@dataclass
class DistributionRow:
    key: str | None              # resource type, or resource name
    type: str | None
    cost_mode: str | None
    planned: float = 0.0
    planned_hours: float = 0.0
    planned_pct: float | None = None
    actual: float = 0.0
    committed: float = 0.0
    actual_hours: float = 0.0


@dataclass
class Reconciliation:
    entry_date: date
    reported_balance: float
    ledger_balance_net_of_commitments: float
    ledger_balance_actuals_only: float

    @property
    def drift_net_of_commitments(self) -> float:
        return self.reported_balance - self.ledger_balance_net_of_commitments

    @property
    def drift_actuals_only(self) -> float:
        return self.reported_balance - self.ledger_balance_actuals_only


@dataclass
class Budget:
    total_budget: float
    contingency_pct: float
    planned: float
    planned_hours: float
    actual: float
    committed: float
    forecast: float
    lines_after_as_of: int
    by_type: list[DistributionRow] = field(default_factory=list)
    by_resource: list[DistributionRow] = field(default_factory=list)
    actual_by_class: dict[str, float] = field(default_factory=dict)
    budget_log_envelope: float | None = None
    reconciliation: Reconciliation | None = None

    @property
    def contingency(self) -> float:
        return self.planned * self.contingency_pct

    @property
    def planned_with_contingency(self) -> float:
        return self.planned + self.contingency

    @property
    def headroom(self) -> float:
        return self.total_budget - self.planned_with_contingency

    @property
    def consumed(self) -> float:
        return self.actual + self.committed

    @property
    def remaining(self) -> float:
        return self.total_budget - self.consumed


def _in_window(line: MoneyLine, as_of: date | None) -> bool:
    return as_of is None or line.date is None or line.date <= as_of


def compute_budget(total_budget: float, contingency_pct: float | None,
                   allocations: list[Allocation], resources: dict[str, Resource],
                   lines: list[MoneyLine], entries: list[BudgetEntry],
                   as_of: date | None) -> Budget:
    used = [l for l in lines if _in_window(l, as_of)]
    totals = Totals()
    for l in used:
        totals.add(l)

    # Distribution (exercise 1): plan from the T cells, actuals from the ledger.
    by_res: dict[str | None, DistributionRow] = {}
    for a in allocations:
        r = resources.get(a.resource)
        row = by_res.setdefault(a.resource, DistributionRow(
            a.resource, r.type if r else None, r.cost_mode if r else None))
        row.planned += a.planned_cost
        row.planned_hours += a.planned_hours
    for l in used:
        r = resources.get(l.resource or "")
        key = l.resource if r else None      # unknown or absent resource -> one "no resource" row
        row = by_res.setdefault(key, DistributionRow(
            key, r.type if r else None, r.cost_mode if r else None))
        t = Totals()
        t.add(l)
        row.actual += t.actual
        row.committed += t.committed
        row.actual_hours += t.actual_hours

    planned_total = sum(a.planned_cost for a in allocations)
    by_type: dict[str | None, DistributionRow] = {}
    for row in by_res.values():
        trow = by_type.setdefault(row.type, DistributionRow(row.type, row.type, None))
        for attr in ("planned", "planned_hours", "actual", "committed", "actual_hours"):
            setattr(trow, attr, getattr(trow, attr) + getattr(row, attr))
        # cost mode on a type row only when every resource of that type shares it
        modes = {r.cost_mode for r in by_res.values() if r.type == row.type}
        trow.cost_mode = modes.pop() if len(modes) == 1 else None
    for row in list(by_res.values()) + list(by_type.values()):
        row.planned_pct = row.planned / planned_total if planned_total else None

    actual_by_class: dict[str, float] = {}
    for l in used:
        if l.status == "Actual":
            actual_by_class[l.cost_class] = actual_by_class.get(l.cost_class, 0.0) + l.amount

    envelope_entries = [e for e in entries if e.entry_type in ("Baseline", "Revision")
                        and (as_of is None or e.date is None or e.date <= as_of)]
    envelope = sum(e.amount for e in envelope_entries) if envelope_entries else None

    budget = Budget(
        total_budget=total_budget,
        contingency_pct=contingency_pct or 0.0,
        planned=planned_total,
        planned_hours=sum(a.planned_hours for a in allocations),
        actual=totals.actual,
        committed=totals.committed,
        forecast=totals.forecast,
        lines_after_as_of=len(lines) - len(used),
        by_type=sorted(by_type.values(), key=lambda r: (r.key is None, -r.planned, r.key or "")),
        by_resource=sorted(by_res.values(), key=lambda r: (r.key is None, -r.planned, r.key or "")),
        actual_by_class=dict(sorted(actual_by_class.items())),
        budget_log_envelope=envelope,
        reconciliation=reconcile(total_budget, lines, entries, as_of),
    )
    return budget


def reconcile(total_budget: float, lines: list[MoneyLine], entries: list[BudgetEntry],
              as_of: date | None) -> Reconciliation | None:
    """Latest Reported Balance on or before as_of against the ledger at that date.

    Two ledger bases, because the company system may or may not subtract commitments.
    """
    reported = [e for e in entries if e.entry_type == "Reported Balance" and e.date
                and (as_of is None or e.date <= as_of)]
    if not reported:
        return None
    entry = max(reported, key=lambda e: e.date)
    upto = [l for l in lines if l.date is None or l.date <= entry.date]
    t = Totals()
    for l in upto:
        t.add(l)
    return Reconciliation(entry.date, entry.amount,
                          total_budget - t.actual - t.committed, total_budget - t.actual)
