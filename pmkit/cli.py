"""Command line entry point. The CLI is the only interface (brief 3.2)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

from pmkit import SCHEMA_VERSION, __version__
import csv

from pmkit.io.loader import load_project
from pmkit.report.emit import header, validation_block
from pmkit.report.project import project_document


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pmkit", description="Read-only PM analytics.")
    parser.add_argument("--version", action="version",
                        version=f"pmkit {__version__} (schema {SCHEMA_VERSION})")
    sub = parser.add_subparsers(dest="command")

    v = sub.add_parser("validate", help="Validate workbooks and report findings")
    v.add_argument("workbooks", nargs="+", type=Path)
    v.add_argument("--as-of", type=date.fromisoformat,
                   help="Analysis date (default: each workbook's Report date)")
    v.add_argument("--out", type=Path, help="Write one JSON file per workbook into this folder")
    v.add_argument("--quiet", action="store_true", help="Only print the summary line per file")

    a = sub.add_parser("actuals", help="Show the merged actuals ledger with task assignment")
    a.add_argument("workbook", type=Path)
    a.add_argument("--as-of", type=date.fromisoformat)
    a.add_argument("--csv", type=Path, help="Write the ledger as CSV (one line per task share)")

    pr = sub.add_parser("project", help="Emit one JSON document per project")
    pr.add_argument("workbooks", nargs="+", type=Path)
    pr.add_argument("--as-of", type=date.fromisoformat,
                    help="Analysis date (default: each workbook's Report date)")
    pr.add_argument("--out", type=Path, required=True, help="Folder for <workbook>.json files")
    pr.add_argument("--currency", help="Currency code when Overview has no Currency label")
    pr.add_argument("--blank-pct", choices=("exclude", "zero"), default="exclude",
                    help="A blank %% Complete: exclude the task (default) or count it as 0%%")
    pr.add_argument("--due-soon-days", type=int, default=30,
                    help="Deliverables due within this many days are DUE SOON (default 30)")
    pr.add_argument("--overwrite", action="store_true",
                    help="Write <workbook>.json and replace it, instead of a new dated file per run")
    sub.add_parser("portfolio", help="Emit the portfolio document (not built yet)")
    return parser


def _cmd_validate(args) -> int:
    worst = 0
    for path in args.workbooks:
        project = load_project(path, as_of=args.as_of)
        as_of = args.as_of or project.validation.overview.get("report_date")
        doc = header(path, project.workbook.sha256, as_of, "cli" if args.as_of else "report_date")
        doc["validation"] = validation_block(project.findings)
        block = doc["validation"]
        c = block["counts"]
        print(f"{path.name}: {block['status']} "
              f"({c['error']} errors, {c['warning']} warnings, {c['info']} info)")
        if not args.quiet:
            for f in block["findings"]:
                where = f"{f['sheet'] or ''}" + (f"!{f['row']}" if f["row"] else "")
                print(f"  {f['severity']:<7} {f['code']:<30} {where:<18} {f['message']}")
        if args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            target = args.out / f"{path.stem}.validation.json"
            target.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
        worst = max(worst, 1 if block["status"] == "errors" else 0)
    return worst


LEDGER_COLUMNS = ["origin", "sheet", "row", "date", "period", "status", "source", "cost_class",
                  "resource",
                  "task_id", "route", "fraction", "hours", "amount", "reference", "note"]


def _cmd_actuals(args) -> int:
    project = load_project(args.workbook, as_of=args.as_of)
    a = project.actuals
    rows = [{
        "origin": x.line.origin, "sheet": x.line.sheet, "row": x.line.row,
        "date": x.line.date.isoformat() if x.line.date else "", "period": x.period,
        "status": x.line.status, "source": x.line.source, "cost_class": x.line.cost_class,
        "resource": x.line.resource or "",
        "task_id": x.task_id or "", "route": x.route, "fraction": round(x.fraction, 6),
        "hours": "" if x.hours is None else round(x.hours, 4), "amount": round(x.amount, 2),
        "reference": x.line.reference or "", "note": x.line.note or "",
    } for x in a.lines]
    summary = a.assignment_summary()
    total = sum(summary.values())
    print(f"{args.workbook.name}: {len(rows)} ledger lines; export present: {a.export_present}")
    for route, amount in summary.items():
        share = f"{amount / total:.1%}" if total else "-"
        print(f"  actuals assigned by {route:<12} {amount:>14,.2f}  {share}")
    for cost_class, amount in sorted(a.by_class().items()):
        print(f"  actuals of class {cost_class:<24} {amount:>14,.2f}")
    for f in a.findings:
        print(f"  {f.severity.value:<7} {f.code:<26} {f.message}")
    if args.csv:
        with args.csv.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=LEDGER_COLUMNS)
            w.writeheader()
            w.writerows(rows)
    return 0


def snapshot_path(folder: Path, stem: str, now: datetime | None = None) -> Path:
    """<stem>_<YYYY-MM-DD_HHMMSS>.json in local time; never an existing file.

    Each run is kept as a dated snapshot in the same folder, so plans can be compared over time.
    """
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    target = folder / f"{stem}_{stamp}.json"
    n = 2
    while target.exists():
        target = folder / f"{stem}_{stamp}-{n}.json"
        n += 1
    return target


def _cmd_project(args) -> int:
    args.out.mkdir(parents=True, exist_ok=True)
    worst = 0
    for path in args.workbooks:
        doc = project_document(load_project(path, as_of=args.as_of), args.as_of, args.currency,
                               args.blank_pct, args.due_soon_days)
        target = (args.out / f"{path.stem}.json") if args.overwrite else snapshot_path(args.out, path.stem)
        target.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
        v, b = doc["validation"], doc["budget"]
        state = "budget ok" if b["available"] else f"budget blocked ({len(b['blocking_findings'])} errors)"
        print(f"{path.name}: {v['status']}, {state} -> {target}")
        worst = max(worst, 1 if v["status"] == "errors" else 0)
    return worst


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "validate":
        return _cmd_validate(args)
    if args.command == "actuals":
        return _cmd_actuals(args)
    if args.command == "project":
        return _cmd_project(args)
    print(f"pmkit {args.command}: not implemented yet", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
