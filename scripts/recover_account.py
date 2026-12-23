"""Owner recovery: reset an account's password without a second approver.

For when two-person approval can't work, e.g. a practice with one administrator and one doctor
where the doctor has lost their password: nobody else can approve the reset. Run it on the Mac
that holds the database. It needs this user's Keychain, which already unlocks the whole
database, so it gives no access that wasn't there. Every use is written to the audit log as
"system (owner recovery)". A new temporary password is printed once; the person must change it
at their next sign-in. Failed attempts and any lockout are cleared.

    python scripts/recover_account.py USERNAME
    python scripts/recover_account.py --list        # accounts and pending requests
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from medassist import config  # noqa: E402
from medassist.auth import users  # noqa: E402
from medassist.patients import keystore  # noqa: E402
from medassist.patients.db import PatientDB  # noqa: E402

ACTOR = "system (owner recovery)"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("username", nargs="?", help="the account whose password to reset")
    parser.add_argument("--list", action="store_true", help="show accounts and pending requests")
    parser.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    args = parser.parse_args(argv)
    if not args.list and not args.username:
        parser.error("give a USERNAME, or --list")
    if not keystore.has_key():
        print(f"No MedAssist database on this Mac ({config.PATIENTS_PATH}).")
        return 1

    db = PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())
    system = db.as_user(ACTOR, None)
    try:
        if args.list:
            for u in users.list_users(system):
                print(f"{u['username']:<20} {u['role']:<7} {'active' if u['active'] else 'inactive'}")
            for r in users.list_requests(system):
                who = ", ".join(r["possible_approvers"]) or "NOBODY (use this script)"
                print(f"request #{r['id']}: {r['kind']} {r['username']} - can be approved by {who}")
            return 0
        account = users.get_user(db, args.username)
        if not account:
            print(f"No account called {args.username!r}. Use --list to see them.")
            return 1
        if not args.yes and input(f"Reset the password of {account['username']} ({account['role']})? "
                                  "This is recorded in the audit log. [y/N] ").strip().lower() != "y":
            print("Nothing changed.")
            return 1
        password = users.temporary_password()
        users.reset_password(system, account["username"], password)
        print(f"Temporary password for {account['username']}: {password}")
        print("Give it to them privately. They must choose a new one when they sign in.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
