"""Audio constants, language maps, and pure PCM helpers for live transcription."""

import locale
from pathlib import Path

import numpy as np

import config

SAMPLE_RATE = config.SAMPLE_RATE
CHUNK_SECONDS = 5
CAPTURE_BLOCK_SECONDS = 0.5
SILENCE_THRESHOLD = 1e-4

LANGUAGES = {
    "Auto": None,
    "Español": "es",
    "English": "en",
    "Português": "pt",
    "Français": "fr",
    "Deutsch": "de",
    "Italiano": "it",
}


def detect_system_language() -> str | None:
    try:
        loc = locale.getdefaultlocale()[0] or ""
    except Exception:
        loc = ""
    code = loc.split("_")[0].lower()[:2] if loc else ""
    return code if code in LANGUAGES.values() else None


# BCP-47 tags for Google Web Speech API (same engine as Google Docs voice typing)
GOOGLE_STT_LANG = {
    "es": "es-AR",
    "en": "en-US",
    "pt": "pt-BR",
    "fr": "fr-FR",
    "de": "de-DE",
    "it": "it-IT",
    None: "es-AR",
}

GOOGLE_STT_LABEL = "🌐  Google STT (nube)"
WINDOWS_STT_LABEL = "🖥️  Windows STT (offline)"

# BCP-47 tags for Windows System.Speech engine
WINDOWS_STT_LANG = {
    "es": "es-ES",
    "en": "en-US",
    "pt": "pt-BR",
    "fr": "fr-FR",
    "de": "de-DE",
    "it": "it-IT",
    None: "es-ES",
}

DEFAULT_DIR = Path.home() / "Documents" / "LiveTranscribe"
WHOLE_SYSTEM_LABEL = "🔊  Todo el sistema"


def to_mono(data: np.ndarray) -> np.ndarray:
    return data.mean(axis=1).astype(np.float32)


def is_silent(audio: np.ndarray, threshold: float = SILENCE_THRESHOLD) -> bool:
    return float(np.abs(audio).mean()) < threshold


def mix_mono_tracks(
    system: np.ndarray,
    mic: np.ndarray,
    *,
    system_gain: float = 0.85,
    mic_gain: float = 0.85,
) -> np.ndarray:
    """Mix interviewer (system) and candidate (mic) into one mono track for WAV export."""
    n = len(system)
    mic_aligned = np.zeros(n, dtype=np.float32)
    take = min(n, len(mic))
    if take:
        mic_aligned[:take] = mic[:take].astype(np.float32)
    return np.clip(
        system.astype(np.float32) * system_gain + mic_aligned * mic_gain,
        -1.0,
        1.0,
    )
