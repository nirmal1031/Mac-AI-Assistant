import io
import sys
import wave
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from medassist.voice import transcribe


def make_wav(samples, rate=16000, channels=1):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.asarray(samples) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def test_wav_to_array_keeps_16khz_mono():
    audio = transcribe.wav_to_array(make_wav([0.0, 0.5, -0.5]))
    assert audio.dtype == np.float32
    np.testing.assert_allclose(audio, [0.0, 0.5, -0.5], atol=1e-3)


def test_wav_to_array_mixes_stereo_to_mono():
    audio = transcribe.wav_to_array(make_wav([0.5, 0.1, -0.5, -0.1], channels=2))
    np.testing.assert_allclose(audio, [0.3, -0.3], atol=1e-3)


def test_wav_to_array_resamples_to_16khz():
    one_second_at_48k = np.zeros(48000)
    assert len(transcribe.wav_to_array(make_wav(one_second_at_48k, rate=48000))) == 16000


def test_transcribe_runs_whisper_on_decoded_audio():
    fake = MagicMock()
    fake.transcribe.return_value = {"text": "  sharp pain in my side  "}
    with patch.dict(sys.modules, {"mlx_whisper": fake}), \
         patch.object(transcribe, "model_path", return_value="/models/whisper"):
        text = transcribe.transcribe(make_wav(np.zeros(1600)))

    assert text == "sharp pain in my side"
    audio_arg = fake.transcribe.call_args.args[0]
    assert isinstance(audio_arg, np.ndarray) and len(audio_arg) == 1600
    assert fake.transcribe.call_args.kwargs["path_or_hf_repo"] == "/models/whisper"


def test_model_path_prefers_the_local_copy():
    pytest.importorskip("huggingface_hub", reason="installed with mlx-whisper on Apple Silicon only")
    with patch("huggingface_hub.snapshot_download", return_value="/cache/whisper") as download:
        assert transcribe.model_path("repo") == "/cache/whisper"
    download.assert_called_once_with("repo", local_files_only=True)


def test_model_path_downloads_only_when_not_cached():
    pytest.importorskip("huggingface_hub", reason="installed with mlx-whisper on Apple Silicon only")
    from huggingface_hub.errors import LocalEntryNotFoundError

    def fake_download(repo, local_files_only=False):
        if local_files_only:
            raise LocalEntryNotFoundError("not cached")
        return "/downloaded/whisper"

    with patch("huggingface_hub.snapshot_download", side_effect=fake_download) as download:
        assert transcribe.model_path("repo") == "/downloaded/whisper"
    assert download.call_count == 2


def test_empty_recording_skips_whisper():
    fake = MagicMock()
    with patch.dict(sys.modules, {"mlx_whisper": fake}):
        assert transcribe.transcribe(make_wav([])) == ""
    fake.transcribe.assert_not_called()


def test_missing_mlx_whisper_raises_unavailable():
    with patch.dict(sys.modules, {"mlx_whisper": None}):
        with pytest.raises(transcribe.TranscriptionUnavailable):
            transcribe.transcribe(make_wav([0.0]))


def test_unsupported_sample_width_is_rejected():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(16000)
        w.writeframes(b"\x80\x80")
    with pytest.raises(ValueError):
        transcribe.wav_to_array(buf.getvalue())


def test_overlong_recording_is_refused_before_decoding():
    with patch.object(transcribe.config, "MAX_RECORDING_SECONDS", 1):
        with pytest.raises(ValueError, match="longer than"):
            transcribe.wav_to_array(make_wav(np.zeros(16001)))
        assert len(transcribe.wav_to_array(make_wav(np.zeros(16000)))) == 16000


def test_transcribe_once_skips_a_recording_already_handled():
    seen = set()
    with patch.object(transcribe, "transcribe", return_value="cough") as run:
        assert transcribe.transcribe_once(b"rec-1", seen) == "cough"
        assert transcribe.transcribe_once(b"rec-1", seen) is None
        assert transcribe.transcribe_once(b"rec-2", seen) == "cough"
    assert run.call_count == 2


def test_failed_transcription_is_not_retried_on_every_rerun():
    """Found by the Gemini PR audit: a failing recording was re-transcribed on every click."""
    seen = set()
    with patch.object(transcribe, "transcribe", side_effect=RuntimeError("bad audio")) as run:
        with pytest.raises(RuntimeError):
            transcribe.transcribe_once(b"rec", seen)
        assert transcribe.transcribe_once(b"rec", seen) is None
    run.assert_called_once()
