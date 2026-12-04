"""Command line entry point. The CLI is the only interface (brief 3.2)."""

from __future__ import annotations

import argparse
import sys

from pmkit import SCHEMA_VERSION, __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pmkit", description=__doc__)
    parser.add_argument("--version", action="version",
                        version=f"pmkit {__version__} (schema {SCHEMA_VERSION})")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("validate", help="Validate workbooks and report findings (Phase 1)")
    sub.add_parser("project", help="Emit one JSON document per project (Phase 3+)")
    sub.add_parser("portfolio", help="Emit the portfolio document (Phase 9)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    print(f"pmkit {args.command}: not implemented yet", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
