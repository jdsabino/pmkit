"""Find the project workbooks under a portfolio root (decision 4.5).

One folder per project directly under the root. In each folder, the one workbook at the
folder's top level that contains tblWBS is the project; subfolders (auxiliary files) are never
searched, and folders whose name starts with '_' or '.' are skipped (an output
folder can live there). When a folder holds several such workbooks, the one named
pc-<folder name>.xlsx is the project (case, spaces, '-' and '_' ignored). A folder that holds
earlier portfolio runs is skipped too. Project identity comes from the Overview SAP code, not the folder name.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from pmkit.io.findings import Finding, Severity

EXCEL_SUFFIXES = (".xlsx", ".xlsm")
SHEET = "(portfolio)"


@dataclass
class Discovery:
    workbooks: list[Path] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)


def has_wbs_table(path: Path) -> bool:
    """Cheap check without parsing the workbook: is there a table part named tblWBS?"""
    try:
        with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as z:
            for name in z.namelist():
                if name.startswith("xl/tables/") and name.endswith(".xml"):
                    head = z.read(name)[:600]
                    if b'name="tblWBS"' in head or b'displayName="tblWBS"' in head:
                        return True
    except (zipfile.BadZipFile, OSError):
        return False
    return False


def _candidates(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir()
                  if p.is_file() and p.suffix.lower() in EXCEL_SUFFIXES
                  and not p.name.startswith("~$"))          # Excel lock files


def _norm(name: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", name.lower())


def named_workbook(folder: Path, found: list[Path]) -> Path | None:
    """The workbook called pc-<folder name>, the naming convention for project workbooks."""
    want = _norm(f"pc-{folder.name}")
    named = [p for p in found if _norm(p.stem) == want]
    return named[0] if len(named) == 1 else None


def holds_runs(folder: Path) -> bool:
    """A pmkit output folder: dated run subfolders with portfolio.json in them."""
    return any((d / "portfolio.json").is_file() for d in folder.iterdir() if d.is_dir())


def discover(root: Path, exclude: Path | None = None) -> Discovery:
    out = Discovery()
    if not root.is_dir():
        out.findings.append(Finding(Severity.ERROR, "ROOT_NOT_FOUND", SHEET, None, None,
                                    str(root), f"{root} is not a folder."))
        return out
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and p.name[:1] not in "._"
                         and (exclude is None or p.resolve() != exclude)):
        found = [p for p in _candidates(folder) if has_wbs_table(p)]
        if not found and holds_runs(folder):
            continue
        if len(found) > 1 and (named := named_workbook(folder, found)):
            others = ", ".join(p.name for p in found if p != named)
            out.findings.append(Finding(Severity.INFO, "PROJECT_WORKBOOK_BY_NAME", SHEET, None,
                                        None, folder.name,
                                        f"{folder.name}/ holds {len(found)} project workbooks; "
                                        f"{named.name} is used and {others} ignored."))
            out.workbooks.append(named)
        elif not found:
            out.findings.append(Finding(Severity.INFO, "NO_PROJECT_WORKBOOK", SHEET, None, None,
                                        folder.name,
                                        f"No workbook with tblWBS at the top of {folder.name}/."))
        elif len(found) > 1:
            out.findings.append(Finding(
                Severity.ERROR, "AMBIGUOUS_PROJECT_WORKBOOK", SHEET, None, None, folder.name,
                f"{folder.name}/ holds {len(found)} project workbooks "
                f"({', '.join(p.name for p in found)}); keep one, or move the others into a "
                f"subfolder, or name the one to use pc-{folder.name}.xlsx. The folder is skipped."))
        else:
            out.workbooks.append(found[0])
    return out
