import shutil

import pytest

from src.config import CONFIG_FILE, PROJECT_ROOT


@pytest.fixture
def project(tmp_path):
    """An empty project folder with the real config, so tests never touch real files."""
    (tmp_path / "config").mkdir()
    shutil.copy(PROJECT_ROOT / CONFIG_FILE, tmp_path / CONFIG_FILE)
    return tmp_path
