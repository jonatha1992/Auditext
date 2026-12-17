"""Resumen IA y guardado de grabaciones en disco e historial para En vivo."""

from __future__ import annotations

import os
import re
import shutil
import threading
import tkinter as tk
import customtkinter as ctk

import config
from config import logger
from core.domain.entities import TranscriptionRecord
from design.tokens import FUENTES, OSCURO, RADIO
from infrastructure.services import summarizer
from ..app_dialog import ask_input, ask_yes_no, show_error, show_info, show_warning

P = OSCURO


def summarize_live(frame) -> None:
    text = frame.output.get("1.0", tk.END).strip()
    if not text:
        frame._set_status("Nada para resumir")
        return
    if not summarizer.is_configured():
        show_info(
            frame,
            "Resumen no configurado",
            "Falta una clave Gemini o NVIDIA. Crea un archivo .env en la raíz del proyecto "
            "con tu clave para habilitar el resumen.",
        )
        return
    frame.summary_btn.configure(state="disabled")
    frame._set_status("Resumiendo...")
    threading.Thread(target=frame._run_summary, args=(text,), daemon=True).start()


def run_summary(frame, text: str) -> None:
    try:
        summary = summarizer.summarize(text)
        frame.after(0, lambda: frame._show_summary(summary))
    except summarizer.SummaryError as exc:
        msg = str(exc)
        frame.after(0, lambda: frame._summary_failed(msg))


def summary_failed(frame, msg: str) -> None:
    frame.summary_btn.configure(state="normal")
    frame._set_status("Error en el resumen")
    show_error(frame, "Resumen", msg)


def show_summary(frame, summary: str) -> None:
    frame.summary_btn.configure(state="normal")
    frame._set_status("Resumen listo")

    win = ctk.CTkToplevel(frame)
    win.title("Resumen")
    win.geometry("560x520")
    win.configure(fg_color=P.bg)

    ctk.CTkLabel(
        win, text="Resumen de la transcripción",
        font=(FUENTES[0], 18, "bold"), text_color=P.text,
    ).pack(anchor=tk.W, padx=20, pady=(16, 8))

    card_box = ctk.CTkFrame(
        win, fg_color=P.surface, corner_radius=RADIO["panel"],
        border_color=P.line, border_width=1,
    )
    card_box.pack(fill=tk.BOTH, expand=True, padx=20, pady=(0, 16))

    box = ctk.CTkTextbox(
        card_box, fg_color=P.sunken, text_color=P.text,
        font=(FUENTES[0], 12), corner_radius=8,
    )
    box.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)
    box.insert("1.0", summary)

    bar = ctk.CTkFrame(win, fg_color="transparent")
    bar.pack(fill=tk.X, padx=20, pady=(0, 20))

    def copy() -> None:
        frame.clipboard_clear()
        frame.clipboard_append(summary)
        frame._set_status("Resumen copiado")

    ctk.CTkButton(
        bar, text="Copiar", font=(FUENTES[0], 12, "bold"),
        fg_color=P.surface, text_color=P.text, hover_color=P.surface,
        width=90, height=36, corner_radius=8, command=copy,
    ).pack(side=tk.LEFT)
    ctk.CTkButton(
        bar, text="Cerrar", font=(FUENTES[0], 12, "bold"),
        fg_color=P.accent, text_color=P.on_accent, hover_color=P.accent_hover,
        width=90, height=36, corner_radius=8, command=win.destroy,
    ).pack(side=tk.RIGHT)


def save_live_recording(frame) -> None:
    text = frame.output.get("1.0", tk.END).strip()
    if not text:
        show_warning(frame, "Advertencia", "No hay texto para guardar.")
        return

    custom_name = ask_input(frame, "Guardar grabación", "Ingresá el nombre para la grabación:")
    if not custom_name:
        return
    custom_name = custom_name.strip()
    if not custom_name:
        return

    safe_name = re.sub(r'[\\/*?:"<>|]', "_", custom_name)
    frame.out_dir.mkdir(parents=True, exist_ok=True)
    target_txt = frame.out_dir / f"{safe_name}.txt"
    target_wav = frame.out_dir / f"{safe_name}.wav"

    if target_txt.exists() or (getattr(frame.worker, "current_wav_path", None) and target_wav.exists()):
        overwrite = ask_yes_no(
            frame,
            "Confirmar sobrescritura",
            f"Ya existe una grabación con el nombre '{safe_name}'.\n\n¿Querés sobrescribirla?",
        )
        if not overwrite:
            return

    try:
        target_txt.write_text(text + "\n", encoding="utf-8")
    except Exception as exc:
        logger.exception("Failed to write transcript file: %s", exc)
        show_error(frame, "Error", f"No se pudo guardar el archivo de texto: {exc}")
        return

    wav_moved = False
    if getattr(frame.worker, "current_wav_path", None) and os.path.exists(frame.worker.current_wav_path):
        try:
            shutil.move(str(frame.worker.current_wav_path), str(target_wav))
            frame.worker.current_wav_path = target_wav
            wav_moved = True
        except Exception as exc:
            logger.exception("Failed to move WAV file: %s", exc)
            show_warning(
                frame,
                "Advertencia",
                f"Se guardó la transcripción pero no se pudo renombrar el archivo de audio:\n{exc}",
            )

    if getattr(frame.worker, "current_transcript_path", None) and os.path.exists(
        frame.worker.current_transcript_path
    ):
        try:
            if target_txt != frame.worker.current_transcript_path:
                os.remove(frame.worker.current_transcript_path)
        except OSError:
            logger.debug("No se pudo borrar transcripción temporal")
        frame.worker.current_transcript_path = target_txt

    duration_str = "00:00"
    if getattr(frame.worker, "duration_seconds", 0) > 0:
        mins = int(frame.worker.duration_seconds // 60)
        secs = int(frame.worker.duration_seconds % 60)
        duration_str = f"{mins:02d}:{secs:02d}"

    db_path = str(target_wav) if wav_moved else str(target_txt)
    db_lang = frame.worker._locked_language or frame.worker._language or ""
    try:
        config.repository.save(
            TranscriptionRecord(
                file_path=db_path,
                file_name=safe_name,
                duration=duration_str,
                transcription=text,
                summary="",
                language=db_lang,
            )
        )
        frame._set_status(f"Guardado: {safe_name}")
        show_info(frame, "Éxito", f"Grabación guardada como '{safe_name}' y añadida al historial.")
    except Exception as exc:
        logger.exception("Failed to save to database: %s", exc)
        show_error(
            frame,
            "Error",
            f"Se guardó el archivo en disco pero no se pudo indexar en el historial: {exc}",
        )
