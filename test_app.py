"""Tests for the Streamlit UI in app.py, run headlessly with Streamlit's AppTest.

Ollama and the Pollinations image API are mocked, so these tests need neither
a running Ollama server nor network access.
"""

from io import BytesIO
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

OLLAMA_REPLY = {"message": {"content": "Hello from the model"}}


@pytest.fixture
def at():
    app = AppTest.from_file("app.py", default_timeout=30)
    app.run()
    assert not app.exception
    return app


def png_bytes():
    buf = BytesIO()
    Image.new("RGB", (4, 4), "red").save(buf, format="PNG")
    return buf.getvalue()


def test_app_loads_with_default_settings(at):
    assert at.title[0].value == "🤖 Local Personal AI Assistant"
    assert at.sidebar.slider[0].value == 0.7
    assert at.sidebar.select_slider[0].value == 8192


def test_text_chat_sends_slider_settings_to_ollama(at):
    at.sidebar.slider[0].set_value(0.3)
    at.sidebar.select_slider[0].set_value(4096)

    with patch("ollama.chat", return_value=OLLAMA_REPLY) as chat:
        at.chat_input[0].set_value("What is the capital of France?").run()

    assert not at.exception
    chat.assert_called_once()
    kwargs = chat.call_args.kwargs
    assert kwargs["model"] == "qwen3.5:9b"
    assert kwargs["options"] == {"temperature": 0.3, "num_ctx": 4096}
    assert kwargs["messages"] == [{"role": "user", "content": "What is the capital of France?"}]
    assert at.session_state["messages"][-1] == {
        "role": "assistant", "content": "Hello from the model", "type": "text",
    }


def test_ollama_error_is_shown_not_raised(at):
    with patch("ollama.chat", side_effect=ConnectionError("refused")):
        at.chat_input[0].set_value("hi").run()

    assert not at.exception
    assert "Error communicating with Ollama" in at.error[0].value


def test_image_request_uses_image_api_not_ollama(at):
    response = MagicMock(status_code=200, content=png_bytes())
    with patch("requests.get", return_value=response) as get, patch("ollama.chat") as chat:
        at.chat_input[0].set_value("draw a cyberpunk city").run()

    assert not at.exception
    chat.assert_not_called()
    assert "image.pollinations.ai" in get.call_args.args[0]
    assert at.session_state["messages"][-1]["type"] == "image"


def test_images_are_excluded_from_ollama_history(at):
    response = MagicMock(status_code=200, content=png_bytes())
    with patch("requests.get", return_value=response):
        at.chat_input[0].set_value("draw a cat").run()

    with patch("ollama.chat", return_value=OLLAMA_REPLY) as chat:
        at.chat_input[0].set_value("thanks").run()

    roles_and_text = [(m["role"], m["content"]) for m in chat.call_args.kwargs["messages"]]
    assert roles_and_text == [("user", "draw a cat"), ("user", "thanks")]


def test_clear_chat_memory_empties_history(at):
    with patch("ollama.chat", return_value=OLLAMA_REPLY):
        at.chat_input[0].set_value("hi").run()
    assert at.session_state["messages"]

    at.sidebar.button[0].click().run()
    assert at.session_state["messages"] == []
