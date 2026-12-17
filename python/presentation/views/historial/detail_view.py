"""Construcción de la interfaz y panel de detalles de Historial."""

from __future__ import annotations

import tkinter as tk
import customtkinter as ctk

from design.tokens import FUENTES, ICONOS, RADIO
from ..spinner import Spinner
from .theme import (
    COLOR_ACCENT,
    COLOR_ACCENT_HOVER,
    COLOR_BORDER,
    COLOR_DANGER,
    COLOR_DANGER_SOFT,
    COLOR_GREEN,
    COLOR_MUTED,
    COLOR_PANEL,
    COLOR_PANEL_LIGHT,
    COLOR_TEXT_FG,
    P,
)


def build_historial_ui(frame) -> None:
    hdr = ctk.CTkFrame(frame, fg_color="transparent")
    hdr.pack(fill=tk.X, padx=24, pady=(20, 4))

    ctk.CTkLabel(
        hdr, text="Historial de transcripciones",
        font=(FUENTES[0], 22, "bold"), text_color=COLOR_TEXT_FG,
    ).pack(side=tk.LEFT, anchor=tk.W)

    frame.btn_refresh = ctk.CTkButton(
        hdr, text="↻   Actualizar", font=(FUENTES[0], 12, "bold"),
        fg_color=COLOR_PANEL_LIGHT, text_color=P.accent,
        hover_color=COLOR_BORDER, width=120, height=32, corner_radius=8,
        command=frame.load_history,
    )
    frame.btn_refresh.pack(side=tk.RIGHT)

    ctk.CTkLabel(
        frame, text="Revisá, exportá y generá resúmenes de tus transcripciones pasadas.",
        font=(FUENTES[0], 12), text_color=COLOR_MUTED,
    ).pack(anchor=tk.W, padx=24, pady=(0, 14))

    body = ctk.CTkFrame(frame, fg_color="transparent")
    body.pack(fill=tk.BOTH, expand=True, padx=24, pady=(0, 12))

    frame.left_col = ctk.CTkFrame(body, fg_color="transparent", width=260)
    frame.left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=False, padx=(0, 14))
    frame.left_col.pack_propagate(False)

    ctk.CTkLabel(
        frame.left_col, text="TRANSCRIPCIONES GUARDADAS",
        font=(FUENTES[0], 10, "bold"), text_color=P.accent,
    ).pack(anchor=tk.W, pady=(0, 6))

    frame.search_var = tk.StringVar()
    frame.search_var.trace_add("write", frame._on_search_change)

    frame.search_entry = ctk.CTkEntry(
        frame.left_col, placeholder_text="Buscar...", textvariable=frame.search_var,
        fg_color=P.sunken, border_color=COLOR_BORDER, text_color=P.text,
        height=32, corner_radius=RADIO["control"],
    )
    frame.search_entry.pack(fill=tk.X, pady=(0, 10))

    frame.card_scroll = ctk.CTkScrollableFrame(
        frame.left_col, fg_color=COLOR_PANEL, corner_radius=12,
        border_color=COLOR_BORDER, border_width=1,
        scrollbar_button_color=COLOR_BORDER,
        scrollbar_button_hover_color=COLOR_ACCENT,
    )
    frame.card_scroll.pack(fill=tk.BOTH, expand=True)

    frame.right_col = ctk.CTkFrame(body, fg_color="transparent")
    frame.right_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    frame.placeholder_frame = ctk.CTkFrame(
        frame.right_col, fg_color=COLOR_PANEL, corner_radius=RADIO["panel"],
        border_color=COLOR_BORDER, border_width=1,
    )
    frame.placeholder_frame.pack(fill=tk.BOTH, expand=True)

    ctk.CTkLabel(
        frame.placeholder_frame,
        text="\n\nSeleccioná una transcripción para ver sus detalles.",
        font=(FUENTES[0], 13, "bold"), text_color=P.accent, justify=tk.CENTER,
    ).pack(expand=True)

    frame.details_frame = ctk.CTkFrame(frame.right_col, fg_color="transparent")
    build_detail_ui(frame)


