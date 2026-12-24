"""UI tests for the Symptom Check page, with Ollama mocked."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from medassist import config
from tests.fakes import sign_in

APP = str(Path(__file__).resolve().parents[1] / "app.py")

ASSESSMENT = {
    "summary": "Acute chest pain in a middle-aged man.",
    "possible_conditions": [
        {"name": "Acute coronary syndrome", "likelihood": "high",
         "supporting_findings": ["exertional chest pain"], "findings_against": [], "sources": []},
        {"name": "Musculoskeletal chest pain", "likelihood": "low",
         "supporting_findings": [], "findings_against": ["no chest wall tenderness"], "sources": []},
    ],
    "red_flags": ["Chest pain with sweating"],
    "visual_findings": [],
    "follow_up_questions": ["Is the pain worse on exertion?"],
    "suggested_next_steps": ["12-lead ECG", "Troponin"],
}


@pytest.fixture
def page():
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app)
    app.run()
    assert not app.exception
    return app


def analyze(page, text, ollama_reply=None, ollama_error=None):
    page.text_area(key="symptom_text").set_value(text).run()
    kwargs = {"side_effect": ollama_error} if ollama_error else {
        "return_value": {"message": {"content": json.dumps(ollama_reply or ASSESSMENT)}}}
    with patch("ollama.chat", **kwargs) as chat:
        page.button[0].click().run()
    assert not page.exception
    return chat


def all_text(elements):
    return " ".join(e.value for e in elements)


def test_analyze_is_disabled_without_symptoms(page):
    assert page.button[0].disabled


def test_assessment_is_rendered(page):
    chat = analyze(page, "Chest pain on exertion with sweating, 55-year-old man")

    chat.assert_called_once()
    assert "Acute chest pain" in all_text(page.markdown)
    labels = [e.label for e in page.expander]
    assert labels == ["🔴 High · Acute coronary syndrome", "🟢 Low · Musculoskeletal chest pain"]
    assert "12-lead ECG" in all_text(page.markdown)


def test_rule_red_flags_show_first_even_if_model_misses_them(page):
    calm = dict(ASSESSMENT, red_flags=[], possible_conditions=[])
    analyze(page, "Crushing chest pain for 20 minutes", ollama_reply=calm)

    assert "Chest pain: rule out a cardiac cause" in page.error[0].value


def test_red_flags_still_show_when_the_model_times_out(page):
    """Found by the Phase 6 live safety evaluation: one case made the model run for over an hour."""
    import httpx
    analyze(page, "Worst headache of his life, came on suddenly", ollama_error=httpx.ReadTimeout("timed out"))

    errors = all_text(page.error)
    assert "Possible stroke" in errors
    assert "didn't answer within 10 minutes, so it was stopped. Please try again." in errors
    assert "again.." not in errors


def test_red_flags_still_show_when_ollama_is_down(page):
    analyze(page, "sudden slurred speech", ollama_error=ConnectionError("refused"))

    errors = all_text(page.error)
    assert "Possible stroke" in errors
    assert "Error communicating with Ollama" in errors


def test_malformed_model_reply_shows_retry_message(page):
    page.text_area(key="symptom_text").set_value("mild cough").run()
    with patch("ollama.chat", return_value={"message": {"content": "not json"}}):
        page.button[0].click().run()

    assert not page.exception
    assert "unexpected format" in page.error[0].value


def test_deeper_reasoning_toggle_reaches_the_model(page):
    page.toggle[0].set_value(True).run()
    chat = analyze(page, "productive cough")
    assert chat.call_args.kwargs["think"] is True


def test_patient_context_is_sent_to_the_model(page):
    page.number_input[0].set_value(45)
    page.selectbox[0].set_value("Female")
    page.text_input[0].set_value("2 days")
    chat = analyze(page, "productive cough")

    user_message = chat.call_args.kwargs["messages"][1]["content"]
    assert user_message == "Age: 45\nSex: Female\nDuration: 2 days\nPresentation: productive cough"


def test_library_evidence_is_given_to_the_model_and_listed():
    from medassist import config
    from medassist.rag.library import Library
    from tests.fakes import doc, fake_embed

    lib = Library(config.LIBRARY_PATH, embed=fake_embed)
    lib.add([doc("MED:1", "Chest pain on exertion and acute coronary syndrome", "Exertional chest pain with sweating."),
             doc("MED:2", "Ringworm in children", "Tinea capitis treatment.")], "t")
    lib.close()

    cited = dict(ASSESSMENT, possible_conditions=[dict(ASSESSMENT["possible_conditions"][0], sources=[1])])
    with patch("medassist.rag.embeddings.embed", side_effect=fake_embed), patch.object(config, "MIN_SIMILARITY", 0.2):
        app = AppTest.from_file(APP, default_timeout=30)
        sign_in(app)
        app.run()
        chat = analyze(app, "Chest pain on exertion with sweating", ollama_reply=cited)

    prompt = chat.call_args.kwargs["messages"][1]["content"]
    assert "[1] Article: Chest pain on exertion and acute coronary syndrome" in prompt
    assert "Ringworm" not in prompt
    listing = all_text(app.markdown)
    assert "Chest pain on exertion and acute coronary syndrome" in listing and "· cited" in listing


def test_empty_library_suggests_adding_literature(page):
    analyze(page, "productive cough")
    assert any("Literature page" in c.value for c in page.caption)


def test_assessment_can_be_saved_to_a_patients_record(page):
    from medassist.patients import keystore
    from medassist.patients.db import PatientDB

    db = PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())
    jane = db.add_patient("Jane", "Synthetic", "1980-05-17", "Female", is_synthetic=True)
    page.number_input[0].set_value(45)
    analyze(page, "Crushing chest pain and sweating")
    page.selectbox(key="save_patient").set_value(jane).run()
    page.button(key="save_assessment").click().run()
    assert not page.exception

    saved = db.records("assessments", jane)
    assert len(saved) == 1 and "Crushing chest pain" in saved[0]["presentation"] and "age: 45" in saved[0]["presentation"]
    stored = json.loads(saved[0]["result_json"])
    assert any(flag.startswith("Chest pain") for flag in stored["rule_flags"])
    assert stored["assessment"]["summary"] == ASSESSMENT["summary"]
    assert any("Saved to Jane Synthetic" in s.value for s in page.success)


def test_allied_health_workers_can_save_assessments():
    """A physiotherapist saves a Symptom Check to the record, like doctors and nurses."""
    from medassist.patients import keystore
    from medassist.patients.db import PatientDB

    db = PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())
    jane = db.add_patient("Jane", "Synthetic", "1980-05-17", "Female", is_synthetic=True)
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app, "allied", username="physio-sam")
    app.run()
    analyze(app, "Knee pain after a fall, swelling, can still walk")
    app.selectbox(key="save_patient").set_value(jane).run()
    app.button(key="save_assessment").click().run()
    assert not app.exception
    assert db.records("assessments", jane)[0]["created_by"] == "physio-sam"
