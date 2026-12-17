"""Shared coordinator for real-time audio capture and transcription."""

import soundcard as sc  # noqa: F401 - re-exported for tests patching live_transcriber.sc

from infrastructure.services.live_capture.constants import (
    CAPTURE_BLOCK_SECONDS,
    CHUNK_SECONDS,
    DEFAULT_DIR,
    GOOGLE_STT_LABEL,
    GOOGLE_STT_LANG,
    LANGUAGES,
    SAMPLE_RATE,
    SILENCE_THRESHOLD,
    WHOLE_SYSTEM_LABEL,
    WINDOWS_STT_LABEL,
    WINDOWS_STT_LANG,
    detect_system_language,
    is_silent,
    mix_mono_tracks,
    to_mono,
)
from infrastructure.services.live_capture.speech_engines import (
    _WINDOWS_STT_PS_SCRIPT,
    windows_stt_process,
)
from infrastructure.services.live_capture.transcriber import Transcriber

__all__ = [
    "CAPTURE_BLOCK_SECONDS",
    "CHUNK_SECONDS",
    "DEFAULT_DIR",
    "GOOGLE_STT_LABEL",
    "GOOGLE_STT_LANG",
    "LANGUAGES",
    "SAMPLE_RATE",
    "SILENCE_THRESHOLD",
    "Transcriber",
    "WHOLE_SYSTEM_LABEL",
    "WINDOWS_STT_LABEL",
    "WINDOWS_STT_LANG",
    "_WINDOWS_STT_PS_SCRIPT",
    "detect_system_language",
    "is_silent",
    "mix_mono_tracks",
    "sc",
    "to_mono",
    "windows_stt_process",
]
