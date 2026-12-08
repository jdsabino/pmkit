"""Enumerations from the Aux sheet: header in row 1, values below until blank."""

from __future__ import annotations

from pmkit.io.workbook import RawWorkbook
from pmkit.model.schema import AUX_SHEET, DEFAULT_AUX_LISTS


def read_aux(wb: RawWorkbook) -> dict[str, tuple[str, ...]]:
    ws = wb.sheet(AUX_SHEET)
    lists: dict[str, tuple[str, ...]] = dict(DEFAULT_AUX_LISTS)
    if ws is None:
        return lists
    for col in range(1, ws.max_column + 1):
        header = ws.cell(1, col).value
        if not isinstance(header, str) or not header.strip():
            continue
        values = []
        row = 2
        while True:
            v = ws.cell(row, col).value
            if v is None or (isinstance(v, str) and not v.strip()):
                break
            values.append(str(v).strip())
            row += 1
        lists[header.strip()] = tuple(values)
    return lists
