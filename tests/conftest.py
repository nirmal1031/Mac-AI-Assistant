import pytest

from medassist import config


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Keep every test away from the real app data in ~/Library/Application Support."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "LIBRARY_PATH", tmp_path / "library.db")
    return tmp_path
