"""Every data file kept beside the modules reaches the frozen builds.

PyInstaller copies only the data it is told about, and three files say it.
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA_FILES = sorted(path.name for path in (ROOT / "opalabot").glob("*.json"))


@pytest.mark.parametrize("script", ["build_exe.sh", "build_exe.ps1", "OpalaBot.spec"])
def test_the_data_files_are_packaged(script):
    assert "local_models.json" in DATA_FILES
    text = (ROOT / script).read_text(encoding="utf-8")
    assert [name for name in DATA_FILES if f"opalabot/{name}" not in text] == []
