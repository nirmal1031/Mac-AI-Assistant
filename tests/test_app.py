"""UI tests: drive the Streamlit app headlessly with AppTest, with Ollama mocked."""

from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest
from tests.fakes import sign_in

APP = str(Path(__file__).resolve().parents[1] / "app.py")
OLLAMA_REPLY = {"message": {"content": "Hello from the model"}}

PLACEHOLDER_PAGES = {
    "reports": "Phase 5",
    "dashboard": "Phase 5",
}


def open_app():
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app)
    app.run()
    assert not app.exception
    return app


@pytest.fixture
def at():
    """The Assistant chat page."""
    app = open_app()
    app.switch_page("medassist/ui/pages/assistant.py").run()
    assert not app.exception
    return app


def test_symptom_check_is_the_default_page():
    app = open_app()
    assert app.title[0].value == "🩺 Symptom Check"


def test_assistant_page_defaults(at):
    assert at.title[0].value == "🩺 Medical AI Assistant"
    assert at.sidebar.slider[0].value == 0.7
    assert at.sidebar.select_slider[0].value == 8192


@pytest.mark.parametrize("page,phase", PLACEHOLDER_PAGES.items())
def test_placeholder_pages_load(page, phase):
    app = open_app()
    app.switch_page(f"medassist/ui/pages/{page}.py").run()
    assert not app.exception
    assert phase in app.info[0].value


def test_chat_sends_history_and_slider_settings_to_ollama(at):
    at.sidebar.slider[0].set_value(0.3)
    at.sidebar.select_slider[0].set_value(4096)

    with patch("ollama.chat", return_value=OLLAMA_REPLY) as chat:
        at.chat_input[0].set_value("What causes a fever?").run()

    assert not at.exception
    kwargs = chat.call_args.kwargs
    assert kwargs["model"] == "qwen3.5:9b"
    assert kwargs["options"] == {"temperature": 0.3, "num_ctx": 4096}
    assert kwargs["messages"] == [{"role": "user", "content": "What causes a fever?"}]
    assert at.session_state["messages"][-1] == {"role": "assistant", "content": "Hello from the model"}


def test_image_keywords_stay_on_device(at):
    """'Draw' requests used to go to an external image API; now everything goes to local Ollama."""
    with patch("ollama.chat", return_value=OLLAMA_REPLY) as chat:
        at.chat_input[0].set_value("draw a diagram of the heart").run()

    assert not at.exception
    chat.assert_called_once()


def test_ollama_error_is_shown_and_not_saved(at):
    with patch("ollama.chat", side_effect=ConnectionError("refused")):
        at.chat_input[0].set_value("hi").run()

    assert not at.exception
    assert "Error communicating with Ollama" in at.error[0].value
    assert [m["role"] for m in at.session_state["messages"]] == ["user"]


def test_clear_chat_memory_empties_history(at):
    with patch("ollama.chat", return_value=OLLAMA_REPLY):
        at.chat_input[0].set_value("hi").run()
    assert at.session_state["messages"]

    next(b for b in at.sidebar.button if b.label == "Clear Chat Memory").click().run()
    assert at.session_state["messages"] == []
