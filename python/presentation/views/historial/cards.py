"""Tarjetas laterales y selección de registros en la vista Historial."""

from __future__ import annotations

import os
import tkinter as tk
import customtkinter as ctk

from design.tokens import FUENTES, ICONOS, RADIO
from presentation.controllers.funcionalidad import obtener_duracion_audio
from ..tooltip import Tooltip
from .theme import (
    AUDIO_EXTENSIONS,
    COLOR_ACCENT,
    COLOR_BORDER,
    COLOR_CARD_HOVER,
    COLOR_CARD_SEL,
    COLOR_CHIP,
    COLOR_DANGER,
    COLOR_DANGER_SOFT,
    COLOR_ICON_HOVER,
    COLOR_MUTED,
    COLOR_PANEL_DARK,
    COLOR_PANEL_LIGHT,
    COLOR_TEXT_FG,
)


def make_history_card(frame, record: dict, index: int) -> ctk.CTkFrame:
    card = ctk.CTkFrame(
        frame.card_scroll, fg_color=COLOR_PANEL_LIGHT,
        corner_radius=RADIO["panel"], cursor="hand2",
        border_width=1, border_color=COLOR_BORDER,
    )
    card.pack(fill=tk.X, padx=6, pady=(4, 0))

    name = record.get("file_name", "")
    dur = record.get("duration") or "00:00"
    date = (record.get("created_at") or "").split(" ")[0]

    lbl_name = ctk.CTkLabel(
        card, text=f"  {name}", font=(FUENTES[0], 12, "bold"),
        text_color=COLOR_TEXT_FG, anchor=tk.W,
    )
    lbl_name.pack(fill=tk.X, padx=12, pady=(10, 4))

    row2 = ctk.CTkFrame(card, fg_color="transparent")
    row2.pack(fill=tk.X, padx=12, pady=(0, 10))

    badge = ctk.CTkLabel(
        row2, text=dur, font=(FUENTES[0], 9, "bold"),
        fg_color=COLOR_CHIP, text_color=COLOR_MUTED,
        corner_radius=6, width=48, height=20,
    )
    badge.pack(side=tk.LEFT, padx=(0, 8))

    lbl_date = ctk.CTkLabel(
        row2, text=date, font=(FUENTES[0], 10), text_color=COLOR_MUTED
    )
    lbl_date.pack(side=tk.LEFT)

    actions = ctk.CTkFrame(row2, fg_color="transparent")

    def on_delete_card(_ev=None) -> None:
        frame._select_card(index)
        frame.after(50, frame.delete_record)

    def on_rename_card(_ev=None) -> None:
        frame._select_card(index)
        frame.after(50, frame.rename_record)

    def bind_icon_hover(btn, idle_fg, hover_fg, idle_tc=COLOR_MUTED, hover_tc=COLOR_TEXT_FG) -> None:
        btn.bind("<Enter>", lambda _e=None: btn.configure(fg_color=hover_fg, text_color=hover_tc), add="+")
        btn.bind("<Leave>", lambda _e=None: btn.configure(fg_color=idle_fg, text_color=idle_tc), add="+")

    btn_delete_card = ctk.CTkButton(
        actions, text="", font=(ICONOS, 12),
        fg_color=COLOR_PANEL_DARK, text_color=COLOR_MUTED,
        hover_color=COLOR_DANGER_SOFT, width=28, height=28, corner_radius=6,
        command=on_delete_card,
    )
    btn_delete_card.pack(side=tk.RIGHT, padx=(4, 0))
    bind_icon_hover(
        btn_delete_card, COLOR_PANEL_DARK, COLOR_DANGER_SOFT, COLOR_MUTED, COLOR_DANGER
    )

    btn_rename_card = ctk.CTkButton(
        actions, text="", font=(ICONOS, 12),
        fg_color=COLOR_PANEL_DARK, text_color=COLOR_MUTED,
        hover_color=COLOR_ICON_HOVER, width=28, height=28, corner_radius=6,
        command=on_rename_card,
    )
    btn_rename_card.pack(side=tk.RIGHT)
    bind_icon_hover(btn_rename_card, COLOR_PANEL_DARK, COLOR_ICON_HOVER)

    Tooltip(btn_rename_card, "Renombrar grabación")
    Tooltip(btn_delete_card, "Eliminar grabación")

    card._actions = actions
    card._index = index

    def on_click(_ev, idx=index) -> None:
        frame._select_card(idx)

    def on_enter(_ev) -> None:
        if frame._selected_idx != index:
            card.configure(fg_color=COLOR_CARD_HOVER, border_color=COLOR_BORDER)
        if not actions.winfo_ismapped():
            actions.pack(side=tk.RIGHT)

    def on_leave(ev) -> None:
        x, y = ev.x, ev.y
        w, h = card.winfo_width(), card.winfo_height()
        if 0 <= x < w and 0 <= y < h:
            return
        if frame._selected_idx != index and actions.winfo_ismapped():
            actions.pack_forget()
        if frame._selected_idx == index:
            return
        card.configure(fg_color=COLOR_PANEL_LIGHT, border_color=COLOR_BORDER)

    for widget in (card, lbl_name, row2, badge, lbl_date):
        widget.bind("<Button-1>", on_click)
    card.bind("<Enter>", on_enter)
    card.bind("<Leave>", on_leave)
    return card


