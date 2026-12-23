"""Two-person approval for account changes that could open patient records.

The Phase 6 review found that one administrator could reset a doctor's password, or create a
doctor account, and sign in with it. Now a different administrator or doctor has to approve
such changes, and only the approver sees the temporary password.
"""

from datetime import timedelta

import pytest

from medassist.auth import users
from medassist.auth.roles import PermissionDenied
from medassist.patients.db import PatientDB

PASSWORD = "correct horse battery"


@pytest.fixture
def db(tmp_path):
    database = PatientDB(tmp_path / "p.db", "ab" * 32)
    yield database
    database.close()


@pytest.fixture
def admin(db):
    users.create_first_admin(db, "admin", "Ada Admin", PASSWORD)
    return db.as_user("admin", "admin")


@pytest.fixture
def practice(db, admin):
    """A set-up practice: an administrator, two doctors and a nurse."""
    for name, role in (("drjones", "doctor"), ("drpatel", "doctor"), ("nurse1", "nurse")):
        users.create_user(db, name, name.title(), role, PASSWORD, must_change=False)
    return {name: db.as_user(name, role) for name, role in
            (("admin", "admin"), ("drjones", "doctor"), ("drpatel", "doctor"), ("nurse1", "nurse"))}


def test_a_new_practice_can_set_up_its_first_accounts_directly(db, admin):
    assert not users.approval_required(admin)
    users.create_user(admin, "nurse1", "Nurse One", "nurse", PASSWORD)  # no possible approver yet
    users.create_user(admin, "drjones", "Dr Jones", "doctor", PASSWORD)
    # A doctor exists now, so the next access-granting change needs a second person.
    assert users.approval_required(admin)
    with pytest.raises(users.ApprovalRequired, match="second person's approval"):
        users.create_user(admin, "drfake", "Dr Fake", "doctor", PASSWORD)


@pytest.mark.parametrize("attempt", [
    lambda a: users.create_user(a, "drfake", "Dr Fake", "doctor", PASSWORD),
    lambda a: users.create_user(a, "admin2", "My Other Account", "admin", PASSWORD),
    lambda a: users.reset_password(a, "drjones", "my own temporary pw"),
    lambda a: users.update_user(a, "nurse1", role="doctor"),
    lambda a: users.update_user(a, "admin", role="doctor"),       # making themselves a doctor
], ids=["create doctor", "create admin", "reset doctor", "promote nurse", "promote self"])
def test_one_administrator_cannot_get_into_a_clinical_account(practice, attempt):
    with pytest.raises(users.ApprovalRequired):
        attempt(practice["admin"])


def test_reactivating_needs_approval_but_renaming_and_deactivating_dont(practice):
    admin = practice["admin"]
    users.update_user(admin, "drjones", display_name="Dr Alex Jones")
    users.update_user(admin, "drjones", active=False)  # removing access is always allowed
    with pytest.raises(users.ApprovalRequired):
        users.update_user(admin, "drjones", active=True)


def test_an_approved_new_account_gets_a_password_only_the_approver_sees(db, practice):
    request = users.request_change(practice["admin"], "create", "drnew", display_name="Dr New", role="doctor")
    assert request["status"] == "pending" and "password" not in str(request).lower()
    assert users.get_user(db, "drnew") is None  # nothing happens until approved

    password = users.approve_request(practice["drjones"], request["id"])

    account = users.authenticate(db, "drnew", password)
    assert account["role"] == "doctor" and account["must_change_password"]
    stored = db._rows("SELECT * FROM account_requests WHERE id = ?", (request["id"],))[0]
    assert stored["status"] == "approved" and stored["decided_by"] == "drjones"
    assert password not in str(stored)


def test_an_approved_reset_replaces_the_password(db, practice):
    request = users.request_change(practice["admin"], "reset_password", "drpatel")
    password = users.approve_request(practice["drjones"], request["id"])
    with pytest.raises(users.AuthError):
        users.authenticate(db, "drpatel", PASSWORD)
    assert users.authenticate(db, "drpatel", password)["must_change_password"]


