"""Construcción de la interfaz y layout responsivo de Transcripción en vivo."""

from __future__ import annotations

import tkinter as tk
import customtkinter as ctk
import soundcard as sc

from design.tokens import FUENTES, OSCURO, RADIO
from infrastructure.services.live_transcriber import (
    LANGUAGES,
    WHOLE_SYSTEM_LABEL,
    detect_system_language,
)
from ..spinner import Spinner

P = OSCURO


def build_live_ui(frame) -> None:
    header = ctk.CTkFrame(frame, fg_color="transparent")
    header.pack(fill=tk.X, padx=24, pady=(20, 10))

    ctk.CTkLabel(
        header, text="Transcripción en vivo",
        font=(FUENTES[0], 22, "bold"), text_color=P.text,
    ).pack(side=tk.LEFT)

    frame.status_badge = ctk.CTkFrame(
        header, fg_color=P.surface, corner_radius=RADIO["panel"],
        height=28, border_width=1, border_color=P.line,
    )
    frame.status_badge.pack(side=tk.RIGHT, padx=5)
    frame.status_badge.pack_propagate(False)

    frame.spinner = Spinner(
        frame.status_badge, size=14, bg=P.surface, accent_color=P.accent, muted_color=P.line
    )
    frame.status_label = ctk.CTkLabel(
        frame.status_badge, text="●  Inactivo", font=(FUENTES[0], 11, "bold"), text_color=P.muted
    )
    frame.status_label.pack(side=tk.LEFT, padx=(12, 12), pady=0)

    subtitle_frame = ctk.CTkFrame(frame, fg_color="transparent")
    subtitle_frame.pack(fill=tk.X, padx=24)
    ctk.CTkLabel(
        subtitle_frame, text="Capturá el audio del sistema o micrófono en tiempo real.",
        font=(FUENTES[0], 12), text_color=P.muted,
    ).pack(anchor=tk.W)

    toolbar = ctk.CTkFrame(frame, fg_color="transparent")
    toolbar.pack(fill=tk.X, padx=24, pady=(12, 8))

    frame.toggle_btn = ctk.CTkButton(
        toolbar, text="Iniciar", font=(FUENTES[0], 12, "bold"),
        fg_color=P.accent, text_color=P.on_accent, text_color_disabled=P.text,
        hover_color=P.accent_hover, width=110, height=36, corner_radius=8,
        command=frame._toggle,
    )
    frame.toggle_btn.pack(side=tk.LEFT)

    frame.btn_save = ctk.CTkButton(
        toolbar, text="Guardar", font=(FUENTES[0], 12, "bold"),
        fg_color=P.surface, text_color=P.accent, hover_color=P.surface,
        width=90, height=36, corner_radius=8, command=frame._save,
    )
    frame.btn_save.pack(side=tk.LEFT, padx=(8, 0))

    frame.btn_clear = ctk.CTkButton(
        toolbar, text="Limpiar", font=(FUENTES[0], 12, "bold"),
        fg_color=P.surface, text_color=P.warn, hover_color=P.surface,
        width=90, height=36, corner_radius=8, command=frame._clear,
    )
    frame.btn_clear.pack(side=tk.LEFT, padx=(8, 0))

    frame.summary_btn = ctk.CTkButton(
        toolbar, text="Resumir", font=(FUENTES[0], 12, "bold"),
        fg_color=P.surface, text_color=P.warn, hover_color=P.surface,
        width=100, height=36, corner_radius=8, command=frame._summarize,
    )
    frame.summary_btn.pack(side=tk.LEFT, padx=(8, 0))

    frame.btn_open_folder = ctk.CTkButton(
        toolbar, text="Grabaciones", font=(FUENTES[0], 12, "bold"),
        fg_color=P.surface, text_color=P.accent, hover_color=P.surface,
        width=120, height=36, corner_radius=8, command=frame._open_recordings_folder,
    )
    frame.btn_open_folder.pack(side=tk.LEFT, padx=(8, 0))

    card_config = ctk.CTkFrame(
        frame, fg_color=P.surface, corner_radius=RADIO["panel"],
        border_color=P.line, border_width=1,
    )
    card_config.pack(fill=tk.X, padx=24, pady=6)

    frame.label_fuente = ctk.CTkLabel(
        card_config, text="FUENTE", font=(FUENTES[0], 9, "bold"), text_color=P.accent
    )
    frame.label_fuente.grid(row=0, column=0, padx=(16, 4), pady=(8, 2), sticky=tk.W)

    try:
        default_dev = sc.default_speaker().name
    except Exception:
        default_dev = ""
    frame._device_name = default_dev
    frame._source_map = {}
    frame.source_var = tk.StringVar()

    frame.source_combo = ctk.CTkComboBox(
        card_config, values=[WHOLE_SYSTEM_LABEL], state="readonly", width=320,
        fg_color=P.surface, border_color=P.line, button_color=P.line,
        dropdown_fg_color=P.surface, dropdown_text_color=P.text,
        dropdown_hover_color=P.accent, variable=frame.source_var,
    )
    frame.source_combo.grid(row=1, column=0, padx=(16, 8), pady=(0, 12), sticky=tk.W)

    frame.btn_refresh = ctk.CTkButton(
        card_config, text="↻", font=(FUENTES[0], 13, "bold"),
        fg_color=P.surface, text_color=P.text, hover_color=P.line,
        width=36, height=28, corner_radius=8, command=frame._refresh_sources,
    )
    frame.btn_refresh.grid(row=1, column=1, padx=(0, 12), pady=(0, 12), sticky=tk.W)

    frame.label_idioma = ctk.CTkLabel(
        card_config, text="IDIOMA", font=(FUENTES[0], 9, "bold"), text_color=P.accent
    )
    frame.label_idioma.grid(row=0, column=2, padx=(8, 4), pady=(8, 2), sticky=tk.W)

    sys_lang = detect_system_language()
    default_lang = next((label for label, code in LANGUAGES.items() if code == sys_lang), "Auto")
    frame.lang_var = tk.StringVar(value=default_lang)

    frame.lang_combo = ctk.CTkComboBox(
        card_config, values=list(LANGUAGES.keys()), state="readonly", width=110,
        fg_color=P.surface, border_color=P.line, button_color=P.line,
        dropdown_fg_color=P.surface, dropdown_text_color=P.text,
        dropdown_hover_color=P.accent, variable=frame.lang_var,
    )
    frame.lang_combo.grid(row=1, column=2, padx=(8, 12), pady=(0, 12), sticky=tk.W)

    frame.translate_check = ctk.CTkCheckBox(
        card_config, text="Traducir a Inglés", variable=frame.translate_var,
        font=(FUENTES[0], 12), text_color=P.text,
        fg_color=P.accent, hover_color=P.accent_hover, border_color=P.line,
    )
    frame.translate_check.grid(row=0, column=3, rowspan=2, padx=(24, 16), pady=12, sticky=tk.E)

    rec_frame = ctk.CTkFrame(card_config, fg_color=P.surface)
    rec_frame.grid(row=0, column=4, rowspan=2, padx=(0, 16), pady=12, sticky=tk.E)

    frame.record_check = ctk.CTkCheckBox(
        rec_frame, text="⏺ Grabar audio", variable=frame.record_var,
        font=(FUENTES[0], 12), text_color=P.danger,
        fg_color=P.danger, hover_color=P.danger, border_color=P.line,
    )
    frame.record_check.pack(anchor=tk.W)

    frame.btn_change_folder = ctk.CTkButton(
        rec_frame, text="Cambiar carpeta", font=(FUENTES[0], 11),
        fg_color="transparent", text_color=P.accent, hover_color=P.surface,
        width=130, height=20, corner_radius=6, command=frame._choose_folder,
    )
    frame.btn_change_folder.pack(anchor=tk.W, pady=(4, 0))

    card_config.grid_columnconfigure(3, weight=0)
    card_config.grid_columnconfigure(4, weight=1)

    _bind_responsive_layout(frame, card_config, rec_frame, toolbar)

    frame.wave_card = ctk.CTkFrame(
        frame, fg_color=P.surface, corner_radius=RADIO["panel"],
        border_color=P.line, border_width=1,
    )
    frame.wave_card.pack(fill=tk.X, padx=24, pady=6)

    frame.wave_canvas = tk.Canvas(frame.wave_card, bg=P.sunken, highlightthickness=0, height=70)
    frame.wave_canvas.pack(fill=tk.X, padx=12, pady=(12, 6))

    frame.bar_ids = []
    frame.num_bars = 60
    frame.bar_width = 5
    frame.bar_gap = 3
    frame.is_animating = False

    frame.path_label = ctk.CTkLabel(
        frame.wave_card, text=f"Pulsá Iniciar para comenzar\n{frame.out_dir}",
        font=(FUENTES[0], 11), text_color=P.muted, justify=tk.CENTER,
    )
    frame.path_label.pack(pady=(4, 10))

    text_card = ctk.CTkFrame(
        frame, fg_color=P.surface, corner_radius=RADIO["panel"],
        border_color=P.line, border_width=1,
    )
    text_card.pack(fill=tk.BOTH, expand=True, padx=24, pady=(6, 16))

    text_hdr = ctk.CTkFrame(text_card, fg_color="transparent")
    text_hdr.pack(fill=tk.X, padx=14, pady=(10, 0))
    ctk.CTkLabel(
        text_hdr, text="TRANSCRIPCIÓN EN VIVO",
        font=(FUENTES[0], 9, "bold"), text_color=P.accent,
    ).pack(side=tk.LEFT)

    frame.output = ctk.CTkTextbox(
        text_card, fg_color=P.sunken, text_color=P.text,
        font=(FUENTES[0], 12), corner_radius=8, border_width=0,
    )
    frame.output.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)


