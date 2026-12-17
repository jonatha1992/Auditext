"""Controles de idioma, botones de acción y barra de progreso de Archivos."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
import customtkinter as ctk

from config import idiomas
from design.tokens import FUENTES, RADIO
from presentation.controllers.funcionalidad import (
    borrar_archivo,
    exportar_transcripcion,
    iniciar_transcripcion_thread,
    limpiar,
    seleccionar_archivos,
)
from ..spinner import Spinner
from ..tooltip import Tooltip
from .files_summary import run_files_summary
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


def activar_boton_borrar(event, boton_borrar) -> None:
    if event.widget.curselection():
        boton_borrar.configure(state="normal")
    else:
        boton_borrar.configure(state="disabled")


def borrar_y_actualizar(lista_archivos, lista_archivos_paths, boton_borrar) -> None:
    if borrar_archivo(lista_archivos, lista_archivos_paths):
        boton_borrar.configure(state="disabled")


def build_files_controls(ventana, view_archivos, state: dict) -> dict:
    lista_archivos = state["lista_archivos"]
    lista_archivos_paths = state["lista_archivos_paths"]
    text_area = state["text_area"]
    archivo_procesando = state["archivo_procesando"]
    transcripcion_resultado = state["transcripcion_resultado"]
    diarizar_var = state["diarizar_var"]
    timestamps_var = state["timestamps_var"]
    actualizar_vista_lista = state["actualizar_vista_lista"]
    on_file_done = state["on_file_done"]
    get_last_file_path = state["get_last_file_path"]

    card_options = ctk.CTkFrame(
        view_archivos, fg_color=COLOR_PANEL, corner_radius=RADIO["panel"],
        border_color=COLOR_BORDER, border_width=1,
    )
    card_options.pack(fill=tk.X, padx=24, pady=6)

    idioma_values = list(idiomas.keys())
    label_entrada = ctk.CTkLabel(
        card_options, text="IDIOMA DE ENTRADA", font=(FUENTES[0], 9, "bold"), text_color=P.accent
    )
    label_entrada.grid(row=0, column=0, padx=(16, 4), pady=(8, 2), sticky=tk.W)
    combobox_idioma_entrada = ctk.CTkComboBox(
        card_options, values=idioma_values, state="readonly", width=140,
        fg_color=COLOR_PANEL_LIGHT, border_color=COLOR_BORDER, button_color=COLOR_BORDER,
        button_hover_color=COLOR_PANEL_LIGHT, dropdown_fg_color=COLOR_PANEL,
        dropdown_text_color=COLOR_TEXT_FG, dropdown_hover_color=COLOR_ACCENT,
    )
    combobox_idioma_entrada.set("Spanish")
    combobox_idioma_entrada.grid(row=1, column=0, padx=(16, 12), pady=(0, 12), sticky=tk.W)

    label_salida = ctk.CTkLabel(
        card_options, text="IDIOMA DE SALIDA", font=(FUENTES[0], 9, "bold"), text_color=P.accent
    )
    label_salida.grid(row=0, column=1, padx=(4, 4), pady=(8, 2), sticky=tk.W)
    combobox_idioma_salida = ctk.CTkComboBox(
        card_options, values=idioma_values, state="readonly", width=140,
        fg_color=COLOR_PANEL_LIGHT, border_color=COLOR_BORDER, button_color=COLOR_BORDER,
        button_hover_color=COLOR_PANEL_LIGHT, dropdown_fg_color=COLOR_PANEL,
        dropdown_text_color=COLOR_TEXT_FG, dropdown_hover_color=COLOR_ACCENT,
    )
    combobox_idioma_salida.set("Spanish")
    combobox_idioma_salida.grid(row=1, column=1, padx=(4, 12), pady=(0, 12), sticky=tk.W)

    check_timestamps = ctk.CTkCheckBox(
        card_options, text="⏱  Incluir marcas de tiempo", variable=timestamps_var,
        font=(FUENTES[0], 12), text_color=P.warn, fg_color=COLOR_ACCENT,
        hover_color=COLOR_ACCENT_HOVER, border_color=COLOR_BORDER,
    )
    check_timestamps.grid(row=1, column=2, padx=(32, 16), pady=(4, 12), sticky=tk.E)
    card_options.grid_columnconfigure(2, weight=1)

    buttons_frame = ctk.CTkFrame(view_archivos, fg_color="transparent")
    buttons_frame.pack(fill=tk.X, padx=24, pady=6)

    def on_seleccionar() -> None:
        seleccionar_archivos(lista_archivos, lista_archivos_paths)
        actualizar_vista_lista()

    def on_borrar() -> None:
        borrar_y_actualizar(lista_archivos, lista_archivos_paths, boton_borrar)
        actualizar_vista_lista()

    boton_seleccionar = ctk.CTkButton(
        buttons_frame, text="Seleccionar", font=(FUENTES[0], 12, "bold"),
        fg_color=COLOR_PANEL_LIGHT, text_color=P.accent, hover_color=COLOR_BORDER,
        width=120, height=36, corner_radius=8, command=on_seleccionar,
    )
    boton_seleccionar.pack(side=tk.LEFT, padx=(0, 8))

    boton_borrar = ctk.CTkButton(
        buttons_frame, text="Borrar", font=(FUENTES[0], 12, "bold"),
        fg_color=COLOR_PANEL_LIGHT, text_color=P.danger, hover_color="#3D1D1D",
        width=90, height=36, corner_radius=8, state="disabled", command=on_borrar,
    )
    boton_borrar.pack(side=tk.LEFT, padx=(0, 8))

    frame_progress = ctk.CTkFrame(view_archivos, fg_color="transparent")
    frame_status_info = ctk.CTkFrame(frame_progress, fg_color="transparent")
    frame_status_info.pack(pady=4)

    spinner = Spinner(
        frame_status_info, size=20, bg=COLOR_BG, accent_color=COLOR_ACCENT, muted_color=COLOR_MUTED
    )
    ctk.CTkLabel(
        frame_status_info, textvariable=archivo_procesando,
        font=(FUENTES[0], 12), text_color=COLOR_MUTED,
    ).pack(side=tk.LEFT)

    progress_bar = ttk.Progressbar(
        frame_progress, orient="horizontal", mode="determinate",
        style="Archivos.Horizontal.TProgressbar",
    )
    progress_bar.pack_forget()

    boton_transcribir = ctk.CTkButton(
        buttons_frame, text="Transcribir", font=(FUENTES[0], 12, "bold"),
        fg_color=COLOR_ACCENT, text_color=P.text, hover_color=COLOR_ACCENT_HOVER,
        width=120, height=36, corner_radius=8,
        command=lambda: iniciar_transcripcion_thread(
            lista_archivos, text_area, archivo_procesando, lista_archivos_paths,
            transcripcion_resultado, progress_bar, ventana, boton_transcribir,
            combobox_idioma_entrada, combobox_idioma_salida, diarizar_var,
            marcas_tiempo_var=timestamps_var, spinner=spinner,
            frame_progress=frame_progress, on_file_done=on_file_done,
        ),
    )
    boton_transcribir.pack(side=tk.LEFT, padx=(0, 8))

    boton_resumir = ctk.CTkButton(
        buttons_frame, text="Resumir", font=(FUENTES[0], 12, "bold"),
        fg_color=COLOR_PANEL_LIGHT, text_color=P.warn, hover_color=COLOR_BORDER,
        width=100, height=36, corner_radius=8,
        command=lambda: run_files_summary(
            ventana, text_area, boton_resumir, archivo_procesando,
            frame_progress, spinner, get_last_file_path,
        ),
    )
    boton_resumir.pack(side=tk.LEFT, padx=(0, 8))

    boton_exportar = ctk.CTkButton(
        buttons_frame, text="Exportar", font=(FUENTES[0], 12, "bold"),
        fg_color=COLOR_PANEL_LIGHT, text_color=P.accent, hover_color=COLOR_BORDER,
        width=100, height=36, corner_radius=8,
        command=lambda: exportar_transcripcion(text_area.get("1.0", tk.END)),
    )
    boton_exportar.pack(side=tk.RIGHT, padx=(8, 0))

    boton_limpiar = ctk.CTkButton(
        buttons_frame, text="Limpiar", font=(FUENTES[0], 12, "bold"),
        fg_color=COLOR_PANEL_LIGHT, text_color=P.warn, hover_color=COLOR_BORDER,
        width=90, height=36, corner_radius=8, command=lambda: limpiar(text_area),
    )
    boton_limpiar.pack(side=tk.RIGHT)

    Tooltip(boton_seleccionar, "Abrí el explorador de archivos para agregar audios MP3, WAV, M4A o FLAC a la cola de transcripción.")
    Tooltip(boton_borrar, "Eliminá el archivo seleccionado de la lista (no borra el archivo del disco).")
    Tooltip(boton_transcribir, "Iniciá la transcripción del archivo seleccionado usando el modelo Whisper offline. Podés detenerlo en cualquier momento.")
    Tooltip(boton_resumir, "Generá un resumen con IA (Gemini) del texto transcrito que aparece en el área de texto. Necesita conexión a internet.")
    Tooltip(boton_exportar, "Guardá el texto transcrito como archivo .txt, documento de Word (.docx) o subtítulos (.srt, .vtt).")
    Tooltip(boton_limpiar, "Limpiá el área de texto de transcripciones anteriores.")
    Tooltip(check_timestamps, "Inserta marcas de tiempo [MM:SS - MM:SS] al inicio de cada segmento transcrito.")

    lista_archivos.bind(
        "<<ListboxSelect>>", lambda event: activar_boton_borrar(event, boton_borrar)
    )

    return {
        "card_options": card_options,
        "label_entrada": label_entrada,
        "combobox_idioma_entrada": combobox_idioma_entrada,
        "label_salida": label_salida,
        "combobox_idioma_salida": combobox_idioma_salida,
        "check_timestamps": check_timestamps,
        "buttons_frame": buttons_frame,
        "boton_seleccionar": boton_seleccionar,
        "boton_borrar": boton_borrar,
        "boton_transcribir": boton_transcribir,
        "boton_resumir": boton_resumir,
        "boton_exportar": boton_exportar,
        "boton_limpiar": boton_limpiar,
        "spinner": spinner,
        "frame_progress": frame_progress,
        "progress_bar": progress_bar,
    }