def test_role_change_and_reactivation_apply_on_approval(db, practice):
    admin = practice["admin"]
    users.update_user(admin, "drpatel", active=False)
    role = users.request_change(admin, "change_role", "nurse1", role="allied")
    back = users.request_change(admin, "reactivate", "drpatel")
    assert users.approve_request(practice["drjones"], role["id"]) is None
    assert users.approve_request(practice["drjones"], back["id"]) is None
    assert users.get_user(db, "nurse1")["role"] == "allied"
    assert users.get_user(db, "drpatel")["active"] == 1


def test_nobody_approves_their_own_request_or_a_request_about_themselves(practice):
    admin = practice["admin"]
    reset = users.request_change(admin, "reset_password", "drjones")
    with pytest.raises(users.AuthError, match="someone else has to approve"):
        users.approve_request(admin, reset["id"])
    with pytest.raises(users.AuthError, match="your own account"):
        users.approve_request(practice["drjones"], reset["id"])
    users.approve_request(practice["drpatel"], reset["id"])


def test_names_are_compared_case_insensitively(db, practice):
    reset = users.request_change(practice["admin"], "reset_password", "drjones")
    with pytest.raises(users.AuthError, match="someone else"):
        users.approve_request(db.as_user("ADMIN", "admin"), reset["id"])
    with pytest.raises(users.AuthError, match="your own account"):
        users.approve_request(db.as_user("DrJones", "doctor"), reset["id"])


def test_only_administrators_and_doctors_approve(db, practice):
    request = users.request_change(practice["admin"], "create", "nurse2", display_name="Nurse Two", role="nurse")
    with pytest.raises(users.AuthError, match="administrator or a doctor"):
        users.approve_request(practice["nurse1"], request["id"])
    with pytest.raises(PermissionDenied):
        users.request_change(practice["drjones"], "reset_password", "nurse1")  # doctors approve, not request
    users.create_user(db, "admin2", "Second Admin", "admin", PASSWORD, must_change=False)
    assert users.approve_request(db.as_user("admin2", "admin"), request["id"])  # another admin can


def test_a_request_can_be_approved_once_and_not_after_a_rejection(practice):
    admin, doctor = practice["admin"], practice["drjones"]
    first = users.request_change(admin, "reset_password", "nurse1")
    users.approve_request(doctor, first["id"])
    with pytest.raises(users.AuthError, match="already approved"):
        users.approve_request(practice["drpatel"], first["id"])

    second = users.request_change(admin, "reset_password", "nurse1")
    users.reject_request(doctor, second["id"], "nurse1 didn't ask for this")
    with pytest.raises(users.AuthError, match="already rejected"):
        users.approve_request(practice["drpatel"], second["id"])


def test_the_requester_can_withdraw_but_a_nurse_cannot_reject(practice):
    request = users.request_change(practice["admin"], "reset_password", "drpatel")
    with pytest.raises(PermissionDenied):
        users.reject_request(practice["nurse1"], request["id"])
    users.reject_request(practice["admin"], request["id"])
    assert users.list_requests(practice["admin"], status=None)[0]["status"] == "cancelled"


def test_old_requests_expire(db, practice):
    request = users.request_change(practice["admin"], "reset_password", "drpatel")
    old = (users._now() - timedelta(days=users.REQUEST_EXPIRY_DAYS + 1)).isoformat()
    db._db.execute("UPDATE account_requests SET requested_at = ? WHERE id = ?", (old, request["id"]))
    assert users.list_requests(practice["drjones"])[0]["expired"]
    with pytest.raises(users.AuthError, match="days old"):
        users.approve_request(practice["drjones"], request["id"])


