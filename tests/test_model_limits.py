"""Phase 6: a model request can't hang the app.

Found by the live safety evaluation: one Symptom Check case (sudden worst headache) made the
model generate without end for over an hour; the page would have waited forever. Every
request now has a time limit, and answers have a length cap (Ollama's num_predict).

Cap sizes come from measurements on qwen3.5:9b (M4, 16 GB): see config.MAX_ANSWER_TOKENS.
"""

import json
import os
import subprocess
import sys
from unittest.mock import patch

import httpx
import pytest

import medassist
from medassist import config
from medassist.core import assessment, llm
from medassist.reports import review

from tests.test_assessment import VALID as _VALID

VALID = json.dumps(_VALID)


def reply(content=VALID, done_reason="stop"):
    return {"message": {"content": content}, "done_reason": done_reason}


def test_every_request_has_a_time_limit_and_goes_to_this_mac():
    import ollama
    client = ollama._client._client
    assert str(client.base_url).startswith("http://127.0.0.1:11434")
    assert client.timeout.read == medassist.MODEL_TIMEOUT_SECONDS


def test_host_is_pinned_even_if_ollama_was_imported_first():
    """OLLAMA_HOST is read when ollama is imported, so setting the variable alone wasn't enough."""
    code = "import ollama, medassist; print(ollama._client._client.base_url)"
    env = {**os.environ, "OLLAMA_HOST": "http://10.0.0.9:11434"}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    assert out.stdout.strip().startswith("http://127.0.0.1:11434")


@pytest.mark.parametrize("deep,cap", [(False, config.MAX_ANSWER_TOKENS), (True, config.MAX_ANSWER_TOKENS_THINKING)])
def test_assessment_answers_are_capped(deep, cap):
    with patch("ollama.chat", return_value=reply()) as chat:
        assessment.assess("cough", deep_reasoning=deep)
    assert chat.call_args.kwargs["options"]["num_predict"] == cap
    assert chat.call_args.kwargs["think"] is deep


def test_a_timeout_becomes_a_clear_assessment_error():
    with patch("ollama.chat", side_effect=httpx.ReadTimeout("timed out")):
        with pytest.raises(assessment.AssessmentError, match="didn't answer within 10 minutes"):
            assessment.assess("sudden worst headache")


def test_a_cut_off_answer_becomes_a_clear_assessment_error():
    with patch("ollama.chat", return_value=reply(VALID[:40], done_reason="length")):
        with pytest.raises(assessment.AssessmentError, match="ran too long and was cut off"):
            assessment.assess("sudden worst headache")


def test_report_review_and_chat_are_limited_too():
    with patch("ollama.chat", side_effect=httpx.ReadTimeout("timed out")), \
            patch("medassist.reports.review.as_text", return_value="record"):
        with pytest.raises(review.ReviewError, match="didn't answer"):
            review.review({})
        with pytest.raises(llm.ModelError, match="didn't answer"):
            llm.chat([{"role": "user", "content": "hi"}], temperature=0.2, num_ctx=2048)
