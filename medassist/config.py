"""Settings shared across the app."""

APP_NAME = "Medical AI Assistant"

# Local Ollama model used for chat.
MODEL = "qwen3.5:9b"

DEFAULT_TEMPERATURE = 0.7
# Ollama's own default is 2048 tokens; 8192 suits Apple Silicon unified memory.
CONTEXT_WINDOW_OPTIONS = [2048, 4096, 8192, 16384, 32768]
DEFAULT_CONTEXT_WINDOW = 8192

# Model used to read clinical images. Must have Ollama's "vision" capability.
VISION_MODEL = MODEL

# On-device speech-to-text (mlx-whisper, Apple Silicon only). Downloaded on first use.
WHISPER_MODEL = "mlx-community/whisper-large-v3-turbo"
WHISPER_SAMPLE_RATE = 16000
# Longer recordings are refused before decoding (memory, and transcription would take ages).
MAX_RECORDING_SECONDS = 10 * 60
