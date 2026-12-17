"""Descubrimiento de fuentes de audio y drenado de colas de la sesión en vivo."""

from __future__ import annotations

import tkinter as tk
import soundcard as sc

from config import logger
from design.tokens import OSCURO
from infrastructure.services.live_transcriber import (
    GOOGLE_STT_LABEL,
    WHOLE_SYSTEM_LABEL,
    WINDOWS_STT_LABEL,
)
from ..app_dialog import show_info

P = OSCURO


def refresh_sources(frame) -> None:
    try:
        from infrastructure.audio import process_loopback
        apps = process_loopback.list_audio_apps()
    except Exception:
        apps = []

    frame._source_map = {
        WHOLE_SYSTEM_LABEL: ("loopback", None),
        GOOGLE_STT_LABEL: ("google_stt", None),
        WINDOWS_STT_LABEL: ("windows_stt", None),
    }
    try:
        for mic in sc.all_microphones():
            frame._source_map[f"Micrófono: {mic.name}"] = ("mic", mic.name)
    except Exception as exc:
        logger.exception("Failed to list microphones: %s", exc)

    for name, pid in apps:
        frame._source_map[f"App: {name} (PID {pid})"] = ("app", pid)

    labels = list(frame._source_map.keys())
    frame.source_combo.configure(values=labels)
    if frame.source_var.get() not in frame._source_map:
        frame.source_var.set(WHOLE_SYSTEM_LABEL)


def _set_controls_disabled(frame, disabled: bool) -> None:
    combo_state = "disabled" if disabled else "readonly"
    btn_state = "disabled" if disabled else "normal"
    frame.source_combo.configure(state=combo_state)
    frame.lang_combo.configure(state=combo_state)
    for widget in (
        frame.translate_check,
        frame.record_check,
        frame.btn_change_folder,
        frame.btn_refresh,
        frame.btn_save,
        frame.summary_btn,
        frame.btn_clear,
    ):
        widget.configure(state=btn_state)


def drain_queues(frame) -> None:
    while not frame.status_queue.empty():
        msg = frame.status_queue.get_nowait()
        if msg.startswith("WINSTT_SETUP:"):
            detail = msg[13:]
            frame.after(
                10,
                lambda d=detail: show_info(
                    frame,
                    "Windows STT — Configuración necesaria",
                    f"{d}\n\nMás info: busca 'Speech' en Configuración de Windows.",
                ),
            )
            frame._set_status("Windows STT: requiere instalación")
        else:
            frame._set_status(msg)

    while not frame.text_queue.empty():
        frame._append(frame.text_queue.get_nowait())

    if frame.worker.is_running():
        if not getattr(frame, "_controls_disabled", False):
            frame._controls_disabled = True
            _set_controls_disabled(frame, True)

        if frame.worker._stop.is_set():
            frame.is_animating = False
            if frame.spinner.is_spinning:
                frame.spinner.stop()
                frame.spinner.pack_forget()
            frame.toggle_btn.configure(text="⌛ Deteniendo...", state="disabled")
            frame.path_label.configure(text=f"Guardando en: {frame.out_dir}")
        else:
            if not frame.is_animating:
                frame.is_animating = True
                frame._init_wave_bars()
                frame._animate_wave()
            if not frame.spinner.is_spinning:
                frame.spinner.start()
                frame.spinner.pack(side=tk.LEFT, padx=(12, 0))
            frame.toggle_btn.configure(text="Detener", state="normal")
            source = frame.source_var.get()
            is_rec = frame.record_var.get()
            rec_tag = "  ⏺ REC" if is_rec else ""
            if GOOGLE_STT_LABEL in source:
                frame.path_label.configure(
                    text=f"Google STT activo{rec_tag}  →  {frame.out_dir}",
                    text_color=P.accent,
                )
            elif WINDOWS_STT_LABEL in source:
                frame.path_label.configure(
                    text=f"Windows STT activo{rec_tag}  →  {frame.out_dir}",
                    text_color=P.accent,
                )
            else:
                color = P.danger if is_rec else P.accent
                prefix = "Grabando audio + transcripción" if is_rec else "Transcribiendo (sin grabar audio)"
                frame.path_label.configure(text=f"{prefix}  →  {frame.out_dir}", text_color=color)
    else:
        if getattr(frame, "_controls_disabled", False):
            frame._controls_disabled = False
            _set_controls_disabled(frame, False)

        frame.is_animating = False
        if frame.spinner.is_spinning:
            frame.spinner.stop()
            frame.spinner.pack_forget()
        frame.toggle_btn.configure(
            text="Iniciar", state="normal", fg_color=P.accent, hover_color=P.accent_hover,
        )
        frame.path_label.configure(
            text=f"Pulsá Iniciar para comenzar\n{frame.out_dir}", text_color=P.muted,
        )

    frame.after(100, frame._drain_queues)
