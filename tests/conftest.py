import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lngglobe import config  # noqa: E402


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Point raw/processed/snapshot/manual at a temp dir holding a copy of the real snapshot."""
    for name in ("RAW", "PROCESSED", "SNAPSHOT", "MANUAL", "SITE_DATA"):
        d = tmp_path / name.lower()
        d.mkdir()
        monkeypatch.setattr(config, name, d)
    for f in (ROOT / "data" / "snapshot").iterdir():
        shutil.copyfile(f, tmp_path / "snapshot" / f.name)
    return tmp_path
