"""User accounts, stored in the encrypted patient database.

Passwords are hashed with Argon2id; only the hash is stored. Sign-in failures are counted
per account, and after MAX_FAILED_ATTEMPTS the account is locked for LOCK_MINUTES. Every
sign-in, sign-out and account change is written to the audit log. Accounts are never
deleted, only deactivated, so the audit log's names always refer to a real account.
"""

from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from medassist.auth.roles import ROLES, require

MIN_PASSWORD_LENGTH = 12
MAX_FAILED_ATTEMPTS = 5
LOCK_MINUTES = 15

_hasher = PasswordHasher()  # Argon2id, 64 MiB, 3 passes
# Verified when the username doesn't exist, so a wrong name takes as long as a wrong password.
_DUMMY_HASH = _hasher.hash("not a real password, only used for timing")

PUBLIC_FIELDS = ("id", "username", "display_name", "role", "active", "must_change_password",
                 "created_at", "last_login")


class AuthError(Exception):
    """Sign-in failed, or an account request was invalid. The message is safe to show."""


def _now():
    return datetime.now(timezone.utc)


def _public(row):
    return {k: row[k] for k in PUBLIC_FIELDS} if row else None


def _row(db, username):
    rows = db._rows("SELECT * FROM users WHERE username = ?", (username.strip(),))
    return rows[0] if rows else None


def _admin_check(db):
    if db.role is not None:
        require(db.role, "manage_users")


def check_password(password, username=""):
    """Raise AuthError if ``password`` is too weak to accept."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"Use at least {MIN_PASSWORD_LENGTH} characters.")
    if username and username.strip().lower() in password.lower():
        raise AuthError("The password can't contain the username.")
    if len(set(password)) < 5:
        raise AuthError("Use a less repetitive password.")


def _check_username(username):
    username = username.strip()
    if not (3 <= len(username) <= 32) or not all(c.isalnum() or c in "._-" for c in username):
        raise AuthError("Usernames are 3–32 letters, digits, dots, dashes or underscores.")
    return username


# --- Reading ---------------------------------------------------------------
def has_users(db):
    return bool(db._rows("SELECT 1 FROM users LIMIT 1"))


def get_user(db, username):
    """An account's public fields (never the hash), or None."""
    return _public(_row(db, username))


def list_users(db):
    _admin_check(db)
    return [_public(r) for r in db._rows("SELECT * FROM users ORDER BY active DESC, username")]


# --- Creating and changing accounts ------------------------------------------
def _insert(db, username, display_name, role, password, must_change):
    username = _check_username(username)
    if role not in ROLES:
        raise AuthError(f"Unknown role {role!r}.")
    if not display_name.strip():
        raise AuthError("Enter the person's name.")
    check_password(password, username)
    if _row(db, username):
        raise AuthError(f"The username {username!r} is taken.")
    db._db.execute(
        "INSERT INTO users (username, display_name, role, password_hash, must_change_password, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (username, display_name.strip(), role, _hasher.hash(password), int(must_change), _now().isoformat()),
    )
    db._audit("create", "user", username, detail=f"role {role}")
    return get_user(db, username)


def create_first_admin(db, username, display_name, password):
    """First run only: create the administrator account. Fails once any account exists."""
    with db._lock, db._db:
        if has_users(db):
            raise AuthError("Accounts already exist; ask an administrator for one.")
        db_as = db.as_user(username.strip(), "admin")
        return _insert(db_as, username, display_name, "admin", password, must_change=False)


def create_user(db, username, display_name, role, temporary_password, *, must_change=True):
    """Create an account (administrators only). By default the person must change the
    password at first sign-in."""
    _admin_check(db)
    with db._lock, db._db:
        return _insert(db, username, display_name, role, temporary_password, must_change=must_change)


def _active_admins(db, excluding=None):
    return [r for r in db._rows("SELECT username FROM users WHERE role = 'admin' AND active = 1")
            if r["username"].lower() != (excluding or "").lower()]


