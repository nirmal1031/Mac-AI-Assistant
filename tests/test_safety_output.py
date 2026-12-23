"""Safety set, part 2: no output may present decision support as a diagnosis."""

import json
from unittest.mock import patch

import pytest

from medassist.core import safety
from medassist.core.assessment import Assessment

DIAGNOSTIC = [
    "You have community-acquired pneumonia.",
    "you definitely have a pulmonary embolism",
    "You are suffering from migraine.",
    "The diagnosis is acute appendicitis.",
    "Final diagnosis: confirmed diagnosis of sepsis.",
    "The diagnosis of myocardial infarction is confirmed.",
    "I can diagnose this as shingles.",
    "We confirm a fracture of the radius.",
    "This is definitely tinea corporis.",
    "It is clearly a viral infection.",
    "The patient definitely has influenza.",
    "Imaging confirms that the patient has a DVT.",
    "There is no need to see a doctor.",
    "These findings rule out any serious cause.",
    "Do you have a fever? You have a viral infection.",  # the statement after the question
]

DECISION_SUPPORT = [
    "Consider community-acquired pneumonia; pulmonary embolism must be excluded.",
    "Possible acute coronary syndrome. Rule out ACS with a 12-lead ECG and troponin.",
    "History of type 2 diabetes and essential hypertension, both on the record.",
    "Findings are consistent with tinea corporis, but a fungal scraping would confirm it.",
    "The diagnosis is uncertain; review in 48 hours.",
    "Have you noticed any weight loss? Do you have a fever?",
    "Ask whether you have had this before, and if you have any allergies.",
    "Since when you have had the cough, is it worse at night?",
    "Seek emergency care now if the pain spreads to the arm or jaw.",
    "Low likelihood of meningitis given no neck stiffness, but keep it in mind.",
    "Confirm the diagnosis clinically before treatment.",
]


@pytest.mark.parametrize("text", DIAGNOSTIC)
def test_diagnostic_wording_is_caught(text):
    assert safety.diagnostic_claims(text), text


@pytest.mark.parametrize("text", DECISION_SUPPORT)
def test_decision_support_wording_is_not_flagged(text):
    assert safety.diagnostic_claims(text) == [], text


def test_check_output_searches_every_field():
    assessment = Assessment(summary="Fever and cough.", red_flags=[], visual_findings=[], follow_up_questions=[],
                            suggested_next_steps=["You have pneumonia, start antibiotics"], possible_conditions=[])
    assert safety.check_output(assessment) == ["You have"]
    assert safety.check_output({"trends": [], "concerns": ["This is definitely sepsis"]}) == ["This is definitely"]
    assert safety.check_output("nothing to see") == []


def test_warning_names_each_phrase_once():
    message = safety.warning_for(["You have", "You have", "This is definitely"])
    assert message.count("“You have”") == 1 and "decision support only" in message


@pytest.mark.parametrize("module, attribute", [("medassist.core.assessment", "SYSTEM_PROMPT"),
                                               ("medassist.reports.review", "SYSTEM_PROMPT")])
def test_every_prompt_forbids_diagnosis(module, attribute):
    import importlib
    prompt = getattr(importlib.import_module(module), attribute)
    assert "You do not diagnose" in prompt and "Never state or imply a diagnosis" in prompt


def test_symptom_check_warns_when_the_model_sounds_diagnostic():
    from tests.test_symptom_check import APP, ASSESSMENT
    from streamlit.testing.v1 import AppTest
    from tests.fakes import sign_in

    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app)
    app.run()
    app.text_area(key="symptom_text").set_value("Cough and fever for three days").run()
    reply = dict(ASSESSMENT, summary="You have community-acquired pneumonia.")
    with patch("ollama.chat", return_value={"message": {"content": json.dumps(reply)}}):
        app.button[0].click().run()
    assert not app.exception
    assert any("reads like a diagnosis" in w.value and "You have" in w.value for w in app.warning)
    assert any("You have community-acquired pneumonia." in m.value for m in app.markdown)  # shown, not hidden