def build_detail_ui(frame) -> None:
    df = frame.details_frame

    dh = ctk.CTkFrame(df, fg_color="transparent")
    dh.pack(fill=tk.X, pady=(0, 10))

    frame.label_detail_title = ctk.CTkLabel(
        dh, text="", font=(FUENTES[0], 16, "bold"), text_color=COLOR_TEXT_FG, anchor=tk.W
    )
    frame.label_detail_title.pack(anchor=tk.W)

    frame.label_detail_meta1 = ctk.CTkLabel(
        dh, text="", font=(FUENTES[0], 11), text_color=COLOR_MUTED, anchor=tk.W
    )
    frame.label_detail_meta1.pack(anchor=tk.W, pady=(2, 0))

    frame.label_detail_meta2 = ctk.CTkLabel(
        dh, text="", font=(FUENTES[0], 11), text_color=COLOR_MUTED, anchor=tk.W
    )
    frame.label_detail_meta2.pack(anchor=tk.W)

    frame.player_frame = ctk.CTkFrame(
        df, fg_color=COLOR_PANEL, corner_radius=RADIO["panel"],
        border_color=COLOR_BORDER, border_width=1,
    )
    play_btn_frame = ctk.CTkFrame(frame.player_frame, fg_color="transparent")
    play_btn_frame.pack(side=tk.LEFT, padx=(12, 6), pady=8)

    frame.btn_play_history = ctk.CTkButton(
        play_btn_frame, text="", font=(ICONOS, 12, "bold"),
        fg_color=COLOR_ACCENT, text_color=P.text, hover_color=COLOR_ACCENT_HOVER,
        width=32, height=32, corner_radius=16, command=frame._play_pause_history,
    )
    frame.btn_play_history.pack()

    frame.btn_rewind_history = ctk.CTkButton(
        frame.player_frame, text="⏪", font=(FUENTES[0], 12),
        fg_color="transparent", text_color=COLOR_TEXT_FG, hover_color=COLOR_PANEL_LIGHT,
        width=32, height=32, corner_radius=16, command=lambda: frame._seek_history(-5),
    )
    frame.btn_rewind_history.pack(side=tk.LEFT, padx=4)

    frame.btn_forward_history = ctk.CTkButton(
        frame.player_frame, text="⏩", font=(FUENTES[0], 12),
        fg_color="transparent", text_color=COLOR_TEXT_FG, hover_color=COLOR_PANEL_LIGHT,
        width=32, height=32, corner_radius=16, command=lambda: frame._seek_history(5),
    )
    frame.btn_forward_history.pack(side=tk.LEFT, padx=4)

    frame.lbl_time_history = ctk.CTkLabel(
        frame.player_frame, text="00:00 / 00:00",
        font=(FUENTES[0], 11), text_color=COLOR_TEXT_FG,
    )
    frame.lbl_time_history.pack(side=tk.LEFT, padx=(12, 12))

    frame.slider_history = ctk.CTkSlider(
        frame.player_frame, from_=0, to=100,
        fg_color=P.sunken, progress_color=COLOR_ACCENT, button_color=COLOR_ACCENT,
        button_hover_color=COLOR_ACCENT_HOVER, height=14,
        command=frame._on_slider_change,
    )
    frame.slider_history.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 16))

    def on_slider_press(_event) -> None:
        frame._slider_dragging = True

    frame.slider_history.bind("<ButtonPress-1>", on_slider_press)
    frame.slider_history.bind("<ButtonRelease-1>", frame._on_slider_release)

    frame.split_details = ctk.CTkFrame(df, fg_color="transparent")
    frame.split_details.pack(fill=tk.BOTH, expand=True)

    frame.pane_text = ctk.CTkFrame(
        frame.split_details, fg_color=COLOR_PANEL, corner_radius=RADIO["panel"],
        border_color=COLOR_BORDER, border_width=1,
    )
    frame.pane_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))

    txt_hdr = ctk.CTkFrame(frame.pane_text, fg_color="transparent")
    txt_hdr.pack(fill=tk.X, padx=14, pady=(12, 4))
    ctk.CTkLabel(
        txt_hdr, text="TEXTO TRANSCRITO", font=(FUENTES[0], 10, "bold"), text_color=P.accent
    ).pack(side=tk.LEFT)
    frame.label_word_count = ctk.CTkLabel(
        txt_hdr, text="", font=(FUENTES[0], 10), text_color=COLOR_MUTED
    )
    frame.label_word_count.pack(side=tk.RIGHT)

    frame.txt_transcription = ctk.CTkTextbox(
        frame.pane_text, fg_color=P.sunken, text_color=COLOR_TEXT_FG,
        font=(FUENTES[0], 12), corner_radius=8, border_width=0,
    )
    frame.txt_transcription.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))

    frame.pane_summary = ctk.CTkFrame(
        frame.split_details, fg_color=COLOR_PANEL, corner_radius=RADIO["panel"],
        border_color=COLOR_BORDER, border_width=1,
    )
    frame.pane_summary.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0))

    sum_hdr = ctk.CTkFrame(frame.pane_summary, fg_color="transparent")
    sum_hdr.pack(fill=tk.X, padx=14, pady=(12, 4))
    ctk.CTkLabel(
        sum_hdr, text="RESUMEN IA · GEMINI", font=(FUENTES[0], 10, "bold"), text_color=P.warn
    ).pack(side=tk.LEFT)

    frame.summary_content_frame = ctk.CTkFrame(frame.pane_summary, fg_color="transparent")
    frame.summary_content_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 0))

    frame.txt_summary = ctk.CTkTextbox(
        frame.summary_content_frame, fg_color=P.sunken, text_color=COLOR_TEXT_FG,
        font=(FUENTES[0], 12), corner_radius=8, border_width=0,
    )
    frame.no_summary_frame = ctk.CTkFrame(
        frame.summary_content_frame, fg_color=P.sunken, corner_radius=RADIO["panel"]
    )
    frame.spinner = Spinner(
        frame.no_summary_frame, size=24, bg=P.sunken,
        accent_color=COLOR_ACCENT, muted_color=COLOR_PANEL,
    )
    frame.label_no_summary = ctk.CTkLabel(
        frame.no_summary_frame,
        text="Esta transcripción aún no tiene un resumen generado.",
        font=(FUENTES[0], 12), text_color=COLOR_MUTED, justify=tk.CENTER,
    )
    frame.label_no_summary.pack(pady=(20, 8), padx=20)

    frame.btn_gen_summary_inline = ctk.CTkButton(
        frame.no_summary_frame, text="Generar Resumen con IA",
        font=(FUENTES[0], 12, "bold"),
        fg_color=COLOR_ACCENT, text_color=P.text, hover_color=COLOR_ACCENT_HOVER,
        height=36, corner_radius=8, command=frame.generate_summary,
    )
    frame.btn_gen_summary_inline.pack(pady=(0, 20))

    frame.summary_indicator = ctk.CTkFrame(frame.pane_summary, fg_color="transparent")
    frame.dot_label = ctk.CTkLabel(
        frame.summary_indicator, text="●", font=(FUENTES[0], 9), text_color=COLOR_GREEN
    )
    frame.dot_label.pack(side=tk.LEFT, padx=(14, 4))
    frame.label_indicator_text = ctk.CTkLabel(
        frame.summary_indicator, text="", font=(FUENTES[0], 10), text_color=COLOR_MUTED
    )
    frame.label_indicator_text.pack(side=tk.LEFT)

    frame.action_row = ctk.CTkFrame(df, fg_color="transparent")
    frame.action_row.pack(fill=tk.X, pady=(10, 0))

    frame.btn_rename = ctk.CTkButton(
        frame.action_row, text="Renombrar", font=(FUENTES[0], 11, "bold"),
        fg_color=COLOR_PANEL_LIGHT, text_color=P.warn, hover_color=COLOR_BORDER,
        width=110, height=34, corner_radius=8, command=frame.rename_record,
    )
    frame.btn_rename.pack(side=tk.LEFT, padx=(0, 4))

    frame.btn_copy_text = ctk.CTkButton(
        frame.action_row, text="Copiar", font=(FUENTES[0], 11, "bold"),
        fg_color=COLOR_PANEL_LIGHT, text_color=P.accent, hover_color=COLOR_BORDER,
        width=90, height=34, corner_radius=8, command=frame.copy_transcription,
    )
    frame.btn_copy_text.pack(side=tk.LEFT, padx=(0, 4))

    frame.btn_copy_summary = ctk.CTkButton(
        frame.action_row, text="Resumen", font=(FUENTES[0], 11, "bold"),
        fg_color=COLOR_PANEL_LIGHT, text_color=P.warn, hover_color=COLOR_BORDER,
        width=100, height=34, corner_radius=8, command=frame.copy_summary,
    )
    frame.btn_copy_summary.pack(side=tk.LEFT, padx=(0, 4))

    frame.btn_export = ctk.CTkButton(
        frame.action_row, text="Exportar", font=(FUENTES[0], 11, "bold"),
        fg_color=COLOR_PANEL_LIGHT, text_color=P.accent, hover_color=COLOR_BORDER,
        width=100, height=34, corner_radius=8, command=frame.export_transcription,
    )
    frame.btn_export.pack(side=tk.LEFT, padx=(0, 4))

    frame.btn_delete = ctk.CTkButton(
        frame.action_row, text="Eliminar", font=(FUENTES[0], 11, "bold"),
        fg_color="transparent", text_color=COLOR_DANGER,
        hover_color=COLOR_DANGER_SOFT, border_width=1, border_color=COLOR_BORDER,
        width=110, height=34, corner_radius=8, command=frame.delete_record,
    )
    frame.btn_delete.pack(side=tk.RIGHT)

    frame.label_status = ctk.CTkLabel(
        frame.action_row, text="", font=(FUENTES[0], 11), text_color=COLOR_MUTED
    )
    frame.label_status.pack(side=tk.RIGHT, padx=(0, 8))