def update_user(db, username, *, role=None, active=None, display_name=None):
    """Change an account's role, name or active state (administrators only)."""
    _admin_check(db)
    with db._lock, db._db:
        row = _row(db, username)
        if not row:
            raise AuthError("No such account.")
        changes = {}
        if role is not None and role != row["role"]:
            if role not in ROLES:
                raise AuthError(f"Unknown role {role!r}.")
            changes["role"] = role
        if active is not None and int(active) != row["active"]:
            changes["active"] = int(active)
        if display_name is not None and display_name.strip() and display_name.strip() != row["display_name"]:
            changes["display_name"] = display_name.strip()
        losing_admin = row["role"] == "admin" and row["active"] and (
            changes.get("role", "admin") != "admin" or changes.get("active", 1) == 0)
        if losing_admin and not _active_admins(db, excluding=row["username"]):
            raise AuthError("There must always be at least one active administrator.")
        if not changes:
            return get_user(db, username)
        assignments = ", ".join(f"{k} = ?" for k in changes)
        db._db.execute(f"UPDATE users SET {assignments} WHERE id = ?", (*changes.values(), row["id"]))
        db._audit("update", "user", row["username"],
                  detail=", ".join(f"{k} → {v}" for k, v in changes.items()))
    return get_user(db, username)


def reset_password(db, username, temporary_password):
    """Set a temporary password (administrators only); it must be changed at next sign-in."""
    _admin_check(db)
    check_password(temporary_password, username)
    with db._lock, db._db:
        row = _row(db, username)
        if not row:
            raise AuthError("No such account.")
        db._db.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 1, failed_attempts = 0, "
            "locked_until = NULL WHERE id = ?", (_hasher.hash(temporary_password), row["id"]))
        db._audit("update", "user", row["username"], detail="password reset by administrator")


def change_password(db, username, current_password, new_password):
    """A signed-in user changes their own password."""
    with db._lock, db._db:
        row = _row(db, username)
        if not row or not _verify(row["password_hash"], current_password):
            raise AuthError("The current password is wrong.")
        if current_password == new_password:
            raise AuthError("Choose a different password.")
        check_password(new_password, username)
        db._db.execute("UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?",
                       (_hasher.hash(new_password), row["id"]))
        db._audit("update", "user", row["username"], detail="changed own password")


# --- Signing in and out -------------------------------------------------------
def _verify(password_hash, password):
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def authenticate(db, username, password):
    """Return the account's public fields if the password is right; otherwise raise AuthError.

    The message never says whether the username exists. Failures are committed (counted and
    audited) before the error is raised, so they can't be rolled back with it.
    """
    username = username.strip()
    error = None
    with db._lock, db._db:
        row = _row(db, username)
        # An unknown username isn't recorded: people sometimes type their password there.
        as_attempt = db.as_user(row["username"] if row else "(unknown username)", None)
        if row is None:
            _verify(_DUMMY_HASH, password)
            as_attempt._audit("login_failed", "user", None, detail="unknown username")
            error = "Wrong username or password."
        elif not row["active"]:
            as_attempt._audit("login_failed", "user", row["username"], detail="account deactivated")
            error = "This account is deactivated. Ask an administrator."
        elif row["locked_until"] and datetime.fromisoformat(row["locked_until"]) > _now():
            minutes = int((datetime.fromisoformat(row["locked_until"]) - _now()).total_seconds() // 60) + 1
            as_attempt._audit("login_failed", "user", row["username"], detail="account locked")
            error = f"Too many failed attempts. Try again in {minutes} min, or ask an administrator."
        elif not _verify(row["password_hash"], password):
            failures = row["failed_attempts"] + 1
            locked = (_now() + timedelta(minutes=LOCK_MINUTES)).isoformat() if failures >= MAX_FAILED_ATTEMPTS else None
            db._db.execute("UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?",
                           (0 if locked else failures, locked, row["id"]))
            as_attempt._audit("login_failed", "user", row["username"],
                              detail="wrong password" + (f"; locked for {LOCK_MINUTES} min" if locked else ""))
            error = "Wrong username or password."
        else:
            updates = {"failed_attempts": 0, "locked_until": None, "last_login": _now().isoformat()}
            if _hasher.check_needs_rehash(row["password_hash"]):
                updates["password_hash"] = _hasher.hash(password)
            db._db.execute(f"UPDATE users SET {', '.join(f'{k} = ?' for k in updates)} WHERE id = ?",
                           (*updates.values(), row["id"]))
            as_attempt._audit("login", "user", row["username"])
    if error:
        raise AuthError(error)
    return get_user(db, username)


def record_logout(db, username, reason="signed out"):
    with db._lock, db._db:
        db.as_user(username, None)._audit("logout", "user", username, detail=reason)
