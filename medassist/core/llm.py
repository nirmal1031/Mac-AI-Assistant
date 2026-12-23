"""Calls to the local Ollama model. Streamlit-free, so it can be tested and reused directly."""

import ollama

from medassist import config


SYSTEM_PROMPT = (
    "You are a clinical decision-support assistant for doctors, nurses and allied health workers. "
    "You do not diagnose: discuss possibilities to consider, the reasoning, and what would help "
    "confirm or exclude them. Never state that someone has a condition or that a serious cause is "
    "ruled out. If a message describes an emergency, say so first and advise emergency care."
)


def chat(messages, *, temperature, num_ctx, model=config.MODEL):
    """Send a conversation to Ollama and return the reply text.

    ``messages`` is a list of ``{"role", "content"}`` dicts; any extra keys are dropped. The
    decision-support system prompt is always sent first.
    """
    response = ollama.chat(
        model=model,
        messages=[{"role": "system", "content": SYSTEM_PROMPT}]
        + [{"role": m["role"], "content": m["content"]} for m in messages],
        options={"temperature": temperature, "num_ctx": num_ctx},
    )
    return response["message"]["content"]
