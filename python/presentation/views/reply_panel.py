"""Panel de respuesta en dos columnas para Resolver/Entrevista/Práctica (#41104)."""
from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from typing import Callable

import customtkinter as ctk

from design.tokens import FUENTES, ICONOS, OSCURO as P, RADIO

_MAIN_FONT = ("Segoe UI Semibold", 22)
_DETAIL_FONT = (FUENTES[0], 14)
_MAIN_PAD = 22
_SIDE_PAD = 16
_MAX_TEXT_WIDTH = 900
_MAIN_HEIGHT, _DETAIL_HEIGHT, _DETAIL_EMPTY_HEIGHT = 140, 80, 32


@dataclass
class ReplyPanel:
    frame: ctk.CTkFrame
    main_card: ctk.CTkFrame
    side_frame: ctk.CTkFrame
    support_frame: ctk.CTkFrame
    ideas_label: ctk.CTkLabel
    transcript_divider: ctk.CTkFrame
    titles: list
    boxes: list

    def sync_details(self) -> None:
        """Ajusta la altura base de detalles según tenga contenido; mantiene scroll propio."""
        empty = not getattr(self.boxes[1], "_reply_text", "")
        self.boxes[1].configure(height=_DETAIL_EMPTY_HEIGHT if empty else _DETAIL_HEIGHT)


def _action(bar, icon: str, label: str, command: Callable[[], None]) -> None:
    button = ctk.CTkFrame(
        bar, fg_color=P.bg, corner_radius=RADIO["control"], border_width=1,
        border_color=P.line, cursor="hand2",
    )
    button.pack(side=tk.RIGHT, padx=(8, 0))
    for text, font, padx in ((icon, (ICONOS, 12), (10, 6)), (label, (FUENTES[0], 12), (0, 12))):
        item = ctk.CTkLabel(button, text=text, font=font, text_color=P.text, cursor="hand2")
        item.pack(side=tk.LEFT, padx=padx, pady=5)
        item.bind("<Button-1>", lambda _e: command())
    button.bind("<Button-1>", lambda _e: command())


def _build_main_card(
    parent,
    *,
    practice: bool,
    on_copy: Callable[[], None],
    on_speak: Callable[[], None],
    on_word_click: Callable,
) -> tuple[ctk.CTkFrame, ctk.CTkLabel, ctk.CTkTextbox]:
    card = ctk.CTkFrame(
        parent, fg_color=P.surface, corner_radius=RADIO["panel"],
        border_width=1, border_color=P.line,
    )
    card.grid_columnconfigure(0, weight=1)
    card.grid_rowconfigure(1, weight=1)
    bar = ctk.CTkFrame(card, fg_color="transparent")
    bar.grid(row=0, column=0, sticky="ew", padx=_MAIN_PAD, pady=(12, 4))
    main_title = ctk.CTkLabel(
        bar, text="DEVOLUCIÓN DEL PROFESOR" if practice else "PARA DECIR",
        font=(FUENTES[0], 12, "bold"), text_color=P.accent,
    )
    main_title.pack(side=tk.LEFT)
    _action(bar, "\ue767", "Escuchar", on_speak)
    _action(bar, "\ue8c8", "Copiar", on_copy)
    main_box = ctk.CTkTextbox(
        card, height=_MAIN_HEIGHT, width=_MAX_TEXT_WIDTH, fg_color=P.surface,
        text_color=P.text, border_width=0, corner_radius=0, wrap="word", font=_MAIN_FONT,
    )
    main_box._reply_text = ""
    main_box._textbox.bind("<Button-3>", on_word_click)
    main_box.grid(row=1, column=0, sticky="nsw", padx=_MAIN_PAD, pady=(4, 4))
    ctk.CTkLabel(
        card, text="Click derecho en una palabra para escucharla o copiarla",
        font=(FUENTES[0], 11), text_color=P.faint,
    ).grid(row=2, column=0, sticky="w", padx=_MAIN_PAD, pady=(0, 8))

    applied = [_MAX_TEXT_WIDTH]

    def fit_width(event) -> None:
        # CTkTextbox.configure(width) llama a update_idletasks, que reentra en este
        # <Configure>: sin recordar el ancho aplicado, la recursión no termina.
        width = max(200, min(_MAX_TEXT_WIDTH, event.width - 2 * _MAIN_PAD - 2))
        if width == applied[0]:
            return
        applied[0] = width
        main_box.configure(width=main_box._reverse_widget_scaling(width))

    card.bind("<Configure>", fit_width)
    return card, main_title, main_box


