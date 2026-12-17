"""Construcción de la pestaña Archivos: cola de audios, texto, opciones y acciones."""

from __future__ import annotations

import tkinter as tk
import webbrowser
import customtkinter as ctk

from config import logger
from design.tokens import FUENTES, ICONOS, RADIO
from presentation.controllers.funcionalidad import seleccionar_archivos
from .files_controls import (
    activar_boton_borrar,
    borrar_y_actualizar,
    build_files_controls,
)
from .files_layout import bind_responsive_layout
from .files_player import build_player_card
from .theme import (
    COLOR_ACCENT,
    COLOR_BORDER,
    COLOR_MUTED,
    COLOR_PANEL,
    COLOR_PANEL_LIGHT,
    COLOR_TEXT_FG,
    P,
)

__all__ = ["activar_boton_borrar", "borrar_y_actualizar", "build_files_view"]


def build_files_view(ventana, right_content) -> tuple[ctk.CTkFrame, dict]:
    archivo_procesando = tk.StringVar()
    lista_archivos_paths: dict[str, str] = {}
    transcripcion_resultado = ""
    diarizar_var = tk.BooleanVar(master=ventana, value=False)
    timestamps_var = tk.BooleanVar(master=ventana, value=True)
    last_file_path: list[str | None] = [None]

    def on_file_done(fp: str) -> None:
        last_file_path[0] = fp

    view_archivos = ctk.CTkFrame(right_content, corner_radius=0, fg_color="transparent")
    view_archivos.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    header_frame = ctk.CTkFrame(view_archivos, fg_color="transparent")
    header_frame.pack(fill=tk.X, padx=24, pady=(20, 10))

    ctk.CTkLabel(
        header_frame,
        text="Transcripción de archivos",
        font=(FUENTES[0], 22, "bold"),
        text_color=COLOR_TEXT_FG,
    ).pack(anchor=tk.W)

    ctk.CTkLabel(
        header_frame,
        text="Seleccioná uno o más audios y convertilos en texto offline.",
        font=(FUENTES[0], 12),
        text_color=COLOR_MUTED,
    ).pack(anchor=tk.W, pady=(2, 0))

    columns_frame = ctk.CTkFrame(view_archivos, fg_color="transparent")
    columns_frame.pack(fill=tk.BOTH, expand=True, padx=24, pady=8)

    left_col = ctk.CTkFrame(columns_frame, fg_color="transparent", width=340)
    left_col.pack_propagate(False)
    left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=False, padx=(0, 12))

    ctk.CTkLabel(
        left_col, text="LISTA DE ARCHIVOS", font=(FUENTES[0], 10, "bold"), text_color=P.accent
    ).pack(anchor=tk.W, pady=(0, 6))

    card_listbox = ctk.CTkFrame(
        left_col,
        fg_color=COLOR_PANEL,
        corner_radius=RADIO["panel"],
        border_color=COLOR_BORDER,
        border_width=1,
    )
    card_listbox.pack(fill=tk.BOTH, expand=True)

    dnd_frame = ctk.CTkFrame(
        card_listbox,
        fg_color=COLOR_PANEL_LIGHT,
        corner_radius=RADIO["panel"],
        border_width=1,
        border_color=COLOR_BORDER,
        cursor="hand2",
    )
    dnd_content = ctk.CTkFrame(dnd_frame, fg_color="transparent")
    dnd_content.pack(expand=True)

    lista_archivos = tk.Listbox(
        card_listbox,
        selectmode=tk.EXTENDED,
        bg=P.sunken,
        fg=COLOR_TEXT_FG,
        selectbackground=COLOR_ACCENT,
        selectforeground=P.text,
        relief=tk.FLAT,
        borderwidth=0,
        highlightthickness=0,
        font=(FUENTES[0], 10),
        activestyle="none",
    )
    scrollbar_listbox = ctk.CTkScrollbar(
        card_listbox, orientation="vertical", command=lista_archivos.yview
    )
    lista_archivos.config(yscrollcommand=scrollbar_listbox.set)

    def actualizar_vista_lista() -> None:
        if lista_archivos.size() == 0:
            lista_archivos.pack_forget()
            scrollbar_listbox.pack_forget()
            dnd_frame.pack_forget()
            dnd_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)
        else:
            dnd_frame.pack_forget()
            lista_archivos.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(12, 0), pady=12)
            scrollbar_listbox.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 12), pady=12)

    seleccionar_lock = [False]

    def on_dnd_click(_event=None):
        if seleccionar_lock[0]:
            return "break"
        seleccionar_lock[0] = True
        seleccionar_archivos(lista_archivos, lista_archivos_paths)
        actualizar_vista_lista()
        ventana.after(600, lambda: seleccionar_lock.__setitem__(0, False))
        return "break"

    for dnd_widget in (
        dnd_frame,
        dnd_content,
        ctk.CTkLabel(dnd_content, text="", font=(ICONOS, 22), text_color=P.accent),
        ctk.CTkLabel(dnd_content, text="Arrastra tus audios aquí", font=(FUENTES[0], 12, "bold"), text_color=COLOR_TEXT_FG),
        ctk.CTkLabel(dnd_content, text="o usa Seleccionar", font=(FUENTES[0], 12, "bold"), text_color=P.accent),
        ctk.CTkLabel(dnd_content, text="MP3  •  WAV  •  M4A  •  FLAC", font=(FUENTES[0], 9), text_color=COLOR_MUTED),
    ):
        dnd_widget.bind("<Button-1>", on_dnd_click)
    dnd_labels = dnd_content.winfo_children()
    dnd_labels[0].pack(pady=(12, 2))
    dnd_labels[1].pack(pady=1)
    dnd_labels[2].pack(pady=1)
    dnd_labels[3].pack(pady=(2, 12))
    actualizar_vista_lista()

    right_col = ctk.CTkFrame(columns_frame, fg_color="transparent")
    right_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(12, 0))

    right_col_header = ctk.CTkFrame(right_col, fg_color="transparent")
    right_col_header.pack(fill=tk.X, pady=(0, 6))

    ctk.CTkLabel(
        right_col_header, text="TRANSCRIPCIÓN", font=(FUENTES[0], 10, "bold"), text_color=P.accent
    ).pack(side=tk.LEFT)

    label_palabras = ctk.CTkLabel(
        right_col_header, text="0 palabras", font=(FUENTES[0], 10), text_color=COLOR_MUTED
    )
    label_palabras.pack(side=tk.RIGHT)

    card_text = ctk.CTkFrame(
        right_col,
        fg_color=COLOR_PANEL,
        corner_radius=RADIO["panel"],
        border_color=COLOR_BORDER,
        border_width=1,
    )
    card_text.pack(fill=tk.BOTH, expand=True)

    text_area = ctk.CTkTextbox(
        card_text,
        fg_color=P.sunken,
        text_color=COLOR_TEXT_FG,
        font=(FUENTES[0], 12),
        wrap="word",
        corner_radius=8,
        border_width=0,
    )
    text_area.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)

    def update_word_count(event=None) -> None:
        try:
            content = text_area.get("1.0", "end-1c").strip()
            words = len(content.split()) if content else 0
            label_palabras.configure(text=f"{words} palabras")
            if event:
                text_area._textbox.edit_modified(False)
        except tk.TclError:
            return

    text_area.bind("<KeyRelease>", update_word_count)
    try:
        text_area._textbox.bind("<<Modified>>", update_word_count)
    except tk.TclError:
        logger.debug("No se pudo enlazar <<Modified>> en text_area")

    controls = build_files_controls(
        ventana,
        view_archivos,
        {
            "lista_archivos": lista_archivos,
            "lista_archivos_paths": lista_archivos_paths,
            "text_area": text_area,
            "archivo_procesando": archivo_procesando,
            "transcripcion_resultado": transcripcion_resultado,
            "diarizar_var": diarizar_var,
            "timestamps_var": timestamps_var,
            "actualizar_vista_lista": actualizar_vista_lista,
            "on_file_done": on_file_done,
            "get_last_file_path": lambda: last_file_path[0],
        },
    )
    player_widgets = build_player_card(ventana, view_archivos, lista_archivos, lista_archivos_paths)

    frame_creditos = ctk.CTkFrame(view_archivos, fg_color="transparent")
    frame_creditos.pack(side=tk.BOTTOM, pady=8)

    def abrir_web(_event=None) -> None:
        try:
            webbrowser.open_new("https://tecnofuision-it.web.app/")
        except webbrowser.Error:
            logger.warning("No se pudo abrir el sitio web", exc_info=True)

    label_creditos = ctk.CTkLabel(
        frame_creditos,
        text="© 2026 - AudioText v2.0 - tecnofusion.it",
        font=("Segoe UI", 10, "underline"),
        text_color=COLOR_MUTED,
        cursor="hand2",
    )
    label_creditos.bind("<Button-1>", abrir_web)
    label_creditos.bind("<Enter>", lambda _e: label_creditos.configure(text_color=COLOR_ACCENT))
    label_creditos.bind("<Leave>", lambda _e: label_creditos.configure(text_color=COLOR_MUTED))
    label_creditos.pack()

    bind_responsive_layout(
        ventana,
        view_archivos,
        {
            "columns_frame": columns_frame,
            "left_col": left_col,
            "right_col": right_col,
            **controls,
        },
    )

    return view_archivos, {
        "lista_archivos": lista_archivos,
        "text_area": text_area,
        "progress_bar": controls["progress_bar"],
        "combobox_idioma_entrada": controls["combobox_idioma_entrada"],
        "combobox_idioma_salida": controls["combobox_idioma_salida"],
        "boton_transcribir": controls["boton_transcribir"],
        "archivo_procesando": archivo_procesando,
        "lista_archivos_paths": lista_archivos_paths,
        "transcripcion_resultado": transcripcion_resultado,
        "spinner": controls["spinner"],
        "frame_progress": controls["frame_progress"],
        **player_widgets,
    }
