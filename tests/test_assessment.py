import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from medassist.core import assessment

VALID = {
    "summary": "Productive cough with fever and pleuritic pain.",
    "possible_conditions": [
        {"name": "Community-acquired pneumonia", "likelihood": "high",
         "supporting_findings": ["fever", "productive cough"], "findings_against": []},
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


def test_images_are_attached_and_use_vision_model():
    with patch("ollama.chat", return_value=reply(json.dumps(VALID))) as chat, \
         patch.object(assessment.config, "VISION_MODEL", "vision-model"):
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
