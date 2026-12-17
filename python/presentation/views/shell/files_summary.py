"""Resumen con IA y modal de chat sobre la transcripción de archivos."""

from __future__ import annotations

import threading
import tkinter as tk
import customtkinter as ctk

import config
from design.tokens import FUENTES, RADIO
from infrastructure.services import summarizer
from ..app_dialog import ask_yes_no, show_error, show_info, show_warning
from ..chat_panel import TranscriptChatPanel
from .theme import (
    COLOR_ACCENT,
    COLOR_ACCENT_HOVER,
    COLOR_BG,
    COLOR_BORDER,
    COLOR_MUTED,
    COLOR_PANEL,
    COLOR_PANEL_LIGHT,
    COLOR_TEXT_FG,
    P,
)


def open_summary_modal(ventana, summary: str, texto: str, last_file_path: str | None) -> None:
    win = ctk.CTkToplevel(ventana)
    win.title("Resumen de IA")
    win.geometry("720x760")
    win.configure(fg_color=COLOR_BG)
    win.transient(ventana)
    win.grab_set()

    head = ctk.CTkFrame(win, fg_color="transparent")
    head.pack(fill=tk.X, padx=20, pady=(16, 8))
    ctk.CTkLabel(
        head,
        text="Resumen de la transcripción",
        font=(FUENTES[0], 18, "bold"),
        text_color=P.text,
    ).pack(side=tk.LEFT)
    # The summary and the chat are persisted automatically; without this
    # there is no sign of it and the work looks unsaved.
    if last_file_path:
        ctk.CTkLabel(
            head,
            text="Guardado en Historial",
            font=(FUENTES[0], 11),
            text_color=COLOR_MUTED,
        ).pack(side=tk.RIGHT)

    card_box = ctk.CTkFrame(
        win,
        fg_color=COLOR_PANEL,
        corner_radius=RADIO["panel"],
        border_color=COLOR_BORDER,
        border_width=1,
    )
    card_box.pack(fill=tk.BOTH, expand=True, padx=20, pady=(0, 12))

    txt_resumen = ctk.CTkTextbox(
        card_box,
        fg_color=P.sunken,
        text_color=COLOR_TEXT_FG,
        font=(FUENTES[0], 12),
        corner_radius=8,
        border_width=0,
    )
    txt_resumen.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)
    txt_resumen.insert("1.0", summary)
    txt_resumen.configure(state="disabled")

    chat_card = ctk.CTkFrame(
        win,
        fg_color=COLOR_PANEL,
        corner_radius=RADIO["panel"],
        border_color=COLOR_BORDER,
        border_width=1,
    )
    chat_card.pack(fill=tk.BOTH, expand=True, padx=20, pady=(0, 12))
    TranscriptChatPanel(chat_card, texto, last_file_path).pack(
        fill=tk.BOTH, expand=True, padx=12, pady=12
    )

    btn_row = ctk.CTkFrame(win, fg_color="transparent")
    btn_row.pack(fill=tk.X, padx=20, pady=(0, 16))

    def copiar_resumen() -> None:
        win.clipboard_clear()
        win.clipboard_append(summary)
        show_info(win, "Copiado", "El resumen ha sido copiado al portapapeles.")

    ctk.CTkButton(
        btn_row,
        text="Copiar",
        font=(FUENTES[0], 12, "bold"),
        fg_color=COLOR_ACCENT,
        text_color=P.text,
        hover_color=COLOR_ACCENT_HOVER,
        width=100,
        height=36,
        corner_radius=8,
        command=copiar_resumen,
    ).pack(side=tk.LEFT)

    ctk.CTkButton(
        btn_row,
        text="Cerrar",
        font=(FUENTES[0], 12, "bold"),
        fg_color=COLOR_PANEL_LIGHT,
        text_color=COLOR_TEXT_FG,
        hover_color=COLOR_BORDER,
        width=80,
        height=36,
        corner_radius=8,
        command=win.destroy,
    ).pack(side=tk.RIGHT)


def run_files_summary(
    ventana,
    text_area,
    boton_resumir,
    archivo_procesando,
    frame_progress,
    spinner,
    get_last_file_path,
) -> None:
    texto = text_area.get("1.0", tk.END).strip()
    if not texto:
        show_warning(ventana, "Advertencia", "No hay texto para resumir.")
        return

    if not summarizer.is_configured():
        show_info(
            ventana,
            "Resumen no configurado",
            "Falta una clave Gemini o NVIDIA. Crea un archivo .env en la raíz del proyecto "
            "con tu clave para habilitar el resumen.",
        )
        return

    last_file_path = get_last_file_path()
    if last_file_path:
        record = config.repository.get(last_file_path)
        if record and record.summary and record.summary.strip():
            use_cached = ask_yes_no(
                ventana,
                "Resumen guardado",
                "Ya existe un resumen guardado para este archivo.\n\n"
                "¿Querés usar el resumen guardado? (sin costo)\n\n"
                "Seleccioná NO para regenerarlo con IA (consume API).",
            )
            if use_cached:
                open_summary_modal(ventana, record.summary, texto, last_file_path)
                return

    boton_resumir.configure(state="disabled")
    archivo_procesando.set("Resumiendo con IA...")
    frame_progress.pack(side=tk.TOP, fill=tk.X, pady=(10, 0))
    spinner.start()
    spinner.pack(side=tk.LEFT, padx=5)

    def clean_up_resumir() -> None:
        boton_resumir.configure(state="normal")
        archivo_procesando.set("")
        spinner.stop()
        spinner.pack_forget()
        frame_progress.pack_forget()

    def run() -> None:
        # A multi-hour recording is summarised tramo by tramo and can take
        # well over half a minute; without this the UI looks frozen.
        def progress_cb(message: str) -> None:
            ventana.after(0, lambda m=message: archivo_procesando.set(m))

        try:
            resumen = summarizer.summarize(texto, progress_cb=progress_cb)
            if last_file_path:
                config.repository.update_summary(last_file_path, resumen)
            ventana.after(
                0,
                lambda r=resumen: open_summary_modal(ventana, r, texto, last_file_path),
            )
        except Exception as exc:
            err_msg = str(exc)
            ventana.after(
                0,
                lambda msg=err_msg: show_error(
                    ventana, "Error de Resumen IA", f"No se pudo completar el resumen:\n\n{msg}"
                ),
            )
        finally:
            ventana.after(0, clean_up_resumir)

    threading.Thread(target=run, daemon=True).start()
