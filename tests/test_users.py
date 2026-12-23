"""Accounts: Argon2 hashing, sign-in, lockout, password rules and admin safeguards."""

from datetime import datetime, timedelta, timezone

import pytest

from medassist.auth import users
from medassist.auth.roles import PermissionDenied
from medassist.patients.db import PatientDB

PASSWORD = "correct horse battery"


@pytest.fixture
def db(tmp_path):
    database = PatientDB(tmp_path / "p.db", "ef" * 32)
    yield database
    database.close()


@pytest.fixture
def admin(db):
    users.create_first_admin(db, "admin", "Ada Admin", PASSWORD)
    return db.as_user("admin", "admin")


def system(admin):
    """The admin's name with system access: setup for tests that aren't about approval
    (two-person approval has its own tests in test_account_approval.py)."""
    return admin.as_user(admin.user, None)


def make(admin, username="drjones", role="doctor", must_change=False):
    return users.create_user(system(admin), username, "Dr Jones", role, PASSWORD, must_change=must_change)


def test_only_an_argon2_hash_is_stored(db, admin):
    make(admin)
    row = db._rows("SELECT password_hash FROM users WHERE username = 'drjones'")[0]
    assert row["password_hash"].startswith("$argon2id$")
    assert PASSWORD not in row["password_hash"]
    assert "password_hash" not in users.get_user(db, "drjones")
    assert all("password_hash" not in u for u in users.list_users(admin))


def test_sign_in_works_and_names_are_case_insensitive(db, admin):
    make(admin)
    assert users.authenticate(db, "DrJones ", PASSWORD)["role"] == "doctor"
    assert users.get_user(db, "drjones")["last_login"]


def test_wrong_name_and_wrong_password_give_the_same_message(db, admin):
    make(admin)
    with pytest.raises(users.AuthError) as unknown:
        users.authenticate(db, "nobody", PASSWORD)
    with pytest.raises(users.AuthError) as wrong:
        users.authenticate(db, "drjones", "wrong password!!")
    assert str(unknown.value) == str(wrong.value) == "Wrong username or password."


def test_failed_sign_ins_are_recorded_and_lock_the_account(db, admin):
    make(admin)
    for _ in range(users.MAX_FAILED_ATTEMPTS):
        with pytest.raises(users.AuthError, match="Wrong username"):
            users.authenticate(db, "drjones", "wrong password!!")
    # Locked now: even the right password is refused.
    with pytest.raises(users.AuthError, match="Too many failed attempts"):
        users.authenticate(db, "drjones", PASSWORD)
    failures = [e for e in db.audit_log() if e["action"] == "login_failed"]
    assert len(failures) == users.MAX_FAILED_ATTEMPTS + 1
    assert "locked for" in failures[1]["detail"]


def test_lock_expires(db, admin):
    make(admin)
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    with db._db:
        db._db.execute("UPDATE users SET locked_until = ? WHERE username = 'drjones'", (past,))
    assert users.authenticate(db, "drjones", PASSWORD)


def test_a_successful_sign_in_resets_the_failure_count(db, admin):
    make(admin)
    for _ in range(users.MAX_FAILED_ATTEMPTS - 1):
        with pytest.raises(users.AuthError):
            users.authenticate(db, "drjones", "wrong password!!")
    users.authenticate(db, "drjones", PASSWORD)
    with pytest.raises(users.AuthError, match="Wrong username"):  # counting starts again, not locked
        users.authenticate(db, "drjones", "wrong password!!")


def test_deactivated_accounts_cannot_sign_in(db, admin):
    make(admin)
    users.update_user(admin, "drjones", active=False)
    with pytest.raises(users.AuthError, match="deactivated"):
        users.authenticate(db, "drjones", PASSWORD)


@pytest.mark.parametrize("password, message", [
    ("short", "at least"),
    ("drjones-is-my-password", "username"),
    ("aaaaaaaaaaaaaaaa", "repetitive"),
])
def test_weak_passwords_are_refused(admin, password, message):
    with pytest.raises(users.AuthError, match=message):
        users.create_user(admin, "drjones", "Dr Jones", "doctor", password)


@pytest.mark.parametrize("username", ["ab", "has space", "x" * 33, "semi;colon"])
def test_bad_usernames_are_refused(admin, username):
    with pytest.raises(users.AuthError, match="Usernames"):
        users.create_user(admin, username, "Someone", "nurse", PASSWORD)


def test_duplicate_usernames_and_unknown_roles_are_refused(admin):
    make(admin)
    with pytest.raises(users.AuthError, match="taken"):
        make(admin, "DRJONES")
    with pytest.raises(users.AuthError, match="Unknown role"):
        make(admin, "other", role="surgeon")


def test_first_admin_can_only_be_created_once(db, admin):
    with pytest.raises(users.AuthError, match="already exist"):
        users.create_first_admin(db, "intruder", "Intruder", PASSWORD)


def test_there_is_always_an_active_admin(admin):
    with pytest.raises(users.AuthError, match="at least one active administrator"):
        users.update_user(admin, "admin", active=False)
    with pytest.raises(users.AuthError, match="at least one active administrator"):
        users.update_user(admin, "admin", role="doctor")
    make(admin, "second", role="admin")
    users.update_user(system(admin), "admin", role="doctor")  # fine now: another admin remains


def test_only_admins_manage_accounts(db, admin):
    make(admin)
    doctor = db.as_user("drjones", "doctor")
    for attempt in (lambda: users.list_users(doctor),
                    lambda: users.create_user(doctor, "x123", "X", "admin", PASSWORD),
                    lambda: users.update_user(doctor, "drjones", role="admin"),
                    lambda: users.reset_password(doctor, "admin", PASSWORD)):
        with pytest.raises(PermissionDenied):
            attempt()


def test_reset_password_forces_a_change(db, admin):
    make(admin)
    users.reset_password(system(admin), "drjones", "temporary pass 123")
    user = users.authenticate(db, "drjones", "temporary pass 123")
    assert user["must_change_password"]
    with pytest.raises(users.AuthError, match="different"):
        users.change_password(db, "drjones", "temporary pass 123", "temporary pass 123")
    users.change_password(db, "drjones", "temporary pass 123", "a brand new passphrase")
    assert not users.get_user(db, "drjones")["must_change_password"]
    with pytest.raises(users.AuthError, match="current password is wrong"):
        users.change_password(db, "drjones", "temporary pass 123", "another new passphrase")


def test_account_events_are_audited_with_who_did_them(db, admin):
    make(admin)
    users.authenticate(db, "drjones", PASSWORD)
    users.record_logout(db, "drjones", "inactivity")
    log = [(e["user"], e["action"], e["entity_id"]) for e in reversed(db.audit_log())]
    assert log == [("admin", "create", "admin"), ("admin", "create", "drjones"),
                   ("drjones", "login", "drjones"), ("drjones", "logout", "drjones")]
