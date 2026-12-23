"""Settings shared across the app."""

APP_NAME = "Medical AI Assistant"

# Local Ollama model used for chat.
MODEL = "qwen3.5:9b"

DEFAULT_TEMPERATURE = 0.7
# Ollama's own default is 2048 tokens; 8192 suits Apple Silicon unified memory.
CONTEXT_WINDOW_OPTIONS = [2048, 4096, 8192, 16384, 32768]
DEFAULT_CONTEXT_WINDOW = 8192
