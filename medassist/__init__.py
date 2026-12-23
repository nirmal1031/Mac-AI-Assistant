"""Medical AI assistant that runs entirely on the local Mac."""

import os

# Every model call carries patient text, so pin Ollama to this Mac. The ollama library (and
# `ollama serve`, started by desktop.py) would otherwise follow an OLLAMA_HOST set elsewhere.
# Set before any medassist module imports ollama.
os.environ["OLLAMA_HOST"] = "http://127.0.0.1:11434"
