"""Vista Historial de transcripciones guardadas (fachada)."""

from __future__ import annotations

import tkinter as tk
import customtkinter as ctk

import config
from .historial import actions, cards, detail_view, layout
from .historial.theme import (
    COLOR_ACCENT,
    COLOR_ACCENT_HOVER,
    COLOR_BG,
    COLOR_BORDER,
    COLOR_CARD_HOVER,
    COLOR_CARD_SEL,
    COLOR_CHIP,
    COLOR_DANGER,
    COLOR_DANGER_SOFT,
    COLOR_GREEN,
    COLOR_ICON_HOVER,
    COLOR_MUTED,
    COLOR_PANEL,
    COLOR_PANEL_DARK,
    COLOR_PANEL_LIGHT,
    COLOR_TEXT_FG,
    P,
)
from .historial_playback import ReproductorHistorial

__all__ = [
    "COLOR_ACCENT",
    "COLOR_ACCENT_HOVER",
    "COLOR_BG",
    "COLOR_BORDER",
    "COLOR_CARD_HOVER",
    "COLOR_CARD_SEL",
    "COLOR_CHIP",
    "COLOR_DANGER",
    "COLOR_DANGER_SOFT",
    "COLOR_GREEN",
    "COLOR_ICON_HOVER",
    "COLOR_MUTED",
    "COLOR_PANEL",
    "COLOR_PANEL_DARK",
    "COLOR_PANEL_LIGHT",
    "COLOR_TEXT_FG",
    "HistorialFrame",
    "P",
]


class HistorialFrame(ReproductorHistorial, ctk.CTkFrame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, fg_color="transparent", **kwargs)
        self.records: list[dict] = []
        self.selected_record: dict | None = None
        self._card_widgets: list[ctk.CTkFrame] = []
        self._selected_idx = -1
        self._slider_dragging = False
        self._build_ui()
        self.load_history()

        self.last_historial_width = [0]
        self._resize_after_id = None
        self.bind("<Configure>", self._on_historial_configure)
        self.after(100, self._tick_history_player)

    def _on_historial_configure(self, event) -> None:
        if event.widget != self:
            return
        new_w = event.width
        if new_w < 400:
            return
        if self._resize_after_id is not None:
            self.after_cancel(self._resize_after_id)
        self._resize_after_id = self.after(150, lambda w=new_w: self._apply_layout(w))

    def _apply_layout(self, new_w: int) -> None:
        layout.apply_historial_layout(self, new_w)

    def _build_ui(self) -> None:
        detail_view.build_historial_ui(self)

    def _build_detail_ui(self) -> None:
        detail_view.build_detail_ui(self)

    def _make_card(self, record: dict, index: int) -> ctk.CTkFrame:
        return cards.make_history_card(self, record, index)

    def _select_card(self, index: int) -> None:
        cards.select_history_card(self, index)

    def load_history(self) -> None:
        self.search_var.set("")
        records_entities = config.repository.get_all()
        self.records = [
            {
                "file_path": rec.file_path,
                "file_name": rec.file_name,
                "duration": rec.duration,
                "transcription": rec.transcription,
                "summary": rec.summary,
                "language": rec.language,
                "created_at": rec.created_at,
            }
            for rec in records_entities
        ]
        for card in self._card_widgets:
            card.destroy()
        self._card_widgets.clear()
        self._selected_idx = -1

        for i, rec in enumerate(self.records):
            self._card_widgets.append(self._make_card(rec, i))

        self.details_frame.pack_forget()
        self.placeholder_frame.pack(fill=tk.BOTH, expand=True)
        self.selected_record = None

    def _on_search_change(self, *_args) -> None:
        query = self.search_var.get().strip().lower()
        for card in self._card_widgets:
            card.pack_forget()
        for i, rec in enumerate(self.records):
            name = rec.get("file_name", "").lower()
            trans = rec.get("transcription", "").lower()
            summ = rec.get("summary", "").lower()
            if (not query) or (query in name) or (query in trans) or (query in summ):
                self._card_widgets[i].pack(fill=tk.X, padx=6, pady=(4, 0))

    def update_summary_ui(self) -> None:
        actions.update_summary_ui(self)

    def generate_summary(self) -> None:
        actions.generate_summary(self)

    def _run_summary_thread(self, text: str) -> None:
        actions.run_summary_thread(self, text)

    def _summary_success(self, summary: str) -> None:
        actions.summary_success(self, summary)

    def _summary_failed(self, err_msg: str) -> None:
        actions.summary_failed(self, err_msg)

    def copy_transcription(self) -> None:
        actions.copy_transcription(self)

    def copy_summary(self) -> None:
        actions.copy_summary(self)

    def export_transcription(self) -> None:
        actions.export_transcription(self)

    def rename_record(self) -> None:
        actions.rename_record(self)

    def delete_record(self) -> None:
        actions.delete_record(self)

    def set_status(self, text: str) -> None:
        self.label_status.configure(text=text)

    def show_toast(self, text: str) -> None:
        self.set_status(f"{text}")
        self.after(2500, lambda: self.set_status(""))
