"""Results -> JSON-ready dicts. Rounding happens here and nowhere else."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from pmkit import SCHEMA_VERSION, __version__
from pmkit.io.findings import Finding, status_of
from pmkit.model.affects import affects_for


def header(source: Path, sha256: str, as_of: date | None, as_of_source: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat()
                        .replace("+00:00", "Z"),
        "as_of": as_of.isoformat() if as_of else None,
        "as_of_source": as_of_source,
        "source_file": source.name,
        "source_sha256": sha256,
        "pmkit_version": __version__,
    }


def validation_block(findings: list[Finding]) -> dict[str, Any]:
    counts = Counter(f.severity.value for f in findings)
    return {
        "status": status_of(findings),
        "counts": {k: counts.get(k, 0) for k in ("error", "warning", "info")},
        "findings": [{**f.to_json(), "affects": affects_for(f.code)} for f in findings],
    }
