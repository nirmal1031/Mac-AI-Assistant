"""Calls to the local Ollama model. Streamlit-free, so it can be tested and reused directly."""

import ollama

from medassist import config


def chat(messages, *, temperature, num_ctx, model=config.MODEL):
    """Send a conversation to Ollama and return the reply text.

    ``messages`` is a list of ``{"role", "content"}`` dicts; any extra keys are dropped.
    """
    response = ollama.chat(
        model=model,
        messages=[{"role": m["role"], "content": m["content"]} for m in messages],
        options={"temperature": temperature, "num_ctx": num_ctx},
    )
    return response["message"]["content"]
