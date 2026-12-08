"""What the workbook looks like: tables, input columns, Overview fields.

Only columns a human types are listed as inputs. Columns Excel derives
(rollups, lookups, flags) are read only for cross-checks and are recomputed
by pmkit. Header text is the contract (README golden rule 3); column order
is not.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class Kind(str, Enum):
    TEXT = "text"
    DATE = "date"
    NUMBER = "number"
    PCT = "pct"          # fraction 0..1
    ENUM = "enum"        # validated against an Aux list (or fixed values)
    YESNO = "yesno"


@dataclass(frozen=True)
class Col:
    name: str
    kind: Kind = Kind.TEXT
    aux_list: str | None = None     # header of the Aux column holding allowed values
    required: bool = False          # must be non-blank when the row has an ID
    optional_column: bool = False   # the column itself may be absent (added after template v3)


@dataclass(frozen=True)
class TableSpec:
    table: str
    sheet: str
    id_col: str
    inputs: tuple[Col, ...]
    derived: tuple[str, ...] = ()
    optional: bool = False          # table may be absent without an error
    t_columns: bool = False         # carries T1..Tn phasing columns

    def col(self, name: str) -> Col:
        for c in self.inputs:
            if c.name == name:
                return c
        raise KeyError(name)


T_COL = re.compile(r"^T(\d+)$")

RESOURCES = TableSpec("tblResources", "Resources", "Resource ID", (
    Col("Resource ID", required=True),
    Col("Resource Name", required=True),
    Col("Type", Kind.ENUM, "Resource Type", required=True),
    Col("Cost Mode", Kind.ENUM, "Cost Mode", required=True),
    Col("Rate", Kind.NUMBER),
    Col("Max FTE", Kind.NUMBER),
    Col("Active", Kind.YESNO),
    Col("Notes"),
))

WBS = TableSpec("tblWBS", "WBS", "Task ID", (
    Col("Task ID", required=True),
    Col("WBS Code"),
    Col("Task"),
    Col("Start Date", Kind.DATE),
    Col("End Date", Kind.DATE),
    Col("% Complete", Kind.PCT),
    Col("Predecessor"),
    Col("Instrument"),
    Col("Observations"),
), derived=("Duration", "Planned Hours", "Planned Cost", "Actual Hours", "Actual Cost",
            "Earned Value", "Committed"))

RESOURCE_MAP = TableSpec("tblResourceMap", "Resource map", "Alloc ID", (
    Col("Alloc ID", required=True),
    Col("Resource Name", required=True),
    Col("Task ID", required=True),
), derived=("Cost Mode", "Rate", "T Unit", "Planned Hours", "Planned Cost", "Capacity FTE",
            "Periods Used"), t_columns=True)

COSTS = TableSpec("tblCosts", "Costs", "Cost ID", (
    Col("Cost ID", required=True),
    Col("Date", Kind.DATE, required=True),
    Col("Cost Class", Kind.ENUM, "Cost Class", optional_column=True),
    Col("Task ID"),
    Col("Resource Name"),           # required for Hours lines only (checked in validate)
    Col("Hours", Kind.NUMBER),
    Col("Amount", Kind.NUMBER, required=True),
    Col("Status", Kind.ENUM, "Cost Status", required=True),
    Col("Source", Kind.ENUM, "Source"),
    Col("Reference"),
    Col("Notes"),
), derived=("Period", "Type", "Cost Mode", "Rate", "Check"))

BUDGET_LOG = TableSpec("tblBudgetLog", "Budget Log", "Entry ID", (
    Col("Entry ID", required=True),
    Col("Date", Kind.DATE, required=True),
    Col("Entry Type", Kind.ENUM, "Budget Entry Type", required=True),
    Col("Amount", Kind.NUMBER, required=True),
    Col("Reference"),
    Col("Notes"),
))

DELIVERABLES = TableSpec("tblDeliverables", "Deliverables", "Deliverable ID", (
    Col("Deliverable ID", required=True),
    Col("Code"),
    Col("Name"),
    Col("Kind", Kind.ENUM, "Deliverable Kind"),
    Col("Nature", Kind.ENUM, "Nature"),
    Col("Task ID"),
    Col("Baseline Date", Kind.DATE),
    Col("Forecast Date", Kind.DATE),
    Col("Actual Date", Kind.DATE),
    Col("Status", Kind.ENUM, "Deliverable Status"),
    Col("% Complete", Kind.PCT),
    Col("Responsible"),
    Col("Dissemination", Kind.ENUM, "Dissemination"),
    Col("Notes"),
), derived=("Due Date", "Variance (d)", "Days to Due", "Flag"))

EVENTS = TableSpec("tblEvents", "Events", "Event ID", (
    Col("Event ID", required=True),
    Col("Start Date", Kind.DATE, required=True),
    Col("End Date", Kind.DATE),
    Col("Event Type", Kind.ENUM, "Event Type"),
    Col("Title"),
    Col("Location"),
    Col("Mode", Kind.ENUM, "Event Mode"),
    Col("Owner"),
    Col("Participants"),
    Col("Linked Deliverable"),
    Col("Status", Kind.ENUM, "Event Status"),
    Col("Notes"),
), derived=("Project", "Days to Event"))

RISK = TableSpec("tblRisk", "Risk", "Risk ID", (
    Col("Risk ID", required=True),
    Col("Description"),
    Col("Probability", Kind.ENUM, "Rating"),
    Col("Impact", Kind.ENUM, "Rating"),
    Col("Mitigation strategy"),
    Col("Risk owner"),
    Col("Status"),
), derived=("Score",))

STAKEHOLDERS = TableSpec("tblStakeholders", "Stakeholders", "Stakeholder ID", (
    Col("Stakeholder ID", required=True),
    Col("Name"),
    Col("Organisation"),
    Col("Role"),
    Col("Influence", Kind.ENUM, "Rating"),
    Col("Interest", Kind.ENUM, "Rating"),
    Col("Engagement strategy"),
    Col("Contact"),
))

LOG = TableSpec("tblLog", "Log", "Log ID", (
    Col("Log ID", required=True),
    Col("Date", Kind.DATE),
    Col("Category"),
    Col("Entry"),
    Col("Author"),
))

# The company-system export pasted into the workbook (brief 4.1). Optional.
EXPORT = TableSpec("Export", "raw-actuals", "Document Date", (
    Col("Project Code"),
    Col("Project Title"),
    Col("Document Date"),
    Col("Cost Type"),
    Col("Employee Name"),
    Col("Supplier"),
    Col("Actual Quantity", Kind.NUMBER),
    Col("Actual Costs", Kind.NUMBER),
), optional=True)

TABLES: tuple[TableSpec, ...] = (RESOURCES, WBS, RESOURCE_MAP, COSTS, BUDGET_LOG, DELIVERABLES,
                                 EVENTS, RISK, STAKEHOLDERS, LOG, EXPORT)


@dataclass(frozen=True)
class OverviewField:
    key: str
    label: str
    address: str
    kind: Kind
    required: bool = True


OVERVIEW_SHEET = "Overview"
OVERVIEW_FIELDS: tuple[OverviewField, ...] = (
    OverviewField("sap_code", "SAP code", "C5", Kind.TEXT),
    OverviewField("name", "Project name", "C6", Kind.TEXT),
    OverviewField("description", "Description", "C7", Kind.TEXT, required=False),
    OverviewField("start_date", "Start date", "C10", Kind.DATE),
    OverviewField("end_date", "End date", "C11", Kind.DATE),
    OverviewField("report_date", "Report date", "C12", Kind.DATE),
    OverviewField("period_type", "Period type", "C15", Kind.TEXT),
    OverviewField("t1_start", "T1 start date", "C16", Kind.DATE),
    OverviewField("hours_per_week", "Hours per week", "C17", Kind.NUMBER),
    OverviewField("weeks_per_period", "Weeks per period", "C18", Kind.NUMBER),
    OverviewField("total_budget", "Total budget", "C21", Kind.NUMBER),
    OverviewField("contingency_pct", "Contingency %", "C22", Kind.PCT),
    # Not in template v3; read when the label is added (plan finding 7).
    OverviewField("currency", "Currency", "", Kind.TEXT, required=False),
)

AUX_SHEET = "Aux"

# Used when the Aux sheet has no "Cost Class" list yet.
DEFAULT_AUX_LISTS: dict[str, tuple[str, ...]] = {
    "Cost Class": ("Hours", "Materials", "Trips and Accommodation", "Adjustments", "Other"),
}
YES_NO = ("Yes", "No")