def _build_side_column(
    parent,
    *,
    practice: bool,
    ideas_idle: str,
    on_word_click: Callable,
) -> tuple[ctk.CTkFrame, ctk.CTkFrame, ctk.CTkLabel, ctk.CTkLabel, ctk.CTkTextbox, ctk.CTkFrame]:
    side = ctk.CTkFrame(
        parent, fg_color=P.sunken, corner_radius=RADIO["panel"],
        border_width=1, border_color=P.line,
    )
    side.grid_columnconfigure(0, weight=1)
    side.grid_rowconfigure(3, weight=1)
    support = ctk.CTkFrame(side, fg_color="transparent")
    support.grid(row=0, column=0, sticky="ew", padx=_SIDE_PAD, pady=(12, 8))
    ctk.CTkLabel(
        support, text="IDEAS CLAVE", font=(FUENTES[0], 11, "bold"), text_color=P.warn,
    ).pack(anchor=tk.W, pady=(0, 4))
    ideas_label = ctk.CTkLabel(
        support, text=ideas_idle, wraplength=220, justify=tk.LEFT, anchor="w",
        font=(FUENTES[0], 13), text_color=P.text,
    )
    ideas_label.pack(fill=tk.X)
    ctk.CTkFrame(side, height=1, fg_color=P.line, corner_radius=0).grid(
        row=1, column=0, sticky="ew", padx=_SIDE_PAD,
    )
    detail_title = ctk.CTkLabel(
        side, text="PARA MEJORAR" if practice else "DETALLES Y EJEMPLOS",
        font=(FUENTES[0], 11, "bold"), text_color=P.muted,
    )
    detail_title.grid(row=2, column=0, sticky="w", padx=_SIDE_PAD, pady=(10, 4))
    detail_box = ctk.CTkTextbox(
        side, height=_DETAIL_HEIGHT, fg_color=P.sunken, text_color=P.text,
        border_width=0, corner_radius=0, wrap="word", font=_DETAIL_FONT,
    )
    detail_box._reply_text = ""
    detail_box._textbox.bind("<Button-3>", on_word_click)
    detail_box.grid(row=3, column=0, sticky="nsew", padx=_SIDE_PAD, pady=(0, 8))
    transcript_divider = ctk.CTkFrame(side, height=1, fg_color=P.line, corner_radius=0)
    transcript_divider.grid(row=4, column=0, sticky="ew", padx=_SIDE_PAD)

    applied_wrap = [220]

    def fit_side_wrap(event) -> None:
        wrap = max(120, event.width - 2 * _SIDE_PAD - 4)
        if wrap == applied_wrap[0]:
            return
        applied_wrap[0] = wrap
        ideas_label.configure(wraplength=wrap)

    side.bind("<Configure>", fit_side_wrap)
    return side, support, ideas_label, detail_title, detail_box, transcript_divider


def build_reply_panel(
    parent,
    *,
    practice: bool,
    on_copy: Callable[[], None],
    on_speak: Callable[[], None],
    on_word_click: Callable,
    ideas_idle: str = "Se extraerán del tema y de la respuesta.",
) -> ReplyPanel:
    """Cuerpo en dos columnas: respuesta principal protagonista a la izquierda; ideas y detalles a la derecha."""
    frame = ctk.CTkFrame(parent, fg_color="transparent")
    frame.grid_columnconfigure(0, weight=2, uniform="reply_cols")
    frame.grid_columnconfigure(1, weight=1, uniform="reply_cols")
    frame.grid_rowconfigure(0, weight=1)
    main_card, main_title, main_box = _build_main_card(
        frame, practice=practice, on_copy=on_copy, on_speak=on_speak, on_word_click=on_word_click,
    )
    main_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
    side_frame, support, ideas_label, detail_title, detail_box, transcript_divider = _build_side_column(
        frame, practice=practice, ideas_idle=ideas_idle, on_word_click=on_word_click,
    )
    side_frame.grid(row=0, column=1, sticky="nsew")
    panel = ReplyPanel(
        frame=frame, main_card=main_card, side_frame=side_frame,
        support_frame=support, ideas_label=ideas_label,
        transcript_divider=transcript_divider,
        titles=[main_title, detail_title], boxes=[main_box, detail_box],
    )
    for box in panel.boxes:
        box._on_set = panel.sync_details
    panel.sync_details()
    return panel
