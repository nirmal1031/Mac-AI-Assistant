"""UI tests for the Patients page, against a real encrypted database in a temp folder."""

import json
from datetime import date
from pathlib import Path

from streamlit.testing.v1 import AppTest

from medassist import config
from medassist.patients import keystore
from medassist.patients.db import PatientDB
from tests.fakes import sign_in

APP = str(Path(__file__).resolve().parents[1] / "app.py")
PAGE = "medassist/ui/pages/patients.py"
FIXTURE = str(Path(__file__).parent / "fixtures" / "synthea")


def database():
    return PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())


def seed():
    db = database()
    jane = db.add_patient("Jane", "Synthetic", "1980-05-17", "Female", is_synthetic=True)
    db.add_observation(jane, "Heart rate", 88, "/min", recorded_at="2026-01-01T09:00:00Z")
    db.add_observation(jane, "Heart rate", 96, "/min", recorded_at="2026-01-02T09:00:00Z")
    db.add_condition(jane, "Hypertension", "2020-03-01")
    db.close()
    return jane


def open_page():
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app)
    app.run()
    app.switch_page(PAGE).run()
    assert not app.exception
    return app


def choose(app, patient_id):
    app.selectbox(key="patient_choice").set_value(patient_id).run()
    assert not app.exception


def texts(app):
    return " ".join(str(e.value) for kind in ("markdown", "caption", "info", "subheader", "metric")
                    for e in getattr(app, kind))


def test_empty_database_explains_what_to_do():
    app = open_page()
    assert "No patients yet" in texts(app)
    assert config.PATIENTS_PATH.exists()  # created, encrypted, on first visit


def test_import_synthea_patients_from_the_page():
    app = open_page()
    app.text_input(key="synthea_folder").set_value(FIXTURE).run()
    app.button(key="synthea_import").click().run()
    assert not app.exception
    assert len(database().list_patients()) == 3
    assert "every record here is synthetic" in texts(app)


def test_patient_record_overview_and_chart():
    jane = seed()
    app = open_page()
    choose(app, jane)
    assert "Jane Synthetic" in texts(app)
    assert "Hypertension" in texts(app)
    assert any(m.label == "Active conditions" and m.value == "1" for m in app.metric)
    assert app.get("arrow_vega_lite_chart") or app.get("vega_lite_chart")  # the vitals line chart


def test_opening_a_record_is_audited_once_per_session():
    jane = seed()
    app = open_page()
    choose(app, jane)
    app.run()
    app.run()
    views = [e for e in database().audit_log(jane) if e["action"] == "view"]
    assert len(views) == 1 and views[0]["user"] == "test-doctor"  # the signed-in user, by name


def test_add_a_symptom_and_a_measurement():
    jane = seed()
    app = open_page()
    choose(app, jane)
    app.text_area[0].set_value("Headache since this morning")
    next(b for b in app.button if b.label == "Add symptom").click().run()
    assert not app.exception
    assert database().records("symptoms", jane)[0]["description"] == "Headache since this morning"

    form_number = next(n for n in app.number_input if n.label == "Value")
    form_number.set_value(37.9)
    next(s for s in app.selectbox if s.label == "Measurement").set_value("Body temperature")
    next(b for b in app.button if b.label == "Add measurement").click().run()
    assert not app.exception
    temps = [o for o in database().records("observations", jane) if o["name"] == "Body temperature"]
    assert temps[0]["value"] == 37.9 and temps[0]["unit"] == "Cel"


def test_add_a_patient_opens_their_record():
    app = open_page()
    inputs = {t.label: t for t in app.text_input}
    inputs["First name"].set_value("Ada")
    inputs["Last name"].set_value("Test")
    next(d for d in app.date_input if d.label == "Date of birth").set_value(date(1990, 2, 3))
    next(b for b in app.button if b.label == "Add patient").click().run()
    assert not app.exception
    added = database().list_patients()
    assert [(p["first_name"], p["birth_date"], p["is_synthetic"]) for p in added] == [("Ada", "1990-02-03", 1)]
    assert app.selectbox(key="patient_choice").value == added[0]["id"]


def test_export_is_only_prepared_when_asked_and_is_audited():
    jane = seed()
    app = open_page()
    choose(app, jane)
    assert not [e for e in database().audit_log(jane) if e["action"] == "export"]
    app.button(key="prepare_export").click().run()
    assert not app.exception
    assert [e for e in database().audit_log(jane) if e["action"] == "export"]


def test_delete_needs_confirmation():
    jane = seed()
    app = open_page()
    choose(app, jane)
    assert app.button(key="delete_patient").disabled
    app.checkbox(key="confirm_delete").check().run()
    app.button(key="delete_patient").click().run()
    assert not app.exception
    assert database().get_patient(jane) is None
    assert database().audit_log(jane)[0]["action"] == "delete"


def test_saved_assessments_are_shown():
    jane = seed()
    db = database()
    db.save_assessment(jane, "Cough and fever", {"rule_flags": [], "assessment": {
        "summary": "Likely a chest infection", "red_flags": [],
        "possible_conditions": [{"name": "Community-acquired pneumonia", "likelihood": "moderate"}]}}, model="m")
    app = open_page()
    choose(app, jane)
    assert "Community-acquired pneumonia" in texts(app)
    assert json.loads(db.records("assessments", jane)[0]["result_json"])["assessment"]["summary"]


def test_a_locked_keychain_is_explained_not_a_crash(monkeypatch):
    import keyring
    from keyring.errors import KeyringLocked

    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app)  # the account exists; then the Keychain locks before the app opens the database

    def locked(service, account):
        raise KeyringLocked("locked")

    monkeypatch.setattr(keyring, "get_password", locked)
    app.run()
    assert not app.exception
    assert any("Unlock it" in e.value for e in app.error)


def test_a_physiotherapist_adds_and_amends_a_note():
    jane = seed()
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app, "allied", username="physio-sam")
    app.run()
    app.switch_page(PAGE).run()
    choose(app, jane)
    assert not [b for b in app.button if b.label == "Prepare export (JSON)"]  # doctors only
    app.selectbox(key="note_kind").set_value("Treatment / exercise plan")
    next(t for t in app.text_input if t.label == "Title").set_value("Home exercises")
    next(t for t in app.text_area if t.label == "Note").set_value("Quad sets 3x10 daily")
    # (AppTest can't set an initially empty date_input: it stores a tuple, so the follow-up
    # date is added through the database below.)
    next(b for b in app.button if b.label == "Save note").click().run()
    assert not app.exception
    note = database().notes(jane)[0]
    assert (note["created_by"], note["author_role"], note["kind"]) == ("physio-sam", "allied",
                                                                       "Treatment / exercise plan")

    app.text_area(key=f"amend_body_{note['id']}").set_value("Quad sets 3x15 daily")
    app.text_input(key=f"amend_reason_{note['id']}").set_value("progressed load")
    next(b for b in app.button if b.label == "Amend note").click().run()
    assert not app.exception
    current = database().notes(jane)[0]
    assert current["body"] == "Quad sets 3x15 daily" and current["history"][0]["body"] == "Quad sets 3x10 daily"

    database().as_user("physio-sam", "allied").add_note(jane, "Follow-up", "Review", "Check progress",
                                                        follow_up="2099-02-01")
    app.run()
    assert any(m.label == "Next follow-up" and m.value == "2099-02-01" for m in app.metric)
    assert "Upcoming follow-ups" in texts(app)
