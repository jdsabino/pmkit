from pathlib import Path

import pytest

from pmkit.config import Config, load_config


def test_missing_file_gives_defaults(tmp_path):
    assert load_config(tmp_path / "nope.toml") == Config()


def test_paths_resolve_relative_to_config(tmp_path):
    cfg_file = tmp_path / "pmkit.toml"
    cfg_file.write_text('root = "projects"\ncurrency = "EUR"\nblank_pct = "zero"\n')
    cfg = load_config(cfg_file)
    assert cfg.root == (tmp_path / "projects").resolve()
    assert cfg.currency == "EUR"
    assert cfg.blank_pct == "zero"


def test_bad_blank_rule_rejected(tmp_path):
    cfg_file = tmp_path / "pmkit.toml"
    cfg_file.write_text('blank_pct = "maybe"\n')
    with pytest.raises(ValueError):
        load_config(cfg_file)
