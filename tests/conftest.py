import pytest

from medassist import config


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Keep every test away from the real app data in ~/Library/Application Support."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "LIBRARY_PATH", tmp_path / "library.db")
    monkeypatch.setattr(config, "PATIENTS_PATH", tmp_path / "patients.db")
    return tmp_path


@pytest.fixture(autouse=True)
def fake_keychain(monkeypatch):
    """An in-memory keychain, so no test ever reads or writes the real macOS Keychain."""
    import keyring

    store = {}
    monkeypatch.setattr(keyring, "get_password", lambda service, account: store.get((service, account)))
    monkeypatch.setattr(keyring, "set_password",
                        lambda service, account, value: store.__setitem__((service, account), value))
    return store
