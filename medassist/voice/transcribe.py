"""On-device speech-to-text with mlx-whisper (Apple Silicon only; nothing is uploaded)."""

import hashlib
import io
import wave

import numpy as np

from medassist import config


class TranscriptionUnavailable(Exception):
    """mlx-whisper isn't installed or can't run on this machine."""


def wav_to_array(wav_bytes, target_rate=config.WHISPER_SAMPLE_RATE):
    """Decode 16-bit PCM WAV bytes to mono float32 samples in [-1, 1] at ``target_rate``.

    Done in-process so no ffmpeg install is needed.
    """
    with wave.open(io.BytesIO(wav_bytes)) as wav:
        if wav.getsampwidth() != 2:
            raise ValueError("Only 16-bit PCM WAV audio is supported")
        channels, rate = wav.getnchannels(), wav.getframerate()
        if wav.getnframes() > config.MAX_RECORDING_SECONDS * rate:
            raise ValueError(
                f"Recording is longer than {config.MAX_RECORDING_SECONDS // 60} minutes; "
                "please record a shorter description"
            )
        frames = wav.readframes(wav.getnframes())

    samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    if rate != target_rate and len(samples):
        duration = len(samples) / rate
        new_times = np.arange(int(duration * target_rate)) / target_rate
        samples = np.interp(new_times, np.arange(len(samples)) / rate, samples).astype(np.float32)
    return samples


def model_path(repo=config.WHISPER_MODEL):
    """Local folder of the Whisper model, downloading it only if it isn't on this Mac yet.

    Using the local copy first means transcribing makes no network calls at all once the
    model is cached; only the one-time download contacts Hugging Face.
    """
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    try:
        return snapshot_download(repo, local_files_only=True)
    except LocalEntryNotFoundError:
        return snapshot_download(repo)


def transcribe(wav_bytes):
    """Return the spoken text in a WAV recording."""
    try:
        import mlx_whisper
    except ImportError as e:
        raise TranscriptionUnavailable(
            "Voice input needs mlx-whisper, which runs only on Apple Silicon Macs."
        ) from e

    audio = wav_to_array(wav_bytes)
    if not len(audio):
        return ""
    result = mlx_whisper.transcribe(audio, path_or_hf_repo=model_path())
    return result["text"].strip()


def transcribe_once(wav_bytes, seen):
    """Transcribe a recording the first time it is seen; return None if it was already handled.

    Streamlit keeps the last recording and reruns the page on every click, so without this
    the same recording would be transcribed again and again. ``seen`` is a set of digests,
    and a recording is marked as seen *before* transcribing, so a failure is reported once
    rather than retried on every rerun. To try again, the user records again.
    """
    digest = hashlib.sha256(wav_bytes).hexdigest()
    if digest in seen:
        return None
    seen.add(digest)
    return transcribe(wav_bytes)
