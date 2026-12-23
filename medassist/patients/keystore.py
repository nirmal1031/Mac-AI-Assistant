"""The patient database key, kept in the macOS Keychain — never in a file on disk.

The key is 32 random bytes created on first use. Losing it (for example by deleting the
Keychain item) makes the database unreadable, which is the point of encryption; back up
patient records with the per-patient export on the Patients page.
"""

import secrets

import keyring

from medassist import config

ACCOUNT = "database-key"


def get_or_create_key(service=None):
    """Return the hex-encoded database key, creating and storing one if none exists."""
    service = service or config.KEYCHAIN_SERVICE
    key = keyring.get_password(service, ACCOUNT)
    if not key:
        key = secrets.token_hex(32)
        keyring.set_password(service, ACCOUNT, key)
    return key


def has_key(service=None):
    return keyring.get_password(service or config.KEYCHAIN_SERVICE, ACCOUNT) is not None
