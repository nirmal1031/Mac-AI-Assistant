"""The patient database key, kept in the macOS Keychain — never in a file on disk.

The key is 32 random bytes created on first use. Losing it (for example by deleting the
Keychain item) makes the database unreadable, which is the point of encryption; back up
patient records with the per-patient export on the Patients page.
"""

import secrets
import threading

import keyring
from keyring.errors import KeyringError

from medassist import config

ACCOUNT = "database-key"
_lock = threading.Lock()


class KeystoreError(Exception):
    """The Keychain couldn't be read or written (for example, it is locked)."""


def get_or_create_key(service=None):
    """Return the hex-encoded database key, creating and storing one if none exists."""
    service = service or config.KEYCHAIN_SERVICE
    try:
        # One creator at a time, so two sessions starting together can't make different keys.
        with _lock:
            key = keyring.get_password(service, ACCOUNT)
            if not key:
                keyring.set_password(service, ACCOUNT, secrets.token_hex(32))
                # Return what the Keychain actually holds, never a key it didn't keep.
                key = keyring.get_password(service, ACCOUNT)
    except KeyringError as e:
        raise KeystoreError(f"The macOS Keychain couldn't be used ({e}). Unlock it and try again.") from e
    if not key:
        raise KeystoreError("The macOS Keychain didn't keep the database key.")
    return key


def has_key(service=None):
    return keyring.get_password(service or config.KEYCHAIN_SERVICE, ACCOUNT) is not None
