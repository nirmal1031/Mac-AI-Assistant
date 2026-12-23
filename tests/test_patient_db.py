"""The encrypted patient database: encryption, records, audit log and the synthetic/real rule."""

import secrets
import sqlite3
import threading

import pytest

from medassist.patients.db import PatientDB, PatientDBError, age_on

KEY = "ab" * 32


@pytest.fixture
def db(tmp_path):
    database = PatientDB(tmp_path / "patients.db", KEY, user="dr test")
    yield database
    database.close()


def add_jane(db, **kw):
    return db.add_patient("Jane", "Synthetic", "1980-05-17", "Female", is_synthetic=True, **kw)


def test_file_is_encrypted_and_needs_the_key(tmp_path):
    path = tmp_path / "patients.db"
    db = PatientDB(path, KEY)
    db.add_patient("Unmistakable", "Surname", "1970-01-01", "Male", is_synthetic=True)
    db.close()

    raw = path.read_bytes()
    assert b"Unmistakable" not in raw and not raw.startswith(b"SQLite format 3")
    with pytest.raises(sqlite3.DatabaseError):
        sqlite3.connect(path).execute("SELECT * FROM patients").fetchall()
    with pytest.raises(PatientDBError, match="can't be opened"):
        PatientDB(path, secrets.token_hex(32))
    assert PatientDB(path, KEY).list_patients()[0]["first_name"] == "Unmistakable"


@pytest.mark.parametrize("bad", ["", "abc", "zz" * 32, "ab" * 31 + "'x", None])
def test_only_hex_keys_are_accepted(tmp_path, bad):
    with pytest.raises(PatientDBError, match="64 hexadecimal"):
        PatientDB(tmp_path / "p.db", bad)


def test_patient_round_trip_and_search(db):
    jane = add_jane(db)
    db.add_patient("Omar", "Example", "2001-12-01", "Male", is_synthetic=True)
    assert db.get_patient(jane)["birth_date"] == "1980-05-17"
    assert [p["first_name"] for p in db.list_patients("jane syn")] == ["Jane"]  # case-insensitive
    assert db.list_patients("nobody") == []
    assert [p["first_name"] for p in db.list_patients("Jane Synth")] == ["Jane"]
    assert [p["last_name"] for p in db.list_patients()] == ["Example", "Synthetic"]


@pytest.mark.parametrize("args, message", [
    (("", "X", "1980-01-01", "Female"), "name"),
    (("A", "B", "1980-13-01", "Female"), "valid date"),
    (("A", "B", "1980-01-01", "Robot"), "Sex"),
])
def test_invalid_patients_are_rejected(db, args, message):
    with pytest.raises(PatientDBError, match=message):
        db.add_patient(*args, is_synthetic=True)


def test_synthetic_and_real_patients_never_mix(tmp_path):
    synthetic = PatientDB(tmp_path / "dev.db", KEY)
    add_jane(synthetic)
    with pytest.raises(PatientDBError, match="synthetic development database"):
        synthetic.add_patient("Real", "Person", "1980-01-01", "Female")

    real = PatientDB(tmp_path / "clinic.db", KEY)
    real.add_patient("Real", "Person", "1980-01-01", "Female")
    with pytest.raises(PatientDBError, match="holds real patients"):
        add_jane(real)


def test_clinical_records_are_stored_newest_first(db):
    jane = add_jane(db)
    visit = db.add_encounter(jane, "2026-01-02T09:00:00Z", kind="ambulatory", reason="Cough")
    db.add_symptom(jane, "Dry cough", "mild", recorded_at="2026-01-02T09:05:00Z", encounter_id=visit)
    db.add_observation(jane, "Heart rate", 88, "/min", recorded_at="2026-01-01T09:00:00Z")
    db.add_observation(jane, "Heart rate", 96, "/min", recorded_at="2026-01-02T09:00:00Z")
    db.add_condition(jane, "Acute bronchitis", "2026-01-02", resolved="2026-01-20")

    assert [o["value"] for o in db.records("observations", jane)] == [96, 88]
    assert db.records("symptoms", jane)[0]["encounter_id"] == visit
    assert db.observation_names(jane) == ["Heart rate"]
    with pytest.raises(PatientDBError):
        db.records("audit_log", jane)  # not a patient table
    with pytest.raises(PatientDBError, match="Describe"):
        db.add_symptom(jane, "   ")


def test_attachments_are_stored_but_not_listed_with_their_bytes(db):
    jane = add_jane(db)
    file_id = db.add_attachment(jane, "rash.jpg", "image/jpeg", b"\xff\xd8 image bytes")
    listed = db.records("attachments", jane)
    assert "data" not in listed[0]
    assert db.get_attachment(file_id)["data"] == b"\xff\xd8 image bytes"


def test_update_patient(db):
    jane = add_jane(db)
    db.update_patient(jane, notes="Allergic to penicillin", sex="Other")
    assert db.get_patient(jane)["notes"] == "Allergic to penicillin"
    with pytest.raises(PatientDBError, match="Can't update"):
        db.update_patient(jane, is_synthetic=0)  # can't relabel a synthetic record as real
    with pytest.raises(PatientDBError, match="Sex"):
        db.update_patient(jane, sex="?")


def test_every_access_is_audited_with_the_user(db):
    jane = add_jane(db)
    db.record_view(jane)
    db.update_patient(jane, notes="x")
    db.add_symptom(jane, "Fever")
    db.export_patient(jane)

    log = db.audit_log(jane)
    assert [e["action"] for e in reversed(log)] == ["create", "view", "update", "create", "export"]
    assert {e["user"] for e in log} == {"dr test"}
    assert log[2]["detail"] == "changed notes"


