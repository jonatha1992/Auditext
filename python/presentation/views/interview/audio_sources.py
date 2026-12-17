"""Descubrimiento y selección de fuentes de audio del sistema y micrófonos."""

from __future__ import annotations

import soundcard as sc

import config
from config import logger
from infrastructure.services.live_transcriber import WHOLE_SYSTEM_LABEL
from infrastructure.services.microphone_test import (
    choose_preferred_microphone_label,
    load_preferred_microphone,
)


class AudioSourceController:
    """Gestiona las listas de fuentes loopback/apps y micrófonos del frame."""

    def __init__(self, frame) -> None:
        self.frame = frame

    def refresh_devices(self) -> None:
        frame = self.frame
        self.refresh_audio_sources()
        frame._microphone_map = {}
        try:
            for mic in sc.all_microphones():
                label = f"{mic.name}"
                frame._microphone_map[label] = mic.name
        except Exception as exc:
            logger.exception("Failed listing interview microphones: %s", exc)
        labels = list(frame._microphone_map) or ["Micrófono predeterminado"]
        if not frame._microphone_map:
            frame._microphone_map[labels[0]] = None
        frame.mic_combo.configure(values=labels)
        preferred_label = choose_preferred_microphone_label(
            frame._microphone_map,
            load_preferred_microphone(config.repository),
        )
        if preferred_label:
            frame.mic_var.set(preferred_label)
        elif frame.mic_var.get() not in frame._microphone_map:
            frame.mic_var.set(labels[0])

    def refresh_audio_sources(self) -> None:
        """Reload active Windows audio sessions without losing selection."""
        frame = self.frame
        selected = frame.source_var.get()
        frame._source_map = {WHOLE_SYSTEM_LABEL: ("loopback", None)}
        try:
            from infrastructure.audio import process_loopback

            for name, pid in process_loopback.list_audio_apps():
                frame._source_map[f"App: {name} (PID {pid})"] = ("app", pid)
        except Exception:
            logger.warning("No se pudo listar las apps con audio", exc_info=True)
        frame.source_combo.configure(values=list(frame._source_map))
        if selected in frame._source_map:
            frame.source_var.set(selected)
        else:
            frame.source_var.set(WHOLE_SYSTEM_LABEL)

    def auto_refresh_audio_sources(self) -> None:
        """Discover apps opened after this screen, while session is not running."""
        frame = self.frame
        if frame.prep.winfo_ismapped():
            frame._refresh_audio_sources()
        frame.after(3000, frame._auto_refresh_audio_sources)
