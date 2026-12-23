"""The database key lives in the Keychain (faked in tests by conftest.fake_keychain)."""

from medassist import config
from medassist.patients import keystore


def test_key_is_created_once_and_reused(fake_keychain):
    assert not keystore.has_key()
    key = keystore.get_or_create_key()
    assert len(key) == 64 and int(key, 16) >= 0
    assert keystore.get_or_create_key() == key
    assert fake_keychain == {(config.KEYCHAIN_SERVICE, keystore.ACCOUNT): key}


def test_keys_differ_per_service():
    assert keystore.get_or_create_key("service a") != keystore.get_or_create_key("service b")


def test_key_is_never_written_to_the_data_folder(isolated_data_dir):
    key = keystore.get_or_create_key()
    for path in isolated_data_dir.rglob("*"):
        if path.is_file():
            assert key.encode() not in path.read_bytes()


def test_a_locked_keychain_gives_a_clear_error(monkeypatch):
    import keyring
    import pytest
    from keyring.errors import KeyringLocked

    def locked(service, account):
        raise KeyringLocked("locked")

    monkeypatch.setattr(keyring, "get_password", locked)
    with pytest.raises(keystore.KeystoreError, match="Unlock it"):
        keystore.get_or_create_key()


def test_a_keychain_that_drops_the_key_is_an_error(monkeypatch):
    import keyring
    import pytest

    monkeypatch.setattr(keyring, "set_password", lambda *args: None)  # silently stores nothing
    with pytest.raises(keystore.KeystoreError, match="didn't keep"):
        keystore.get_or_create_key()


def test_concurrent_first_use_creates_one_key(fake_keychain, monkeypatch):
    """Found by the Gemini PR audit: two sessions could each create a different key."""
    import threading
    import time

    import keyring

    real_get = keyring.get_password

    def slow_get(service, account):
        value = real_get(service, account)
        time.sleep(0.05)  # widen the window between checking and creating
        return value

    monkeypatch.setattr(keyring, "get_password", slow_get)
    keys = []
    threads = [threading.Thread(target=lambda: keys.append(keystore.get_or_create_key())) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert len(keys) == 4 and len(set(keys)) == 1