def test_audit_log_is_append_only_and_survives_deletion(db):
    jane = add_jane(db)
    db.add_symptom(jane, "Fever")
    db.delete_patient(jane)

    assert db.get_patient(jane) is None
    assert db.records("symptoms", jane) == []  # deleted with the patient
    assert db.audit_log(jane)[0]["action"] == "delete"
    with pytest.raises(Exception, match="append-only"):
        with db._db:
            db._db.execute("DELETE FROM audit_log")
    with pytest.raises(Exception, match="append-only"):
        with db._db:
            db._db.execute("UPDATE audit_log SET user = 'someone else'")


def test_saved_assessment_and_export(db):
    jane = add_jane(db)
    db.add_attachment(jane, "note.txt", "text/plain", b"hello")
    db.save_assessment(jane, "Cough and fever", {"assessment": {"summary": "Possible pneumonia"}}, model="m")

    export = db.export_patient(jane)
    assert export["patient"]["first_name"] == "Jane"
    assert export["assessments"][0]["result"] == {"assessment": {"summary": "Possible pneumonia"}}
    assert export["assessments"][0]["created_by"] == "dr test"
    assert export["attachments"][0]["data"] == "aGVsbG8="  # base64, so the export is valid JSON


def test_batch_is_all_or_nothing(db):
    with pytest.raises(RuntimeError):
        with db.batch():
            add_jane(db)
            raise RuntimeError("import failed half way")
    assert db.list_patients() == []
    assert db.audit_log() == []


def test_other_sessions_never_join_a_batch(db):
    """A write from another thread during a batch must wait, and is audited on its own."""
    add_jane(db)
    started, done = threading.Event(), []

    def other_session():
        started.wait(timeout=5)
        done.append(db.add_patient("Omar", "Example", "2001-12-01", "Male", is_synthetic=True))

    thread = threading.Thread(target=other_session)
    thread.start()
    with db.batch():
        db.add_patient("Batch", "Patient", "1990-01-01", "Female", is_synthetic=True)
        started.set()
        thread.join(timeout=0.3)
        assert not done  # still waiting for the batch to finish
    thread.join(timeout=5)

    created = [e for e in db.audit_log() if e["action"] == "create"]
    assert len(done) == 1 and str(done[0]) in {e["patient_id"] for e in created}


def test_age_on():
    from datetime import date
    assert age_on("1980-05-17", date(2026, 5, 16)) == 45
    assert age_on("1980-05-17", date(2026, 5, 17)) == 46


def test_notes_keep_every_version_when_amended(db):
    jane = add_jane(db)
    physio = db.as_user("physio-sam", "allied")
    first = physio.add_note(jane, "Treatment / exercise plan", "Home exercises",
                            "Quad sets 3x10 daily", follow_up="2099-02-01")
    physio.add_note(jane, "Progress note", "Week 2", "Less pain on stairs")
    second = physio.amend_note(first, "Quad sets 3x15 daily", reason="progressed load")
    db.as_user("dr-bo", "doctor").amend_note(second, "Quad sets 3x15 daily, add step-ups", reason="added step-ups")

    current = db.notes(jane)
    assert [n["title"] for n in current] == ["Home exercises", "Week 2"]  # latest versions only
    plan = current[0]
    assert plan["body"].endswith("add step-ups") and plan["created_by"] == "dr-bo"
    assert [v["body"] for v in plan["history"]] == ["Quad sets 3x15 daily", "Quad sets 3x10 daily"]
    assert plan["follow_up"] is None  # an amendment states its own follow-up
    assert len(db.records("clinical_notes", jane)) == 4  # nothing was overwritten
    assert [n["kind"] for n in db.notes(jane, kinds=["Progress note"])] == ["Progress note"]
    amends = [e for e in db.audit_log(jane) if e["action"] == "amend"]
    assert len(amends) == 2 and "progressed load" in amends[1]["detail"]


def test_notes_are_validated_and_only_the_latest_version_can_be_amended(db):
    jane = add_jane(db)
    with pytest.raises(PatientDBError, match="Note type"):
        db.add_note(jane, "Gossip", "t", "b")
    with pytest.raises(PatientDBError, match="title and some text"):
        db.add_note(jane, "Assessment", " ", "b")
    note = db.add_note(jane, "Assessment", "t", "b")
    with pytest.raises(PatientDBError, match="why"):
        db.amend_note(note, "b2", reason=" ")
    db.amend_note(note, "b2", reason="typo")
    with pytest.raises(PatientDBError, match="already been amended"):
        db.amend_note(note, "b3", reason="again")


def test_notes_are_exported_and_deleted_with_the_patient(db):
    jane = add_jane(db)
    db.add_note(jane, "Counselling session", "Session 1", "Discussed sleep")
    assert db.export_patient(jane)["clinical_notes"][0]["title"] == "Session 1"
    db.delete_patient(jane)
    assert db.records("clinical_notes", jane) == []


def test_a_user_handle_made_during_a_batch_stays_inside_it(db):
    """Found by the Gemini PR audit: such a handle committed part of the batch on its own."""
    with pytest.raises(RuntimeError):
        with db.batch():
            add_jane(db)
            db.as_user("dr-bo", "doctor").add_patient("Omar", "Example", "2001-12-01", "Male", is_synthetic=True)
            raise RuntimeError("import failed half way")
    assert db.list_patients() == []  # nothing committed, including the handle's write
