"""Command line entry point. The CLI is the only interface (brief 3.2)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

from pmkit import SCHEMA_VERSION, __version__
import csv

from pmkit.config import DEFAULT_CONFIG_NAME, load_config
from pmkit.io.discover import discover
from pmkit.io.global_resources import DEFAULT_NAME as GLOBAL_DEFAULT, read_global_resources
from pmkit.io.loader import load_project
from pmkit.report.portfolio import assign_keys, portfolio_document, safe_name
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
    pr.add_argument("--trailing-periods", type=int, default=3,
                    help="Periods in the trailing burn rate (default 3)")
    pr.add_argument("--burn-tolerance", type=float, default=0.10,
                    help="Burn rate counts as on track within this fraction of required "
                         "(default 0.10)")
    pr.add_argument("--comparison-thresholds", type=float, nargs=2, default=(0.05, 0.15),
                    metavar=("ON_TRACK", "BREACH"),
                    help="Progress comparison gaps: on_track up to the first, breach above "
                         "the second (default 0.05 0.15)")
    pr.add_argument("--overwrite", action="store_true",
                    help="Write <workbook>.json and replace it, instead of a new dated file per run")
    po = sub.add_parser("portfolio", help="Emit the portfolio document for a projects folder")
    po.add_argument("root", type=Path, nargs="?",
                    help="Projects folder: one subfolder per project (default: root in pmkit.toml)")
    po.add_argument("--config", type=Path,
                    help="pmkit.toml (default: <root>/pmkit.toml when it exists)")
    po.add_argument("--out", type=Path,
                    help="Each run writes a new dated folder in here (default: output_dir in "
                         "pmkit.toml)")
    po.add_argument("--as-of", type=date.fromisoformat,
                    help="Analysis date for every project (default: today)")
    po.add_argument("--resources", type=Path,
                    help="Shared resources file (default: <root>/resources.xlsx)")
    po.add_argument("--currency", help="Currency code for projects whose Overview has none")
    po.add_argument("--blank-pct", choices=("exclude", "zero"))
    po.add_argument("--due-soon-days", type=int)
    po.add_argument("--trailing-periods", type=int)
    po.add_argument("--burn-tolerance", type=float)
    po.add_argument("--comparison-thresholds", type=float, nargs=2, metavar=("ON_TRACK", "BREACH"))
    po.add_argument("--month-hours", type=float,
                    help="Hours in a full-time month for cross-project FTE (default: from the "
                         "projects, else 160)")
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
                               args.blank_pct, args.due_soon_days,
                               args.trailing_periods, burn_tolerance=args.burn_tolerance,
                               comparison_on_track=args.comparison_thresholds[0],
                               comparison_breach=args.comparison_thresholds[1])
        target = (args.out / f"{path.stem}.json") if args.overwrite else snapshot_path(args.out, path.stem)
        target.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
        v, b = doc["validation"], doc["budget"]
        state = "budget ok" if b["available"] else f"budget blocked ({len(b['blocking_findings'])} errors)"
        print(f"{path.name}: {v['status']}, {state} -> {target}")
        worst = max(worst, 1 if v["status"] == "errors" else 0)
    return worst


def run_folder(out: Path, now: datetime | None = None) -> Path:
    """A new dated folder for one portfolio run; never an existing one."""
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    target, n = out / stamp, 2
    while target.exists():
        target, n = out / f"{stamp}-{n}", n + 1
    target.mkdir(parents=True)
    return target


def escaped_spaces(args) -> str | None:
    """A path typed with backslash-escaped spaces, as a Unix shell wants ("OneDrive\\ -\\ TNO").

    Windows keeps the backslashes, so the path silently points somewhere else (here the run
    would be written into a new 'OneDrive' folder). Quote such paths instead.
    """
    values = [("the projects folder", getattr(args, "root", None))]
    values += [(f"--{o}", getattr(args, o, None)) for o in ("out", "resources", "config", "csv")]
    values += [("the workbook", w) for w in getattr(args, "workbooks", None) or
               [getattr(args, "workbook", None)]]
    for label, value in values:
        if value is not None and "\\ " in str(value):
            return f"{label} {value}"
    return None


def _cmd_portfolio(args) -> int:
    cfg_path = args.config or (args.root / DEFAULT_CONFIG_NAME if args.root else None)
    try:
        cfg = load_config(cfg_path)
    except ValueError as e:
        print(f"pmkit portfolio: {e}", file=sys.stderr)
        return 2
    root = args.root or cfg.root
    out = args.out or cfg.output_dir
    if root is None or out is None:
        print("pmkit portfolio: give the projects folder and --out (or root and output_dir in "
              "pmkit.toml)", file=sys.stderr)
        return 2
    root, out = root.resolve(), out.resolve()
    if out == root or root in out.parents and out.parent != root:
        print("pmkit portfolio: --out must not be inside a project folder", file=sys.stderr)
        return 2
    as_of, as_of_source = (args.as_of, "cli") if args.as_of else (date.today(), "today")
    blank_pct = args.blank_pct or cfg.blank_pct
    due_soon = args.due_soon_days if args.due_soon_days is not None else cfg.due_soon_days
    currency = args.currency or cfg.currency

    if cfg.workbooks:
        found, disc_findings = list(cfg.workbooks), []
    else:
        d = discover(root, exclude=out)
        found, disc_findings = d.workbooks, d.findings
    gr = read_global_resources(args.resources or cfg.resources_file or root / GLOBAL_DEFAULT)

    items = []
    for path in found:
        lp = load_project(path, as_of=as_of)
        items.append((path.parent.name, lp, project_document(
            lp, as_of, currency, blank_pct, due_soon,
            args.trailing_periods or cfg.trailing_periods,
            burn_tolerance=args.burn_tolerance if args.burn_tolerance is not None
            else cfg.burn_tolerance,
            comparison_on_track=(args.comparison_thresholds or
                                 (cfg.comparison_on_track, cfg.comparison_breach))[0],
            comparison_breach=(args.comparison_thresholds or
                               (cfg.comparison_on_track, cfg.comparison_breach))[1])))
    projects, key_findings = assign_keys(items)
    target = run_folder(out)
    (target / "projects").mkdir()
    for p in projects:
        name = f"projects/{safe_name(p.key)}.json"
        p.output_file = name
        (target / name).write_text(json.dumps(p.doc, indent=2, ensure_ascii=False),
                                   encoding="utf-8")
    doc = portfolio_document(root, projects, gr, disc_findings + key_findings, as_of,
                             as_of_source, args.month_hours)
    workbook_keys = {(p.key, f["code"], f["sheet"], f["row"], f["field"])
                     for p in projects for f in p.doc["validation"]["findings"]}
    extra = [f for f in doc["validation"]["findings"]
             if (f["project"], f["code"], f["sheet"], f["row"], f["field"]) not in workbook_keys]
    (target / "portfolio.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False),
                                           encoding="utf-8")
    for p in projects:
        n = sum(1 for f in extra if f["project"] == p.key and f["severity"] == "error")
        more = f"  (+{n} portfolio error{'s' if n > 1 else ''}, below)" if n else ""
        print(f"{p.key:<20} {p.doc['validation']['status']:<9} {p.loaded.path.name}{more}")
    shown = [f for f in extra if f["severity"] != "info" or f["code"] == "NO_PROJECT_WORKBOOK"]
    if shown:
        print("Portfolio checks (these come from comparing projects or from the shared "
              "resources file, so pmkit validate does not report them):")
        for f in sorted(shown, key=lambda f: ("error", "warning", "info").index(f["severity"])):
            who = f"[{f['project']}] " if f["project"] else ""
            print(f"  {f['severity']:<7} {f['code']:<28} {who}{f['message']}")
    over = doc["capacity"]["overallocated_resources"]
    print(f"{len(projects)} projects; over-allocated across projects: "
          f"{', '.join(over) if over else 'none'}")
    print(f"portfolio: {doc['validation']['status']} -> {target}")
    return 1 if doc["validation"]["status"] == "errors" else 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    bad = escaped_spaces(args)
    if bad:
        print(f"pmkit {args.command}: {bad} has a backslash before a space. Put the whole path "
              f"in quotes instead (\"C:\\My Folder\\runs\"); with the backslashes it points "
              f"to a different folder.", file=sys.stderr)
        return 2
    if args.command == "validate":
        return _cmd_validate(args)
    if args.command == "actuals":
        return _cmd_actuals(args)
    if args.command == "project":
        return _cmd_project(args)
    if args.command == "portfolio":
        return _cmd_portfolio(args)
    print(f"pmkit {args.command}: not implemented yet", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