def select_history_card(frame, index: int) -> None:
    if index >= len(frame.records):
        return

    for card in frame._card_widgets:
        card.configure(fg_color=COLOR_PANEL_LIGHT, border_color=COLOR_BORDER)
        actions = getattr(card, "_actions", None)
        if actions is not None and actions.winfo_ismapped():
            actions.pack_forget()

    frame._selected_idx = index
    sel = frame._card_widgets[index]
    sel.configure(fg_color=COLOR_CARD_SEL, border_color=COLOR_ACCENT)
    actions = getattr(sel, "_actions", None)
    if actions is not None and not actions.winfo_ismapped():
        actions.pack(side=tk.RIGHT)

    record = frame.records[index]
    frame.selected_record = record

    frame.placeholder_frame.pack_forget()
    frame.details_frame.pack(fill=tk.BOTH, expand=True)
    frame._stop_history_playback()

    frame.label_detail_title.configure(text=record.get("file_name", ""))

    file_path = record.get("file_path", "")
    duration = record.get("duration") or "00:00"
    created = record.get("created_at", "")
    display_path = file_path if len(file_path) <= 65 else "..." + file_path[-62:]

    frame.label_detail_meta1.configure(
        text=f"Archivo  -  {display_path}    Duración  -  {duration}"
    )
    frame.label_detail_meta2.configure(text=f"Fecha  -  {created}")

    _, ext = os.path.splitext(file_path.lower())
    has_audio = ext in AUDIO_EXTENSIONS and os.path.exists(file_path)

    frame.player_frame.pack_forget()
    frame.split_details.pack_forget()

    if has_audio:
        dur_secs = obtener_duracion_audio(file_path)
        frame.slider_history.configure(to=dur_secs if dur_secs > 0 else 100, state="normal")
        frame.btn_play_history.configure(state="normal")
        frame.btn_rewind_history.configure(state="normal")
        frame.btn_forward_history.configure(state="normal")
        frame.lbl_time_history.configure(text="00:00 / 00:00")
        frame.player_frame.pack(fill=tk.X, pady=(12, 14))
        frame.update_history_player_ui()
    else:
        frame.slider_history.configure(to=100, state="disabled")
        frame.slider_history.set(0)
        frame.btn_play_history.configure(state="disabled", text="")
        frame.btn_rewind_history.configure(state="disabled")
        frame.btn_forward_history.configure(state="disabled")
        frame.lbl_time_history.configure(text="Audio no disponible")
        frame.player_frame.pack(fill=tk.X, pady=(12, 14))

    frame.split_details.pack(fill=tk.BOTH, expand=True)

    frame.txt_transcription.configure(state="normal")
    frame.txt_transcription.delete("1.0", tk.END)
    text = record.get("transcription") or ""
    frame.txt_transcription.insert("1.0", text)

    words = len(text.split()) if text.strip() else 0
    frame.label_word_count.configure(text=f"{words} palabras")
    frame.update_summary_ui()
