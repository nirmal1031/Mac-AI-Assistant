import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from medassist.core import assessment

VALID = {
    "summary": "Productive cough with fever and pleuritic pain.",
    "possible_conditions": [
        {"name": "Community-acquired pneumonia", "likelihood": "high",
         "supporting_findings": ["fever", "productive cough"], "findings_against": [], "sources": []},
    ],
    "red_flags": [],
    "visual_findings": [],
    "follow_up_questions": ["Oxygen saturation?"],
    "suggested_next_steps": ["Chest X-ray"],
}


def reply(content):
    return {"message": {"content": content}}


def test_assess_parses_structured_reply_and_sends_schema():
    with patch("ollama.chat", return_value=reply(json.dumps(VALID))) as chat:
        result = assessment.assess("cough and fever", age=45, sex="Female", duration="3 days")

    assert result.possible_conditions[0].name == "Community-acquired pneumonia"
    kwargs = chat.call_args.kwargs
    assert kwargs["format"] == assessment.Assessment.model_json_schema()
    system, user = kwargs["messages"]
    assert system["role"] == "system" and "do not diagnose" in system["content"]
    assert user["content"] == "Age: 45\nSex: Female\nDuration: 3 days\nPresentation: cough and fever"
    assert "images" not in user
    assert kwargs["think"] is False


def test_deep_reasoning_turns_on_thinking():
    with patch("ollama.chat", return_value=reply(json.dumps(VALID))) as chat:
        assessment.assess("cough", deep_reasoning=True)
    assert chat.call_args.kwargs["think"] is True


def test_images_are_attached_and_go_to_the_chosen_model():
    with patch("ollama.chat", return_value=reply(json.dumps(VALID))) as chat, \
         patch("medassist.core.models.chat_model", return_value="vision-model"):
        assessment.assess("rash", images=[b"img-bytes"])

    kwargs = chat.call_args.kwargs
    assert kwargs["model"] == "vision-model"
    assert kwargs["messages"][1]["images"] == [b"img-bytes"]


@pytest.mark.parametrize("content", ["not json", json.dumps({"summary": "x", "possible_conditions": [
    {"name": "y", "likelihood": "certain"}]})])
def test_malformed_reply_raises_assessment_error(content):
    with patch("ollama.chat", return_value=reply(content)):
        with pytest.raises(assessment.AssessmentError):
            assessment.assess("cough")


def test_build_findings_skips_missing_context():
    assert assessment.build_findings("  headache ") == "Presentation: headache"


@pytest.mark.parametrize("capabilities,expected", [(["completion", "vision"], True), (["completion"], False), (None, False)])
def test_supports_vision(capabilities, expected):
    with patch("ollama.show", return_value=SimpleNamespace(capabilities=capabilities)):
        assert assessment.supports_vision("m") is expected


def test_supports_vision_is_false_when_ollama_is_down():
    with patch("ollama.show", side_effect=ConnectionError):
        assert assessment.supports_vision("m") is False


def test_sources_are_numbered_in_the_prompt_and_bad_citations_dropped():
    from tests.fakes import doc
    sources = [doc("MED:1", "CAP antibiotics", "Amoxicillin first line."),
               doc("PAT:2", "Pneumonia test", "PCR device.", kind="patent", year=None)]
    reply_json = dict(VALID, possible_conditions=[dict(VALID["possible_conditions"][0], sources=[2, 1, 2, 7, 0])])
    with patch("ollama.chat", return_value=reply(json.dumps(reply_json))) as chat:
        result = assessment.assess("cough and fever", sources=sources)

    prompt = chat.call_args.kwargs["messages"][1]["content"]
    assert "[1] Article: CAP antibiotics, 2024. Amoxicillin first line." in prompt
    assert "[2] Patent: Pneumonia test. PCR device." in prompt
    assert result.possible_conditions[0].sources == [1, 2]  # 7 and 0 were never provided


def test_long_abstracts_are_trimmed_in_the_prompt():
    from tests.fakes import doc
    long_doc = doc("MED:1", "Long", "x" * 5000)
    assert len(assessment.format_sources([long_doc])) < 1300


def test_no_sources_means_no_literature_section():
    with patch("ollama.chat", return_value=reply(json.dumps(VALID))) as chat:
        assessment.assess("cough")
    assert "Literature" not in chat.call_args.kwargs["messages"][1]["content"]
