import shutil
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def template_copy(tmp_path) -> Path:
    """A private copy, so a buggy test can never touch the committed fixture."""
    dst = tmp_path / "template-v3.xlsx"
    shutil.copy2(FIXTURES / "template-v3.xlsx", dst)
    return dst


@pytest.fixture
def anonymous_copy(tmp_path) -> Path:
    dst = tmp_path / "pc-anonymous.xlsx"
    shutil.copy2(FIXTURES / "pc-anonymous.xlsx", dst)
    return dst
