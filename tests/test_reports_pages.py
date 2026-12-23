"""UI tests for the Reports and Dashboard pages, signed in, with the local model faked."""

import json
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from medassist import config
from medassist.patients import keystore, synthea
from medassist.patients.db import PatientDB
from tests.fakes import sign_in
from tests.test_synthea import FIXTURE

APP = str(Path(__file__).resolve().parents[1] / "app.py")
REPORTS = "medassist/ui/pages/reports.py"
DASHBOARD = "medassist/ui/pages/dashboard.py"
REVIEW = {"summary": "Stable.", "trends": ["Heart rate fell by 4"], "concerns": ["Check BP"],
          "suggested_follow_up": ["Review in 3 months"], "rehabilitation_and_exercise": ["Brisk walking 30 min"]}


def database():
    return PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())


def seed():
    db = database()
    synthea.import_csv(db, FIXTURE)
    return db.list_patients()[0]["id"]


def open_page(page, role="doctor"):
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app, role)
    app.run()
    app.switch_page(page).run()
    assert not app.exception
    return app


def build(app, patient_id, with_review=False, reply=None):
    app.selectbox(key="report_patient").set_value(patient_id).run()
    if with_review:
        app.toggle(key="report_ai").set_value(True).run()
    with patch("ollama.chat", return_value={"message": {"content": json.dumps(reply or REVIEW)}}) as chat:
        app.button(key="build_report").click().run()
    assert not app.exception
    return chat


def test_build_and_save_a_report():
    pid = seed()
    app = open_page(REPORTS)
    chat = build(app, pid)
    assert not chat.called  # no AI review unless asked for
    assert any(s.value.startswith("Health report:") for s in app.subheader)
    assert app.get("download_button")
    app.button(key="save_report").click().run()
    assert not app.exception
    saved = database().records("reports", pid)
    assert len(saved) == 1 and saved[0]["created_by"] == "test-doctor"
    assert any(s.value == "Saved reports" for s in app.subheader)


def test_ai_review_and_draft_exercise_note():
    pid = seed()
    app = open_page(REPORTS, role="allied")
    chat = build(app, pid, with_review=True)
    assert chat.called
    assert "Brisk walking 30 min" in " ".join(m.value for m in app.markdown)
    app.button(key="save_exercise_note").click().run()
    assert not app.exception
    note = database().notes(pid)[0]
    assert note["kind"] == "Treatment / exercise plan" and "Draft from AI review" in note["title"]
    assert note["created_by"] == "test-allied" and "Brisk walking 30 min" in note["body"]


def test_report_still_builds_when_the_model_is_down():
    pid = seed()
    app = open_page(REPORTS)
    app.selectbox(key="report_patient").set_value(pid).run()
    app.toggle(key="report_ai").set_value(True).run()
    with patch("ollama.chat", side_effect=ConnectionError("Ollama not running")):
        app.button(key="build_report").click().run()
    assert not app.exception
    assert any("isn't available" in w.value for w in app.warning)
    assert any(s.value.startswith("Health report:") for s in app.subheader)


def test_reports_start_from_the_patient_open_on_the_patients_page():
    pid = seed()
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app, "nurse")
    app.session_state["patient_choice"] = pid
    app.run()
    app.switch_page(REPORTS).run()
    assert app.selectbox(key="report_patient").value == pid


def test_dashboard_shows_the_cohort_and_audits_once():
    seed()
    app = open_page(DASHBOARD)
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["Patients"] == "3"
    app.run()
    views = [e for e in database().audit_log() if e["entity"] == "dashboard"]
    assert len(views) == 1 and views[0]["user"] == "test-doctor"


def test_dashboard_filters():
    seed()
    app = open_page(DASHBOARD)
    sexes = app.multiselect(key="dash_sex")
    target = sexes.options[0]
    sexes.set_value([target]).run()
    assert not app.exception
    expected = sum(1 for p in database().list_patients() if p["sex"] == target)
    assert {m.label: m.value for m in app.metric}["Patients"] == str(expected)


def test_only_doctors_can_download_the_cohort_table():
    seed()
    assert any(b.key == "dash_csv" for b in open_page(DASHBOARD, "doctor").get("download_button"))
    assert not any(b.key == "dash_csv" for b in open_page(DASHBOARD, "nurse").get("download_button"))


def test_empty_dashboard_and_reports():
    assert "No patients yet" in open_page(DASHBOARD).info[0].value
    assert "No patients yet" in open_page(REPORTS).info[0].value
