"""Validation findings: one shape for every data-quality problem."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any


class Severity(str, Enum):
    ERROR = "error"      # blocks every computed block that depends on the input
    WARNING = "warning"  # computed anyway, but the number deserves a second look
    INFO = "info"        # context; never affects computation

    @property
    def rank(self) -> int:
        return {"error": 0, "warning": 1, "info": 2}[self.value]


@dataclass(frozen=True)
class Finding:
    severity: Severity
    code: str
    sheet: str | None
    row: int | None          # Excel row number as the human sees it
    field: str | None
    value: Any
    message: str

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["severity"] = self.severity.value
        d["value"] = _jsonable(self.value)
        return d


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def status_of(findings: list[Finding]) -> str:
    if any(f.severity is Severity.ERROR for f in findings):
        return "errors"
    if any(f.severity is Severity.WARNING for f in findings):
        return "warnings"
    return "ok"
