"""Choosing a larger local model: local only, checked, audited, and used by every model call."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from medassist import config
from medassist.auth.roles import can
from medassist.core import llm, models
from tests.fakes import sign_in

APP = str(Path(__file__).resolve().parents[1] / "app.py")
BIG = "bigmodel:70b"
SHOWN = {
    BIG: {"capabilities": ["completion", "tools"],
          "details": {"parameter_size": "70.6B", "quantization_level": "Q4_K_M"}},
    "seer:8b": {"capabilities": ["completion", "vision", "thinking"], "details": {"parameter_size": "8B"}},
    "nomic-embed-text:latest": {"capabilities": ["embedding"], "details": {}},
    "faraway:latest": {"capabilities": ["completion"], "remote_host": "https://ollama.com:443", "details": {}},
}


@pytest.fixture
def ollama_models():
    """Pretend Ollama has these models installed; nothing is sent anywhere."""
    def show(name):
        if name == config.MODEL:
            return {"capabilities": ["completion", "vision", "thinking"], "details": {"parameter_size": "9.7B"}}
        if name not in SHOWN:
            raise models.ModelChoiceError(f"{name} isn't installed in Ollama on this Mac.")
        return SHOWN[name]

    def info(name):
        shown = show(name)
        return {"capabilities": shown["capabilities"], "remote": bool(shown.get("remote_host")),
                "parameters": shown["details"].get("parameter_size", ""),
                "quantization": shown["details"].get("quantization_level", ""), "family": ""}

    listing = SimpleNamespace(models=[SimpleNamespace(model=name, size=size) for name, size in (
        (config.MODEL, 7_600_000_000), (BIG, 42_000_000_000), ("seer:8b", 5_000_000_000),
        ("nomic-embed-text:latest", 274_000_000), ("faraway:latest", 400), ("gpt-oss:120b-cloud", 380))])
    with patch.object(models, "info", side_effect=info), patch("ollama.list", return_value=listing):
        yield


# --- The setting -----------------------------------------------------------------------------
def test_default_model_until_one_is_chosen():
    assert models.chat_model() == config.MODEL and models.is_default()


def test_choosing_and_resetting_the_model(ollama_models, isolated_data_dir):
    models.set_chat_model(BIG)
    assert models.chat_model() == BIG
    assert json.loads((isolated_data_dir / "settings.json").read_text()) == {"model": BIG}
    models.set_chat_model(None)
    assert models.chat_model() == config.MODEL


@pytest.mark.parametrize("name, reason", [
    ("gpt-oss:120b-cloud", "cloud model"),
    ("deepseek-v3.1:671b-cloud", "cloud model"),
    ("qwen3-coder:480b:cloud", "cloud model"),
    ("faraway:latest", "remote server"),
    ("nomic-embed-text:latest", "can't write answers"),
    ("notthere:1b", "isn't installed"),
    ("", "Choose a model"),
])
def test_models_that_cant_be_used_are_refused(ollama_models, name, reason):
    assert reason in " ".join(models.check(name))
    with pytest.raises(models.ModelChoiceError, match=reason):
        models.set_chat_model(name)
    assert models.chat_model() == config.MODEL


def test_a_hand_edited_cloud_model_is_never_used(isolated_data_dir):
    (isolated_data_dir / "settings.json").write_text(json.dumps({"model": "gpt-oss:120b-cloud"}))
    assert models.chat_model() == config.MODEL
    for broken in ("not json", "[]", '"qwen3.5:72b"', "42", "null", '{"model": 7}'):
        (isolated_data_dir / "settings.json").write_text(broken)
        assert models.chat_model() == config.MODEL


def test_a_broken_settings_file_is_replaced_when_a_model_is_chosen(ollama_models, isolated_data_dir):
    (isolated_data_dir / "settings.json").write_text("[1, 2]")
    models.set_chat_model(BIG)
    assert models.chat_model() == BIG
    models.set_chat_model(None)
    assert json.loads((isolated_data_dir / "settings.json").read_text()) == {}


def test_installed_lists_local_answering_models_largest_first(ollama_models):
    names = [m["name"] for m in models.installed()]
    assert names == [BIG, config.MODEL, "seer:8b"]  # no embedding, remote or cloud models
    assert models.installed()[0] == {"name": BIG, "size_gb": 42.0, "parameters": "70.6B", "quantization": "Q4_K_M"}


def test_notes_say_what_a_model_cant_do(ollama_models):
    assert models.notes(BIG) == ["It can't read images: Symptom Check will skip clinical photos.",
                                 'It has no thinking mode: "Deeper reasoning" answers the same way as normal.']
    assert models.notes("seer:8b") == []


def test_memory_fit_warnings():
    assert models.fit_warning(7.6, 16) == ""
    assert "uses most of" in models.fit_warning(20, 32)
    assert "too large" in models.fit_warning(42, 16)
    assert models.fit_warning(42, None) == ""


def test_downloading_refuses_cloud_models_and_reports_progress():
    with pytest.raises(models.ModelChoiceError, match="cloud"):
        list(models.pull("gpt-oss:120b-cloud"))
    from ollama._types import ProgressResponse  # what ollama.pull really yields
    updates = [ProgressResponse(status="pulling manifest"), ProgressResponse(status="downloading", total=100,
                                                                             completed=50),
               {"status": "verifying", "total": 0, "completed": 5}, ProgressResponse(status="success")]
    with patch("ollama.pull", return_value=iter(updates)) as pull:
        progress = list(models.pull(" bigmodel:70b "))
    pull.assert_called_once_with(BIG, stream=True)
    assert progress == [("pulling manifest", None), ("downloading", 0.5), ("verifying", None), ("success", None)]


# --- Every model call uses the chosen model -----------------------------------------------------
def test_model_calls_use_the_chosen_model(ollama_models):
    from medassist.core import assessment
    models.set_chat_model("seer:8b")
    reply = {"summary": "s", "possible_conditions": [], "red_flags": [], "visual_findings": [],
             "follow_up_questions": [], "suggested_next_steps": []}
    with patch("ollama.chat", return_value={"message": {"content": json.dumps(reply)}}) as chat:
        assessment.assess("cough", images=[b"img"], deep_reasoning=True)
        llm.chat([{"role": "user", "content": "hi"}], temperature=0.5, num_ctx=4096)
    first, second = chat.call_args_list
    assert first.kwargs["model"] == "seer:8b" and first.kwargs["think"] is True
    assert second.kwargs["model"] == "seer:8b"


def test_thinking_is_not_sent_to_a_model_without_it(ollama_models):
    models.set_chat_model(BIG)
    with patch("ollama.chat", return_value={"message": {"content": "ok"}}) as chat:
        llm.call_model(messages=[], think=True)
    assert chat.call_args.kwargs["model"] == BIG and "think" not in chat.call_args.kwargs


def test_a_model_whose_abilities_cant_be_checked_gets_no_extra_options():
    with patch("medassist.core.models._show", side_effect=__import__("httpx").ConnectError("down")):
        assert models.supports("other:7b", "thinking") is False
        assert models.supports(config.MODEL, "thinking") is True  # the default is known


def test_the_ollama_library_has_what_medassist_relies_on():
    """Pins library facts an automated reviewer doubted, so a change in ollama-python shows up."""
    import inspect

    import ollama
    from ollama._types import ProgressResponse, ShowResponse
    assert "think" in inspect.signature(ollama.chat).parameters
    assert "capabilities" in ShowResponse.model_fields
    assert ProgressResponse(status="s", total=2, completed=1).model_dump()["completed"] == 1


def test_only_administrators_choose_the_model():
    assert can("admin", "choose_model")
    assert not any(can(role, "choose_model") for role in ("doctor", "nurse", "allied"))


# --- The Settings page ---------------------------------------------------------------------------
def settings_page(role):
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app, role)
    app.run()
    app.switch_page("medassist/ui/pages/settings.py").run()
    assert not app.exception
    return app


def test_administrator_switches_model_and_it_is_audited(ollama_models, monkeypatch):
    monkeypatch.setattr(models, "mac_memory_gb", lambda: 16)
    app = settings_page("admin")
    assert any("16 GB of memory" in c.value for c in app.caption)
    assert any("AI model" == s.value for s in app.subheader)
    choice = app.selectbox(key="model_choice")
    assert choice.value == config.MODEL and app.button(key="use_model").disabled
    choice.set_value(BIG).run()
    assert any("too large for this Mac's 16 GB" in w.value for w in app.warning)
    assert any("can't read images" in c.value for c in app.caption)
    app.button(key="use_model").click().run()
    assert not app.exception
    assert models.chat_model() == BIG
    assert any(f"now uses {BIG}" in s.value for s in app.success)

    from medassist.patients import keystore
    from medassist.patients.db import PatientDB
    db = PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())
    entry = next(e for e in db.audit_log() if e["entity"] == "setting")
    assert entry["detail"] == f"model {config.MODEL} -> {BIG}" and entry["user"]


def test_a_cloud_model_typed_for_download_is_refused_on_the_page(ollama_models):
    app = settings_page("admin")
    app.text_input(key="model_to_pull").set_value("gpt-oss:120b-cloud").run()
    with patch("ollama.pull") as pull:
        app.button(key="pull_model").click().run()
    assert not pull.called
    assert any("cloud model" in e.value for e in app.error)


def test_clinicians_see_the_model_but_cant_change_it(ollama_models):
    app = settings_page("doctor")
    assert any(f"**{config.MODEL}**" in m.value for m in app.markdown)
    assert any("An administrator can change the model" in c.value for c in app.caption)
    assert not [s for s in app.selectbox if s.key == "model_choice"]
