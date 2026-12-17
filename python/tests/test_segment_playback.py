import wave

import numpy as np
import pytest

from infrastructure.audio.segment_playback import time_stretch, write_wav


def test_time_stretch_preserves_expected_duration_and_finite_samples():
    samples = np.sin(np.linspace(0, 120 * np.pi, 16000, endpoint=False)).astype(np.float32)
    for rate, ratio in ((0.75, 1 / 0.75), (0.5, 2.0)):
        stretched = time_stretch(samples, rate)
        assert len(stretched) == pytest.approx(len(samples) * ratio, rel=0.05)
        assert np.isfinite(stretched).all()


def test_time_stretch_normalizes_overlaps_without_clipping():
    stretched = time_stretch(np.ones(4096, dtype=np.float32), 0.5)
    assert np.isfinite(stretched).all()
    assert 0.9 < np.max(np.abs(stretched)) <= 1.0


def test_time_stretch_rejects_invalid_rate():
    for rate in (0, 1.5, float("nan")):
        with pytest.raises(ValueError):
            time_stretch(np.zeros(2048, dtype=np.float32), rate)


def test_write_wav_creates_readable_mono_16khz_pcm(tmp_path):
    path = tmp_path / "turno.wav"
    write_wav(path, np.array([-1.0, 0.0, 1.0], dtype=np.float32))
    with wave.open(str(path), "rb") as audio:
        assert (audio.getnchannels(), audio.getframerate(), audio.getsampwidth(), audio.getnframes()) == (1, 16000, 2, 3)
