"""Medicines to consider after a Symptom Check: no doses ever shown, prescribers only, model faked."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from medassist import config
from medassist.auth.roles import can
from medassist.core import llm, medicines
from medassist.core.assessment import PossibleCondition
from tests.fakes import sign_in
from tests.test_symptom_check import ASSESSMENT

APP = str(Path(__file__).resolve().parents[1] / "app.py")

CONDITIONS = [PossibleCondition(**c) for c in ASSESSMENT["possible_conditions"]]
REPLY = {
    "conditions": [
        {"condition": "Acute coronary syndrome", "medicines": [
            {"name": "Aspirin 300 mg", "role": "first-line", "purpose": "Antiplatelet, given early",
             "cautions": ["Active bleeding", "Aspirin allergy"]},
            {"name": "Glyceryl trinitrate", "role": "symptom relief", "purpose": "Relieves ischaemic pain",
             "cautions": ["Avoid with PDE-5 inhibitors"]}],
         "note": "Emergency: treat in hospital under the ACS pathway."},
        {"condition": "Musculoskeletal chest pain", "medicines": [
            {"name": "Paracetamol", "role": "first-line", "purpose": "Pain relief, 1 g every 6 hours", "cautions": []},
            {"name": "Ibuprofen", "role": "alternative", "purpose": "Anti-inflammatory pain relief",
             "cautions": ["Kidney disease", "Peptic ulcer"]}],
         "note": ""},
    ],
    "general_cautions": ["Ask about allergies before any option"],
}


def reply(content=REPLY):
    return {"message": {"content": json.dumps(content)}, "done_reason": "stop"}


# --- No doses -------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("Amoxicillin 500 mg three times a day for 5 days", "Amoxicillin"),
    ("Paracetamol (1 g every 6 hours)", "Paracetamol"),
    ("Ibuprofen 400mg tds", "Ibuprofen"),
    ("Ceftriaxone 50-80 mg/kg/day IV", "Ceftriaxone IV"),
    ("Salbutamol 2.5 mg nebulised q4h", "Salbutamol nebulised"),
    ("Use 0.1% hydrocortisone cream twice daily", "Use hydrocortisone cream"),
    ("Insulin 10 units at night", "Insulin at night"),
    ("Vitamin B12 1000 micrograms", "Vitamin B12"),
    ("Prednisolone 40 mg once daily for 5 days", "Prednisolone"),
])
def test_doses_strengths_frequencies_and_durations_are_removed(text, expected):
    assert medicines.strip_doses(text) == (expected, True)


@pytest.mark.parametrize("text", ["Omega 3 fatty acids", "Vitamin B12", "Gram-negative cover",
                                  "Check eGFR; avoid if CrCl < 30", "Relieves pain and fever", "GLP-1 agonist"])
def test_text_without_doses_is_left_alone(text):
    assert medicines.strip_doses(text) == (text, False)


# --- Asking the model ---------------------------------------------------------------
def test_suggest_sends_the_conditions_and_returns_them_in_order_without_doses():
    with patch("ollama.chat", return_value=reply()) as chat:
        result = medicines.suggest("Age: 54\nSex: Male\nPresentation: chest pain", CONDITIONS)
    sent = chat.call_args.kwargs
    assert sent["think"] is False and sent["format"]["title"] == "MedicineSuggestions"
    message = sent["messages"][1]["content"]
    assert "Presentation: chest pain" in message
    assert "- Acute coronary syndrome (likelihood: high)" in message
    assert "Never give doses" in sent["messages"][0]["content"]

    acs, msk = result["conditions"]
    assert acs["condition"] == "Acute coronary syndrome" and acs["likelihood"] == "high"
    assert [m["name"] for m in acs["medicines"]] == ["Aspirin", "Glyceryl trinitrate"]  # "300 mg" removed
    assert acs["note"].startswith("Emergency")
    assert msk["medicines"][0]["purpose"] == "Pain relief"
    assert result["doses_removed"] is True
    assert result["general_cautions"] == ["Ask about allergies before any option"]
    assert result["model"] == config.MODEL
    assert "mg" not in json.dumps(result) and "every 6 hours" not in json.dumps(result)


def test_conditions_are_matched_by_name_and_missing_ones_say_so():
    content = {"conditions": [{"condition": "musculoskeletal chest pain!", "note": "", "medicines": [
        {"name": "Paracetamol", "role": "first-line", "purpose": "Pain relief", "cautions": []}]}],
        "general_cautions": []}
    with patch("ollama.chat", return_value=reply(content)):
        acs, msk = medicines.suggest("x", CONDITIONS)["conditions"]
    assert acs["medicines"] == [] and "No suggestions" in acs["note"]
    assert msk["medicines"][0]["name"] == "Paracetamol"


def test_a_rephrased_condition_name_is_matched_by_position():
    content = json.loads(json.dumps(REPLY))
    content["conditions"][0]["condition"] = "ACS (acute coronary syndrome)"
    with patch("ollama.chat", return_value=reply(content)):
        acs, _ = medicines.suggest("x", CONDITIONS)["conditions"]
    assert acs["medicines"][0]["name"] == "Aspirin"


def test_at_most_five_medicines_per_condition():
    content = {"conditions": [{"condition": "Acute coronary syndrome", "note": "", "medicines": [
        {"name": f"Drug {letter}", "role": "alternative", "purpose": "x", "cautions": []} for letter in "ABCDEFG"]}],
        "general_cautions": []}
    with patch("ollama.chat", return_value=reply(content)):
        acs, _ = medicines.suggest("x", CONDITIONS)["conditions"]
    assert len(acs["medicines"]) == 5


def test_errors_become_medicines_errors():
    with patch("ollama.chat", return_value={"message": {"content": "not json"}}):
        with pytest.raises(medicines.MedicinesError):
            medicines.suggest("x", CONDITIONS)
    with patch("medassist.core.llm.call_model", side_effect=llm.ModelError("cut off")):
        with pytest.raises(medicines.MedicinesError, match="cut off"):
            medicines.suggest("x", CONDITIONS)


def test_only_prescribers_get_suggestions():
    assert can("doctor", "suggest_medicines") and can("nurse", "suggest_medicines")
    assert not can("allied", "suggest_medicines") and not can("admin", "suggest_medicines")


# --- The Symptom Check page -----------------------------------------------------------
def analyzed(role):
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app, role)
    app.run()
    app.text_area(key="symptom_text").set_value("54-year-old man, crushing chest pain, sweating").run()
    with patch("ollama.chat", return_value={"message": {"content": json.dumps(ASSESSMENT)}}):
        [b for b in app.button if b.label == "Analyze"][0].click().run()
    assert not app.exception
    return app


def test_doctor_asks_for_medicines_and_sees_them_without_doses():
    app = analyzed("doctor")
    assert any(s.value == "💊 Medicines to consider" for s in app.subheader)
    with patch("ollama.chat", return_value=reply()) as chat:
        app.button(key="suggest_medicines").click().run()
    assert not app.exception and chat.called
    text = " ".join(m.value for m in app.markdown)
    assert "**Aspirin** · First-line — Antiplatelet, given early" in text
    assert "300 mg" not in text and "every 6 hours" not in text
    assert any("No doses are shown" in w.value for w in app.warning)
    assert any("dose details; they were removed" in c.value for c in app.caption)
    assert any("Emergency signs were found" in e.value for e in app.error)  # the chest pain flags
    assert any(e.label.startswith("If Acute coronary syndrome is confirmed") for e in app.expander)
    assert any("Emergency: treat in hospital" in i.value for i in app.info)


def test_medicines_are_saved_with_the_assessment():
    from medassist.patients import keystore
    from medassist.patients.db import PatientDB
    db = PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())
    pid = db.add_patient("Jane", "Testperson", "1970-01-01", "Female", is_synthetic=True)
    app = analyzed("doctor")
    with patch("ollama.chat", return_value=reply()):
        app.button(key="suggest_medicines").click().run()
    app.selectbox(key="save_patient").set_value(pid).run()
    app.button(key="save_assessment").click().run()
    assert not app.exception
    saved = json.loads(db.records("assessments", pid)[0]["result_json"])
    assert saved["medicines"]["conditions"][0]["medicines"][0]["name"] == "Aspirin"


def test_model_failure_is_shown_and_can_be_retried():
    app = analyzed("nurse")
    with patch("ollama.chat", side_effect=ConnectionError("refused")):
        app.button(key="suggest_medicines").click().run()
    assert not app.exception
    assert any("Error communicating with Ollama" in e.value for e in app.error)
    assert app.button(key="suggest_medicines")  # still offered


def test_allied_health_workers_dont_see_medicine_suggestions():
    app = analyzed("allied")
    assert not any(s.value == "💊 Medicines to consider" for s in app.subheader)
    assert not [b for b in app.button if b.key == "suggest_medicines"]


# --- Stated allergies (rule-based) -----------------------------------------------------
@pytest.mark.parametrize("findings, families", [
    ("Allergic to penicillin. Takes warfarin.", {"penicillins"}),
    ("penicillin-allergic", {"penicillins"}),
    ("anaphylaxis to amoxicillin in 2019", {"penicillins"}),
    ("Allergies: penicillin, sulfa. On metformin.", {"penicillins", "sulfonamides"}),
    ("Allergy: ibuprofen", {"NSAIDs"}),
    ("sulfa allergy, rash with codeine", {"sulfonamides", "opioids"}),
    ("reaction to morphine (vomiting)", {"opioids"}),
    ("NKDA", set()),
    ("No known drug allergies", set()),
    ("Allergies: none", set()),
    ("allergy to cats and pollen", set()),
    ("Takes penicillin V for prophylaxis", set()),   # taking a drug isn't an allergy to it
])
def test_stated_allergies_are_found_in_the_findings(findings, families):
    assert medicines.stated_allergies(findings) == families


@pytest.mark.parametrize("name, stop, caution", [
    ("Amoxicillin/clavulanate", True, False),
    ("Co-amoxiclav", True, False),
    ("Flucloxacillin", True, False),
    ("Ceftriaxone", False, True),       # cross-reaction: a caution, not a stop
    ("Doxycycline", False, False),
    ("Clarithromycin", False, False),
])
def test_medicines_matching_a_stated_allergy_are_marked(name, stop, caution):
    found_stop, found_caution = medicines.allergy_warnings("Allergic to penicillin.", name)
    assert bool(found_stop) is stop and bool(found_caution) is caution


def test_suggest_marks_allergy_conflicts_and_lists_them_last():
    content = {"conditions": [{"condition": "Acute coronary syndrome", "note": "", "medicines": [
        {"name": "Amoxicillin", "role": "first-line", "purpose": "x", "cautions": []},
        {"name": "Doxycycline", "role": "alternative", "purpose": "x", "cautions": []}]}], "general_cautions": []}
    with patch("ollama.chat", return_value=reply(content)):
        result = medicines.suggest("Presentation: cough. Allergic to penicillin.", CONDITIONS)
    acs = result["conditions"][0]
    assert [m["name"] for m in acs["medicines"]] == ["Doxycycline", "Amoxicillin"]
    assert acs["medicines"][1]["allergy"].startswith("Allergy or reaction to penicillins")
    assert result["allergies"] == ["penicillins"]


def test_page_marks_a_medicine_the_patient_is_allergic_to():
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app, "doctor")
    app.run()
    app.text_area(key="symptom_text").set_value("Chest pain on exertion. Allergic to aspirin.").run()
    with patch("ollama.chat", return_value={"message": {"content": json.dumps(ASSESSMENT)}}):
        [b for b in app.button if b.label == "Analyze"][0].click().run()
    with patch("ollama.chat", return_value=reply()):
        app.button(key="suggest_medicines").click().run()
    assert not app.exception
    errors = " ".join(e.value for e in app.error)
    assert "Allergies stated in the findings: NSAIDs" in errors
    # Streamlit shows a leading emoji as the box's icon, so the text starts with the name.
    assert "**Aspirin** · First-line" in errors and "**Ibuprofen** · Alternative" in errors  # both NSAIDs
