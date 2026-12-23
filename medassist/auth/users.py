"""User accounts, stored in the encrypted patient database.

Passwords are hashed with Argon2id; only the hash is stored. Sign-in failures are counted
per account, and after MAX_FAILED_ATTEMPTS the account is locked for LOCK_MINUTES. Every
sign-in, sign-out and account change is written to the audit log. Accounts are never
deleted, only deactivated, so the audit log's names always refer to a real account.

Two-person approval: an administrator can't on their own make a change that would let them
sign in to an account that sees patients: creating an account, resetting a password, changing
a role or reactivating an account. They file a request (``request_change``) and a different
administrator or doctor approves it (``approve_request``), who also receives any temporary
password, so the requester never learns it. Renaming and deactivating stay one-person: they
grant no access. Until a second possible approver (another administrator or a doctor) has ever
existed, an administrator can still make these changes directly, so a new practice can set
up its first accounts; ``approval_required`` says which applies. System handles (role None:
tests, imports) are never asked for approval.
"""

import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from medassist.auth.roles import ROLES, can, require

MIN_PASSWORD_LENGTH = 12
REQUEST_EXPIRY_DAYS = 7    # a request nobody approved within this time can no longer be approved
APPROVERS = ("admin", "doctor")
REQUEST_KINDS = {
    "create": "Create an account",
    "reset_password": "Reset password",
    "change_role": "Change role",
    "reactivate": "Reactivate account",
}
MAX_FAILED_ATTEMPTS = 5
LOCK_MINUTES = 15

_hasher = PasswordHasher()  # Argon2id, 64 MiB, 3 passes
# Verified when the username doesn't exist, so a wrong name takes as long as a wrong password.
_DUMMY_HASH = _hasher.hash("not a real password, only used for timing")

PUBLIC_FIELDS = ("id", "username", "display_name", "role", "active", "must_change_password",
                 "created_at", "last_login")


class AuthError(Exception):
    """Sign-in failed, or an account request was invalid. The message is safe to show."""


class ApprovalRequired(AuthError):
    """The change needs a second person: file it with request_change instead."""


def temporary_password():
    """A random temporary password to hand over privately; it must be changed at first sign-in."""
    return "-".join(secrets.token_urlsafe(4) for _ in range(4))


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


def approval_required(db):
    """True if this handle's access-granting account changes need a second person's approval."""
    if db.role is None:
        return False
    others = db._rows("SELECT 1 FROM users WHERE role IN ('admin', 'doctor') AND username != ? LIMIT 1",
                      (db.user or "",))
    return bool(others)


def _needs_approval(db, what):
    if approval_required(db):
        raise ApprovalRequired(f"{what} needs a second person's approval. Request it, and another "
                               "administrator or a doctor can approve it.")


def create_user(db, username, display_name, role, temporary_password, *, must_change=True):
    """Create an account (administrators only). By default the person must change the
    password at first sign-in. Needs approval once a second approver exists (see module doc)."""
    _admin_check(db)
    _needs_approval(db, "Creating an account")
    with db._lock, db._db:
        return _insert(db, username, display_name, role, temporary_password, must_change=must_change)


def _active_admins(db, excluding=None):
    return [r for r in db._rows("SELECT username FROM users WHERE role = 'admin' AND active = 1")
            if r["username"].lower() != (excluding or "").lower()]


def update_user(db, username, *, role=None, active=None, display_name=None):
    """Change an account's role, name or active state (administrators only). Role changes and
    reactivation need approval once a second approver exists; renaming and deactivating don't."""
    _admin_check(db)
    row = _row(db, username)
    if row and role is not None and role != row["role"]:
        _needs_approval(db, "Changing a role")
    if row and active and not row["active"]:
        _needs_approval(db, "Reactivating an account")
    with db._lock, db._db:
        return _update(db, username, role=role, active=active, display_name=display_name)


def _update(db, username, *, role=None, active=None, display_name=None, detail_suffix=""):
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
              detail=", ".join(f"{k} → {v}" for k, v in changes.items()) + detail_suffix)
    return get_user(db, username)


def reset_password(db, username, temporary_password):
    """Set a temporary password (administrators only); it must be changed at next sign-in.
    Needs approval once a second approver exists (see module doc)."""
    _admin_check(db)
    _needs_approval(db, "Resetting a password")
    with db._lock, db._db:
        _reset(db, username, temporary_password, "password reset by administrator")


def _reset(db, username, temporary_password, detail):
    check_password(temporary_password, username)
    row = _row(db, username)
    if not row:
        raise AuthError("No such account.")
    db._db.execute(
        "UPDATE users SET password_hash = ?, must_change_password = 1, failed_attempts = 0, "
        "locked_until = NULL WHERE id = ?", (_hasher.hash(temporary_password), row["id"]))
    db._audit("update", "user", row["username"], detail=detail)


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


# --- Two-person approval -------------------------------------------------------
def _request(db, request_id):
    rows = db._rows("SELECT * FROM account_requests WHERE id = ?", (request_id,))
    if not rows:
        raise AuthError("No such request.")
    return rows[0]


def _expired(request):
    return datetime.fromisoformat(request["requested_at"]) < _now() - timedelta(days=REQUEST_EXPIRY_DAYS)


