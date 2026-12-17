"""History registration and settings persistence for InterviewBridge."""

from __future__ import annotations

import datetime as dt
import os
import re
from pathlib import Path

import config
from config import logger
from core.domain.entities import TranscriptionRecord
from presentation.views_web.bridge.state import (
    LANG_LABELS,
    MODE_LABELS,
    _CONTEXT_SETTING_KEY,
    _LANG_SETTING_KEY,
    _MODE_SETTING_KEY,
)


def audio_ready(worker) -> tuple[bool, object | None]:
    wav = getattr(worker, "current_wav_path", None)
    has_audio = bool(wav) and os.path.exists(wav) and os.path.getsize(wav) > 44
    return has_audio, wav


def register_in_history(bridge, name: str | None = None) -> None:
    if config.repository is None:
        return

    has_audio, wav = audio_ready(bridge.worker)
    txt = getattr(bridge.worker, "current_transcript_path", None)
    has_txt = bool(txt) and os.path.exists(txt)
    transcript = bridge._combined_transcript()
    if not transcript and has_txt:
        try:
            with open(txt, encoding="utf-8") as fh:
                transcript = fh.read().strip()
        except Exception as exc:
            logger.exception("No se pudo leer la transcripción: %s", exc)
    if not has_audio and not transcript and not has_txt:
        with bridge._lock:
            bridge._status = "Sin audio ni texto para guardar"
        return
    if has_audio:
        file_path = str(wav)
    elif has_txt:
        file_path = str(txt)
    else:
        bridge.out_dir.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        file_path = str(bridge.out_dir / f"entrevista_{stamp}.txt")
        Path(file_path).write_text(transcript, encoding="utf-8")
    secs = int(getattr(bridge.worker, "duration_seconds", 0) or 0)
    if name:
        safe = re.sub(r'[\\/*?:"<>|]', "_", name.strip())
    else:
        safe = f"Entrevista {dt.datetime.now():%Y-%m-%d %H.%M}"
    try:
        config.repository.save(
            TranscriptionRecord(
                file_path=file_path,
                file_name=safe,
                duration=f"{secs // 60:02d}:{secs % 60:02d}",
                transcription=transcript,
                language="en",
            )
        )
        with bridge._lock:
            bridge._saved = True
            bridge._status = (
                "Guardada en Historial (con audio)"
                if has_audio
                else "Guardada en Historial"
            )
    except Exception as exc:
        logger.exception("No se pudo guardar la entrevista en Historial: %s", exc)
        with bridge._lock:
            bridge._status = "Error al guardar"


def persist_setting(key: str, value: str) -> None:
    if config.repository is None:
        return
    try:
        config.repository.set_setting(key, value)
    except Exception:
        logger.exception("No se pudo guardar el setting %s", key)


def load_saved_settings(bridge) -> None:
    if config.repository is None:
        return
    try:
        mode = config.repository.get_setting(_MODE_SETTING_KEY)
        if mode in MODE_LABELS.values():
            bridge._mode = mode
        lang = config.repository.get_setting(_LANG_SETTING_KEY)
        if lang in LANG_LABELS.values():
            bridge._lang = lang
        context = config.repository.get_setting(_CONTEXT_SETTING_KEY)
        if context:
            bridge._context = context
    except Exception:
        logger.exception("No se pudieron cargar los settings de entrevista")
