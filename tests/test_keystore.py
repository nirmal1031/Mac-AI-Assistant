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
