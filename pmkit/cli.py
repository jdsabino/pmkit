"""Command line entry point. The CLI is the only interface (brief 3.2)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from pmkit import SCHEMA_VERSION, __version__
from pmkit.io.validate import validate
from pmkit.io.workbook import open_workbook
from pmkit.report.emit import header, validation_block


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

    sub.add_parser("project", help="Emit one JSON document per project (not built yet)")
    sub.add_parser("portfolio", help="Emit the portfolio document (not built yet)")
    return parser


def _cmd_validate(args) -> int:
    worst = 0
    for path in args.workbooks:
        wb = open_workbook(path)
        result = validate(wb, as_of=args.as_of)
        as_of = args.as_of or result.overview.get("report_date")
        doc = header(path, wb.sha256, as_of, "cli" if args.as_of else "report_date")
        doc["validation"] = validation_block(result)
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


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "validate":
        return _cmd_validate(args)
    print(f"pmkit {args.command}: not implemented yet", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
