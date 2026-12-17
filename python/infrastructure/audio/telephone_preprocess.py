"""Limpieza para audio telefónico: banda 200-3400 Hz, gate suave y nivelación."""

from __future__ import annotations

import numpy as np


def preprocess_telephone(samples: np.ndarray, sr: int = 16000) -> np.ndarray:
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if sr <= 0:
        raise ValueError("Sample rate must be positive")
    if audio.size == 0:
        return audio.copy()
    spectrum = np.fft.rfft(audio)
    frequencies = np.fft.rfftfreq(audio.size, 1 / sr)
    spectrum[(frequencies < 200) | (frequencies > 3400)] = 0
    magnitude = np.abs(spectrum)
    threshold = max(float(np.percentile(magnitude, 10)) * 1.5, np.finfo(np.float32).eps)
    spectrum *= np.maximum(0.0, 1.0 - threshold / np.maximum(magnitude, threshold))
    filtered = np.fft.irfft(spectrum, n=audio.size).astype(np.float32)
    window = max(1, int(sr * 0.25))
    output = np.empty_like(filtered)
    for start in range(0, audio.size, window):
        end = min(start + window, audio.size)
        frame = filtered[start:end]
        rms = float(np.sqrt(np.mean(frame * frame)))
        output[start:end] = frame * min(10.0, 0.12 / max(rms, 1e-5))
    peak = float(np.max(np.abs(output)))
    if peak > 1.0:
        output /= peak
    return output