def _validate_request(db, kind, username, display_name, role):
    """Raise AuthError if the change couldn't be made; checked when filed and again when approved."""
    row = _row(db, username)
    if kind == "create":
        _check_username(username)
        if role not in ROLES:
            raise AuthError(f"Unknown role {role!r}.")
        if not (display_name or "").strip():
            raise AuthError("Enter the person's name.")
        if row:
            raise AuthError(f"The username {username.strip()!r} is taken.")
        return
    if not row:
        raise AuthError("No such account.")
    if kind == "change_role":
        if role not in ROLES:
            raise AuthError(f"Unknown role {role!r}.")
        if role == row["role"]:
            raise AuthError("The account already has that role.")
        if row["role"] == "admin" and row["active"] and not _active_admins(db, excluding=row["username"]):
            raise AuthError("There must always be at least one active administrator.")
    elif kind == "reactivate" and row["active"]:
        raise AuthError("The account is already active.")


def request_change(db, kind, username, *, role=None, display_name=None):
    """File a change for a second person to approve (administrators only). Returns the request."""
    _admin_check(db)
    if kind not in REQUEST_KINDS:
        raise AuthError(f"Unknown request {kind!r}.")
    username = username.strip()
    with db._lock, db._db:
        _validate_request(db, kind, username, display_name, role)
        if db._rows("SELECT 1 FROM account_requests WHERE status = 'pending' AND kind = ? AND username = ?",
                    (kind, username)):
            raise AuthError("The same request is already waiting for approval.")
        cursor = db._db.execute(
            "INSERT INTO account_requests (kind, username, display_name, role, requested_by, requested_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (kind, username, (display_name or "").strip() or None, role, db.user, _now().isoformat()))
        db._audit("request", "user", username, detail=f"{REQUEST_KINDS[kind].lower()} (request {cursor.lastrowid})")
    return _request(db, cursor.lastrowid)


def list_requests(db, status="pending"):
    """Requests with ``status`` (None = all), newest first, each with ``expired`` and, for this
    handle, ``can_approve``. Administrators and doctors only."""
    if db.role is not None and not (can(db.role, "manage_users") or can(db.role, "approve_account_changes")):
        require(db.role, "approve_account_changes")
    sql, args = "SELECT * FROM account_requests", ()
    if status:
        sql, args = sql + " WHERE status = ?", (status,)
    rows = db._rows(sql + " ORDER BY id DESC", args)
    for r in rows:
        r["expired"] = r["status"] == "pending" and _expired(r)
        r["can_approve"] = _approval_problem(db, r) is None
        r["possible_approvers"] = possible_approvers(db, r)
    return rows


def possible_approvers(db, request):
    """Active accounts that could approve ``request``: administrators and doctors other than
    the requester and the account it is about. Empty means nobody can (see scripts/recover_account.py)."""
    excluded = {request["requested_by"].lower(), request["username"].lower()}
    return [r["username"] for r in db._rows(
        "SELECT username FROM users WHERE active = 1 AND role IN ('admin', 'doctor') ORDER BY username")
        if r["username"].lower() not in excluded]


def _approval_problem(db, request):
    """Why this handle can't approve ``request``, or None if it can."""
    if db.role is not None and not can(db.role, "approve_account_changes"):
        return "Only an administrator or a doctor can approve account changes."
    if request["status"] != "pending":
        return f"This request was already {request['status']}."
    if _expired(request):
        return f"This request is more than {REQUEST_EXPIRY_DAYS} days old. Ask for a new one."
    me = (db.user or "").lower()
    if me == request["requested_by"].lower():
        return "You made this request, so someone else has to approve it."
    if me == request["username"].lower():
        return "A request about your own account has to be approved by someone else."
    return None


def approve_request(db, request_id):
    """Approve and apply a request. Returns the temporary password for a new account or a
    reset (shown once to the approver, who hands it over), otherwise None."""
    with db._lock, db._db:
        request = _request(db, request_id)
        problem = _approval_problem(db, request)
        if problem:
            raise AuthError(problem)
        kind, username = request["kind"], request["username"]
        _validate_request(db, kind, username, request["display_name"], request["role"])
        source = f" (request {request_id} from {request['requested_by']}, approved by {db.user})"
        password = None
        if kind == "create":
            password = temporary_password()
            _insert(db, username, request["display_name"], request["role"], password, must_change=True)
        elif kind == "reset_password":
            password = temporary_password()
            _reset(db, username, password, "password reset" + source)
        elif kind == "change_role":
            _update(db, username, role=request["role"], detail_suffix=source)
        elif kind == "reactivate":
            _update(db, username, active=True, detail_suffix=source)
        db._db.execute("UPDATE account_requests SET status = 'approved', decided_by = ?, decided_at = ? "
                       "WHERE id = ?", (db.user, _now().isoformat(), request_id))
        db._audit("approve", "user", username, detail=f"request {request_id} from {request['requested_by']}")
    return password


def reject_request(db, request_id, note=""):
    """Turn a request down (an approver) or withdraw it (the administrator who made it)."""
    with db._lock, db._db:
        request = _request(db, request_id)
        if request["status"] != "pending":
            raise AuthError(f"This request was already {request['status']}.")
        own = (db.user or "").lower() == request["requested_by"].lower()
        if db.role is not None and not own:
            require(db.role, "approve_account_changes")
        status = "cancelled" if own else "rejected"
        db._db.execute("UPDATE account_requests SET status = ?, decided_by = ?, decided_at = ?, note = ? "
                       "WHERE id = ?", (status, db.user, _now().isoformat(), note.strip(), request_id))
        db._audit("cancel" if own else "reject", "user", request["username"], detail=f"request {request_id}")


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
