"""Recorte, cámara lenta (sin cambiar el tono) y reproducción de un turno."""

from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000


def load_segment(path: str | Path, start: float, end: float) -> np.ndarray:
    from faster_whisper import decode_audio

    if start < 0 or end <= start:
        raise ValueError("El intervalo de audio debe ser válido y positivo.")
    audio = np.asarray(decode_audio(str(path), sampling_rate=SAMPLE_RATE), dtype=np.float32)
    if not np.isfinite(audio).all():
        raise ValueError("El audio contiene muestras no finitas.")
    first = min(len(audio), math.floor(start * SAMPLE_RATE))
    last = min(len(audio), math.ceil(end * SAMPLE_RATE))
    return audio[first:last]


def time_stretch(samples: np.ndarray, rate: float) -> np.ndarray:
    """Alarga la duración con overlap-add de ventana Hann."""
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if not 0 < rate <= 1 or not math.isfinite(rate):
        raise ValueError("La velocidad debe ser mayor que cero y menor o igual a 1.")
    if audio.size < 1024:
        return audio.copy()
    frame_size = 1024
    synthesis_hop = 256
    analysis_hop = synthesis_hop * rate
    window = np.hanning(frame_size + 1)[:-1].astype(np.float32)
    frame_count = max(1, math.ceil((len(audio) - frame_size) / analysis_hop) + 1)
    output_size = int(math.ceil((frame_count - 1) * synthesis_hop + frame_size))
    output = np.zeros(output_size, dtype=np.float32)
    weights = np.zeros(output_size, dtype=np.float32)
    for index in range(frame_count):
        source_start = int(round(index * analysis_hop))
        frame = np.zeros(frame_size, dtype=np.float32)
        available = audio[source_start:source_start + frame_size]
        frame[:len(available)] = available
        target_start = index * synthesis_hop
        output[target_start:target_start + frame_size] += frame * window
        weights[target_start:target_start + frame_size] += window
    valid = weights > 1e-7
    output[valid] /= weights[valid]
    output[~valid] = 0
    output = output[:int(round(len(audio) / rate))]
    peak = float(np.max(np.abs(output))) if output.size else 0.0
    if peak > 1.0:
        output /= peak
    return output


def write_wav(path: str | Path, samples: np.ndarray, sr: int = SAMPLE_RATE) -> None:
    audio = np.nan_to_num(np.asarray(samples, dtype=np.float32).reshape(-1), nan=0.0, posinf=1.0, neginf=-1.0)
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sr)
        output.writeframes(pcm.tobytes())


def play_file(path: str | Path) -> None:
    import winsound

    winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)


def stop() -> None:
    import winsound

    winsound.PlaySound(None, 0)