def _bind_responsive_layout(frame, card_config, rec_frame, toolbar) -> None:
    frame.last_live_width = [0]
    frame._resize_after_id = None
    toolbar_btns = (
        frame.toggle_btn,
        frame.btn_save,
        frame.btn_clear,
        frame.summary_btn,
        frame.btn_open_folder,
    )
    config_controls = (
        frame.label_fuente,
        frame.source_combo,
        frame.btn_refresh,
        frame.label_idioma,
        frame.lang_combo,
        frame.translate_check,
        rec_frame,
    )

    def apply_live_layout(new_w: int) -> None:
        frame._resize_after_id = None
        if new_w == frame.last_live_width[0]:
            return
        frame.last_live_width[0] = new_w

        for widget in config_controls:
            widget.grid_forget()

        if new_w < 800:
            frame.label_fuente.grid(row=0, column=0, padx=16, pady=(8, 2), sticky=tk.W)
            frame.source_combo.grid(row=1, column=0, padx=(16, 8), pady=(0, 6), sticky=tk.W)
            frame.btn_refresh.grid(row=1, column=1, padx=(0, 16), pady=(0, 6), sticky=tk.W)
            frame.label_idioma.grid(row=2, column=0, padx=16, pady=(6, 2), sticky=tk.W)
            frame.lang_combo.grid(row=3, column=0, padx=16, pady=(0, 6), sticky=tk.W)
            frame.translate_check.grid(row=4, column=0, columnspan=2, padx=16, pady=(4, 4), sticky=tk.W)
            rec_frame.grid(row=5, column=0, columnspan=2, padx=16, pady=(4, 12), sticky=tk.W)

            for col, weight in ((0, 1), (1, 0), (2, 0), (3, 0), (4, 0)):
                card_config.grid_columnconfigure(col, weight=weight)

            for btn in toolbar_btns:
                btn.pack_forget()
            frame.toggle_btn.grid(row=0, column=1, padx=6, pady=4)
            frame.btn_save.grid(row=0, column=2, padx=6, pady=4)
            frame.btn_clear.grid(row=0, column=3, padx=6, pady=4)
            frame.summary_btn.grid(row=1, column=1, padx=6, pady=4)
            frame.btn_open_folder.grid(row=1, column=2, columnspan=2, padx=6, pady=4)

            for col, weight in ((0, 1), (1, 0), (2, 0), (3, 0), (4, 1)):
                toolbar.grid_columnconfigure(col, weight=weight)
        else:
            frame.label_fuente.grid(row=0, column=0, padx=(16, 4), pady=(8, 2), sticky=tk.W)
            frame.source_combo.grid(row=1, column=0, padx=(16, 8), pady=(0, 12), sticky=tk.W)
            frame.btn_refresh.grid(row=1, column=1, padx=(0, 12), pady=(0, 12), sticky=tk.W)
            frame.label_idioma.grid(row=0, column=2, padx=(8, 4), pady=(8, 2), sticky=tk.W)
            frame.lang_combo.grid(row=1, column=2, padx=(8, 12), pady=(0, 12), sticky=tk.W)
            frame.translate_check.grid(row=0, column=3, rowspan=2, padx=(24, 16), pady=12, sticky=tk.E)
            rec_frame.grid(row=0, column=4, rowspan=2, padx=(0, 16), pady=12, sticky=tk.E)

            for col, weight in ((0, 0), (1, 0), (2, 0), (3, 0), (4, 1)):
                card_config.grid_columnconfigure(col, weight=weight)

            for btn in toolbar_btns:
                btn.grid_forget()
            frame.toggle_btn.pack(side=tk.LEFT)
            frame.btn_save.pack(side=tk.LEFT, padx=(8, 0))
            frame.btn_clear.pack(side=tk.LEFT, padx=(8, 0))
            frame.summary_btn.pack(side=tk.LEFT, padx=(8, 0))
            frame.btn_open_folder.pack(side=tk.LEFT, padx=(8, 0))

            for col in range(5):
                toolbar.grid_columnconfigure(col, weight=0)

    def on_live_configure(event) -> None:
        if event.widget != frame:
            return
        new_w = event.width
        if new_w < 400:
            return
        if frame._resize_after_id is not None:
            frame.after_cancel(frame._resize_after_id)
        frame._resize_after_id = frame.after(150, lambda w=new_w: apply_live_layout(w))

    frame.bind("<Configure>", on_live_configure)
