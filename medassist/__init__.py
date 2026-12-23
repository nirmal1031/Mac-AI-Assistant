"""Medical AI assistant that runs entirely on the local Mac."""

import os

import httpx
import ollama

OLLAMA_URL = "http://127.0.0.1:11434"
# Longest a single model request may take. A model held to a JSON format can occasionally
# generate without end (in Phase 6 a fast-mode case ran for over an hour and a deeper-reasoning
# case for 7+ minutes); without a limit the page would wait forever. Normal deeper-reasoning
# answers took up to ~3.5 minutes, so this leaves room; the answer caps in config usually
# stop a runaway sooner.
MODEL_TIMEOUT_SECONDS = 600

# Every model call carries patient text, so pin Ollama to this Mac. The variable covers
# `ollama serve` started by desktop.py; the ollama library reads it only when first imported,
# so its shared client is also pointed here directly, whatever was imported first.
os.environ["OLLAMA_HOST"] = OLLAMA_URL
ollama._client._client.base_url = OLLAMA_URL
ollama._client._client.timeout = httpx.Timeout(MODEL_TIMEOUT_SECONDS, connect=5)
