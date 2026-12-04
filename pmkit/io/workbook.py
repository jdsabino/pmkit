"""Open a workbook read-only and expose its tables and Overview cells.

The file is read into memory as bytes and parsed from there, so no handle on
the source file is ever open for writing (brief 3.1). openpyxl's read_only
mode cannot see Excel Tables, so normal mode with data_only=True is used.
"""

from __future__ import annotations

import hashlib
import io
import warnings
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils import range_boundaries

EXCEL_ERRORS = frozenset({"#VALUE!", "#DIV/0!", "#REF!", "#N/A", "#NAME?", "#NUM!", "#NULL!",
                          "#SPILL!", "#CALC!", "#GETTING_DATA"})


@dataclass
class RawTable:
    name: str
    sheet: str
    headers: list[str]
    rows: list[tuple[int, dict[str, Any]]]   # (excel row number, header -> value)


@dataclass
class RawWorkbook:
    path: Path
    sha256: str
    book: Any
    load_warnings: list[str] = field(default_factory=list)

    def find_table(self, name: str) -> RawTable | None:
        for ws in self.book.worksheets:
            if name in ws.tables:
                c1, r1, c2, r2 = range_boundaries(ws.tables[name].ref)
                headers = [_clean_header(ws.cell(r1, c).value) for c in range(c1, c2 + 1)]
                rows = []
                for r in range(r1 + 1, r2 + 1):
                    values = {h: _clean_value(ws.cell(r, c1 + i).value)
                              for i, h in enumerate(headers)}
                    rows.append((r, values))
                return RawTable(name, ws.title, headers, rows)
        return None

    def sheet(self, title: str):
        return self.book[title] if title in self.book.sheetnames else None


def open_workbook(path: Path) -> RawWorkbook:
    data = Path(path).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        book = openpyxl.load_workbook(io.BytesIO(data), data_only=True, keep_links=False)
    notes = sorted({str(w.message) for w in caught})
    return RawWorkbook(Path(path), digest, book, notes)


def _clean_header(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _clean_value(value: Any) -> Any:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def as_date(value: Any) -> date | None:
    """Excel dates arrive as datetime. Anything else is not a date here."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return None


def as_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def is_excel_error(value: Any) -> bool:
    return isinstance(value, str) and value in EXCEL_ERRORS