def test_requests_are_checked_when_filed_and_again_when_approved(db, practice):
    admin = practice["admin"]
    with pytest.raises(users.AuthError, match="taken"):
        users.request_change(admin, "create", "drjones", display_name="Dr J", role="doctor")
    with pytest.raises(users.AuthError, match="No such account"):
        users.request_change(admin, "reset_password", "nobody")
    with pytest.raises(users.AuthError, match="already active"):
        users.request_change(admin, "reactivate", "drjones")
    first = users.request_change(admin, "create", "drnew", display_name="Dr New", role="doctor")
    with pytest.raises(users.AuthError, match="already waiting"):
        users.request_change(admin, "create", "drnew", display_name="Dr New", role="doctor")

    users.create_user(db, "drnew", "Someone Else", "nurse", PASSWORD)  # taken in the meantime
    with pytest.raises(users.AuthError, match="taken"):
        users.approve_request(practice["drjones"], first["id"])
    assert users.list_requests(admin)[0]["status"] == "pending"  # nothing changed


def test_the_last_administrator_still_cannot_be_demoted(practice):
    with pytest.raises(users.AuthError, match="at least one active administrator"):
        users.request_change(practice["admin"], "change_role", "admin", role="doctor")


def test_every_step_is_audited(db, practice):
    request = users.request_change(practice["admin"], "reset_password", "nurse1")
    users.approve_request(practice["drjones"], request["id"])
    log = [(e["user"], e["action"], e["entity_id"], e["detail"]) for e in db.audit_log()[:3]]
    assert log[2] == ("admin", "request", "nurse1", f"reset password (request {request['id']})")
    assert log[1][:3] == ("drjones", "update", "nurse1") and "approved by drjones" in log[1][3]
    assert log[0] == ("drjones", "approve", "nurse1", f"request {request['id']} from admin")


def test_list_requests_says_who_can_approve(practice):
    request = users.request_change(practice["admin"], "reset_password", "drjones")
    assert not users.list_requests(practice["admin"])[0]["can_approve"]     # made it
    assert not users.list_requests(practice["drjones"])[0]["can_approve"]   # about them
    assert users.list_requests(practice["drpatel"])[0]["can_approve"]
    with pytest.raises(PermissionDenied):
        users.list_requests(practice["nurse1"])
    assert request["id"] == users.list_requests(practice["drpatel"])[0]["id"]


def test_possible_approvers_exclude_the_requester_and_the_person_it_is_about(db, practice):
    reset = users.request_change(practice["admin"], "reset_password", "drjones")
    (listed,) = [r for r in users.list_requests(practice["drpatel"]) if r["id"] == reset["id"]]
    assert listed["possible_approvers"] == ["drpatel"]


def test_one_admin_and_one_doctor_cannot_approve_the_doctors_reset(db, admin):
    """Found in user testing: nobody could approve, so the doctor was locked out for good."""
    users.create_user(admin, "drsolo", "Dr Solo", "doctor", PASSWORD)  # set-up, direct
    reset = users.request_change(admin, "reset_password", "drsolo")
    assert users.list_requests(admin)[0]["possible_approvers"] == []
    assert reset["status"] == "pending"


def test_owner_recovery_script_resets_and_is_audited(db, admin, monkeypatch, capsys):
    import importlib.util
    from pathlib import Path

    from medassist import config
    from medassist.patients import keystore

    spec = importlib.util.spec_from_file_location(
        "recover_account", Path(__file__).resolve().parents[1] / "scripts" / "recover_account.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    real = PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())  # conftest's temp DB + fake Keychain
    users.create_first_admin(real, "boss", "Boss", PASSWORD)
    users.create_user(real.as_user("boss", None), "drsolo", "Dr Solo", "doctor", PASSWORD, must_change=False)
    real.close()

    assert script.main(["drsolo", "--yes"]) == 0
    password = capsys.readouterr().out.split("drsolo: ")[1].split()[0]
    real = PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())
    try:
        assert users.authenticate(real, "drsolo", password)["must_change_password"]
        entry = next(e for e in real.audit_log() if e["entity_id"] == "drsolo" and e["action"] == "update")
        assert entry["user"] == "system (owner recovery)"
    finally:
        real.close()
    assert script.main(["nobody", "--yes"]) == 1
