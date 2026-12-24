"""Calls to the local Ollama model. Streamlit-free, so it can be tested and reused directly."""

import httpx
import ollama

from medassist import MODEL_TIMEOUT_SECONDS, config
from medassist.core import models


class ModelError(Exception):
    """The model didn't produce a usable answer; the message is fit to show the user."""


def call_model(*, think=None, options=None, **kwargs):
    """``ollama.chat`` with an answer-length cap, turning timeouts and cut-off answers into ModelError.

    ``think=None`` leaves thinking to the model's default, so it gets the larger cap.
    """
    limit = config.MAX_ANSWER_TOKENS if think is False else config.MAX_ANSWER_TOKENS_THINKING
    kwargs.setdefault("model", models.chat_model())
    # ollama.chat takes think= (ollama-python 0.5+, pinned in requirements.txt). A model without a
    # thinking mode refuses the option, so it is only sent to models that have one.
    if think is not None and models.supports(kwargs["model"], "thinking"):
        kwargs["think"] = think
    try:
        response = ollama.chat(options={**(options or {}), "num_predict": limit}, **kwargs)
    except httpx.TimeoutException as e:
        raise ModelError(f"The model didn't answer within {MODEL_TIMEOUT_SECONDS // 60} minutes, so it was "
                         "stopped. Please try again.") from e
    if response.get("done_reason") == "length":
        raise ModelError("The model's answer ran too long and was cut off. Please try again.")
    return response


SYSTEM_PROMPT = (
    "You are a clinical decision-support assistant for doctors, nurses and allied health workers. "
    "You do not diagnose: discuss possibilities to consider, the reasoning, and what would help "
    "confirm or exclude them. Never state that someone has a condition or that a serious cause is "
    "ruled out. If a message describes an emergency, say so first and advise emergency care."
)


def chat(messages, *, temperature, num_ctx, model=None):
    """Send a conversation to Ollama and return the reply text.

    ``messages`` is a list of ``{"role", "content"}`` dicts; any extra keys are dropped. The
    decision-support system prompt is always sent first.
    """
    response = call_model(
        model=model or models.chat_model(),
        messages=[{"role": "system", "content": SYSTEM_PROMPT}]
        + [{"role": m["role"], "content": m["content"]} for m in messages],
        options={"temperature": temperature, "num_ctx": num_ctx},
    )
    return response["message"]["content"]
