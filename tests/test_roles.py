"""Role permissions are enforced by the database layer, whatever the UI shows."""

import pytest

from medassist.auth.roles import PERMISSIONS, ROLES, PermissionDenied, can
from medassist.patients import synthea
from medassist.patients.db import PatientDB
from tests.test_synthea import FIXTURE


@pytest.fixture
def db(tmp_path):
    database = PatientDB(tmp_path / "p.db", "12" * 32)
    database.add_patient("Jane", "Synthetic", "1980-05-17", "Female", is_synthetic=True)
    yield database
    database.close()


def test_every_permission_names_known_roles():
    for roles in PERMISSIONS.values():
        assert roles <= set(ROLES)
    assert not can("doctor", "no such permission")


def test_admins_never_see_clinical_data(db):
    admin = db.as_user("admin", "admin")
    for attempt in (admin.list_patients, lambda: admin.get_patient(1), lambda: admin.records("symptoms", 1),
                    lambda: admin.audit_log(1), lambda: admin.add_symptom(1, "Cough"),
                    lambda: synthea.import_csv(admin, FIXTURE)):
        with pytest.raises(PermissionDenied):
            attempt()
    assert admin.audit_log()  # the whole log (who did what), which names no patient details


@pytest.mark.parametrize("role", ["doctor", "nurse", "allied"])
def test_clinicians_view_and_record(db, role):
    clinician = db.as_user(f"a-{role}", role)
    assert clinician.list_patients()
    clinician.add_symptom(1, "Cough")
    clinician.add_observation(1, "Heart rate", 80, "/min")
    assert clinician.audit_log(1)
    with pytest.raises(PermissionDenied):
        clinician.audit_log()  # only admins read the whole log


@pytest.mark.parametrize("role", ["doctor", "nurse", "allied"])
def test_every_clinician_saves_assessments_and_notes(db, role):
    """Allied health workers (physiotherapists, counsellors...) assess and record too."""
    clinician = db.as_user(f"a-{role}", role)
    clinician.save_assessment(1, "Knee pain", {"assessment": {}}, model="m")
    note = clinician.add_note(1, "Assessment", "Knee ROM", "Flexion 95 degrees", follow_up="2099-01-15")
    clinician.amend_note(note, "Flexion 100 degrees", reason="measurement corrected")
    with pytest.raises(PermissionDenied):
        db.as_user("admin", "admin").add_note(1, "Assessment", "x", "y")


@pytest.mark.parametrize("role", ["nurse", "allied"])
def test_only_doctors_export_delete_and_import(db, role):
    other = db.as_user("x", role)
    for attempt in (lambda: other.export_patient(1), lambda: other.delete_patient(1),
                    lambda: synthea.import_csv(other, FIXTURE)):
        with pytest.raises(PermissionDenied):
            attempt()
    doctor = db.as_user("d", "doctor")
    assert synthea.import_csv(doctor, FIXTURE)["patients"] == 3
    doctor.export_patient(1)
    doctor.delete_patient(1)


def test_each_users_actions_are_audited_under_their_own_name(db):
    db.as_user("nurse-amy", "nurse").add_symptom(1, "Cough")
    db.as_user("dr-bo", "doctor").record_view(1)
    entries = [(e["user"], e["action"]) for e in db.audit_log(1)[:2]]
    assert entries == [("dr-bo", "view"), ("nurse-amy", "create")]
    assert db.user == "system"  # handles don't change the shared connection's identity
