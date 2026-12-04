"""pmkit.toml loading (stdlib tomllib). Config is read here and nowhere else;
calc functions receive plain values, never the config object."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG_NAME = "pmkit.toml"


@dataclass(frozen=True)
class Config:
    root: Path | None = None                  # projects directory (brief 4.5)
    output_dir: Path | None = None            # dated run folders go here (brief 4.7)
    resources_file: Path | None = None        # shared global availability file (brief 4.3)
    currency: str | None = None               # fallback when Overview has no Currency label
    blank_pct: str = "exclude"                # "exclude" | "zero" (brief 6f)
    trailing_periods: int = 3                 # trailing-N burn rate (exercise 5)
    due_soon_days: int = 30                   # matches the template's Flag formula
    commitment_stale_days: int = 90
    workbooks: tuple[Path, ...] = field(default_factory=tuple)  # explicit list overrides discovery


def load_config(path: Path | None) -> Config:
    if path is None or not path.exists():
        return Config()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    base = path.parent

    def _p(key: str) -> Path | None:
        value = data.get(key)
        return (base / value).resolve() if value else None

    blank_pct = data.get("blank_pct", "exclude")
    if blank_pct not in ("exclude", "zero"):
        raise ValueError(f"blank_pct must be 'exclude' or 'zero', got {blank_pct!r}")
    return Config(
        root=_p("root"),
        output_dir=_p("output_dir"),
        resources_file=_p("resources_file"),
        currency=data.get("currency"),
        blank_pct=blank_pct,
        trailing_periods=int(data.get("trailing_periods", 3)),
        due_soon_days=int(data.get("due_soon_days", 30)),
        commitment_stale_days=int(data.get("commitment_stale_days", 90)),
        workbooks=tuple((base / w).resolve() for w in data.get("workbooks", [])),
    )
