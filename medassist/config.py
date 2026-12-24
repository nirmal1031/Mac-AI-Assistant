"""Settings shared across the app."""

import os
from pathlib import Path

APP_NAME = "MedAssist"

# Default local Ollama model, for text and images. An administrator can choose a larger local
# model on the Settings page (medassist/core/models.py); code asks models.chat_model().
MODEL = "qwen3.5:9b"  # never an Ollama ":cloud" model: those run on ollama.com, off this Mac

DEFAULT_TEMPERATURE = 0.7
# Ollama's own default is 2048 tokens; 8192 suits Apple Silicon unified memory.
CONTEXT_WINDOW_OPTIONS = [2048, 4096, 8192, 16384, 32768]
DEFAULT_CONTEXT_WINDOW = 8192
# Most tokens a model answer may use (Ollama's num_predict), so a runaway answer stops instead
# of running until the time limit (medassist.MODEL_TIMEOUT_SECONDS). Thinking counts towards
# it. Measured in Phase 6 on qwen3.5:9b, M4/16 GB, 10-17 tokens/s: fast answers used 614-846
# tokens, a deeper-reasoning answer 3,418. At ~17 tokens/s 8,192 is about 8 minutes, inside
# the time limit, so a runaway gets the clearer "ran too long" message.
MAX_ANSWER_TOKENS = 4096
MAX_ANSWER_TOKENS_THINKING = 8192

# On-device speech-to-text (mlx-whisper, Apple Silicon only). Downloaded on first use.
WHISPER_MODEL = "mlx-community/whisper-large-v3-turbo"
WHISPER_SAMPLE_RATE = 16000
# Longer recordings are refused before decoding (memory, and transcription would take ages).
MAX_RECORDING_SECONDS = 10 * 60

# Everything the app stores lives here. Tests point it at a temporary folder.
DATA_DIR = Path(os.environ.get("MEDASSIST_DATA_DIR", Path.home() / "Library" / "Application Support" / "MedAssist"))
LIBRARY_PATH = DATA_DIR / "library.db"
# Encrypted with SQLCipher; the key lives in the macOS Keychain (see patients/keystore.py).
PATIENTS_PATH = DATA_DIR / "patients.db"
KEYCHAIN_SERVICE = "MedAssist patient database"

# Recorded as the acting user for system actions (no one signed in), e.g. tests and scripts.
DEFAULT_USER = "system"
# Signed-in users are signed out after this long without using the app.
SESSION_TIMEOUT_MINUTES = 15

# Local Ollama embedding model used to search the literature library by meaning.
EMBED_MODEL = "nomic-embed-text"
# Cosine similarity below which a document doesn't count as related. Calibrated for
# nomic-embed-text on real Europe PMC abstracts: relevant matches scored 0.60-0.70 and
# unrelated queries at most ~0.60; 0.62 already lost the only stroke match for a short query.
MIN_SIMILARITY = 0.60
# How many library documents are given to the model with each symptom assessment.
SOURCES_PER_ASSESSMENT = 5
