"""Workbook -> validated inputs + merged actuals. Read-only. No analytics."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pmkit.io.actuals import Actuals, collect_actuals
from pmkit.io.findings import Finding
from pmkit.io.validate import ValidationResult, validate
from pmkit.io.workbook import RawWorkbook, open_workbook


@dataclass
class LoadedProject:
    path: Path
    workbook: RawWorkbook
    validation: ValidationResult
    actuals: Actuals

    @property
    def findings(self) -> list[Finding]:
        merged = self.validation.findings + self.actuals.findings
        return sorted(merged, key=lambda f: (f.severity.rank, f.sheet or "", f.row or 0))


def load_project(path: Path, as_of: date | None = None) -> LoadedProject:
    wb = open_workbook(path)
    result = validate(wb, as_of=as_of)
    return LoadedProject(Path(path), wb, result, collect_actuals(result))
