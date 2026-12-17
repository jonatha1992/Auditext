"""Navegador y ventana de historial de turnos Q&A durante la sesión."""

from __future__ import annotations

import time
import tkinter as tk
import customtkinter as ctk

from config import logger
from design.tokens import FUENTES, ICONOS, OSCURO, RADIO
from presentation.views.interview.constants import FrameDeps, NO_IDEAS

P = OSCURO


class HistoryPanel:
    """Registra turnos en memoria, permite navegarlos y abrir el listado completo."""

    # pack_forget pierde el slot; el ancla devuelve la barra entre pregunta y respuestas.
    _BAR_PACK = {"fill": tk.X, "padx": 24, "pady": (0, 4)}

    def __init__(self, frame, deps: FrameDeps) -> None:
        self.frame = frame
        self.deps = deps

    def build_bar(self, *, anchor) -> None:
        frame = self.frame
        frame._history_bar_anchor = anchor
        bar = frame.history_bar = ctk.CTkFrame(frame.active, fg_color="transparent")
        nav_button = {
            "width": 34,
            "height": 24,
            "fg_color": P.sunken,
            "hover_color": P.line,
        }
        frame.history_prev_button = ctk.CTkButton(
            bar, text="", font=(ICONOS, 12), command=lambda: frame._history_go(-1), **nav_button
        )
        frame.history_prev_button.pack(side=tk.LEFT)
        frame.history_counter = ctk.CTkLabel(
            bar, text="1 / 1", font=(FUENTES[0], 11, "bold"), text_color=P.muted
        )
        frame.history_counter.pack(side=tk.LEFT, padx=8)
        frame.history_next_button = ctk.CTkButton(
            bar, text="", font=(ICONOS, 12), command=lambda: frame._history_go(1), **nav_button
        )
        frame.history_next_button.pack(side=tk.LEFT)
        frame.history_latest_button = ctk.CTkButton(
            bar, text="Ir a la última", width=125, height=24,
            fg_color=P.sunken, hover_color=P.line,
            command=frame._history_latest,
        )
        frame.history_latest_button.pack(side=tk.LEFT, padx=(12, 0))
        ctk.CTkButton(
            bar, text="Ver todas", width=110, height=24,
            fg_color=P.sunken, hover_color=P.line,
            command=frame._show_history_window,
        ).pack(side=tk.RIGHT)
        frame.history_hint = ctk.CTkLabel(
            bar, text="", font=(FUENTES[0], 11, "bold"), text_color=P.warn
        )
        frame.history_hint.pack(side=tk.LEFT, padx=(12, 0))
        bar.pack_forget()

    def record(
        self,
        *,
        pregunta: str | None = None,
        respuestas: list[str | None] | None = None,
        ideas: list[str] | None = None,
        respuesta_usuario: str | None = None,
        sealed: bool = False,
    ) -> None:
        frame = self.frame
        if not frame._history_open or not frame._qa_history:
            frame._qa_history.append(
                {
                    "pregunta": "",
                    "respuestas": ["" for _ in frame.reply_boxes],
                    "ideas": [],
                    "respuesta_usuario": "",
                    "hora": time.strftime("%H:%M"),
                }
            )
            frame._history_open = True
        entry = frame._qa_history[-1]
        if pregunta is not None:
            entry["pregunta"] = pregunta
        if respuesta_usuario is not None:
            entry["respuesta_usuario"] = respuesta_usuario
        for i, text in enumerate(respuestas or []):
            if text is None:
                continue
            while len(entry["respuestas"]) <= i:
                entry["respuestas"].append("")
            entry["respuestas"][i] = text
        if ideas is not None:
            entry["ideas"] = list(ideas)
        if sealed:
            frame._history_open = False
        self.update_nav()
        if sealed and frame._history_window is not None:
            self.fill_window()

    def render(self, index: int) -> None:
        frame = self.frame
        if not 0 <= index < len(frame._qa_history):
            return
        entry = frame._qa_history[index]
        frame._set_question_text(entry["pregunta"] or "Pregunta detectada")
        for i, box in enumerate(frame.reply_boxes):
            text = entry["respuestas"][i] if i < len(entry["respuestas"]) else ""
            box._reply_text = text
            frame._set_box_text(box, text or "Sin sugerencia")
        ideas = entry["ideas"]
        frame.ideas_label.configure(
            text="\n".join(f"• {idea}" for idea in ideas) if ideas else NO_IDEAS
        )

    def go(self, delta: int) -> None:
        frame = self.frame
        if not frame._qa_history:
            return
        last = len(frame._qa_history) - 1
        current = last if frame._history_index is None else frame._history_index
        target = max(0, min(last, current + delta))
        if target == last:
            self.latest()
            return
        frame._history_index = target
        self.render(target)
        self.update_nav()

    def latest(self) -> None:
        frame = self.frame
        frame._history_index = None
        if frame._qa_history:
            self.render(len(frame._qa_history) - 1)
        self.update_nav()

    def update_nav(self) -> None:
        frame = self.frame
        total = len(frame._qa_history)
        if total <= 1:
            frame.history_bar.pack_forget()
            return
        if not frame.history_bar.winfo_manager():
            frame.history_bar.pack(**self._BAR_PACK, after=frame._history_bar_anchor)
        browsing = frame._history_index is not None
        shown = frame._history_index if browsing else total - 1
        frame.history_counter.configure(text=f"Pregunta {shown + 1} de {total}")
        frame.history_prev_button.configure(state="normal" if shown > 0 else "disabled")
        frame.history_next_button.configure(state="normal" if shown < total - 1 else "disabled")
        frame.history_latest_button.configure(state="normal" if browsing else "disabled")
        pending = total - 1 - shown
        if browsing and pending > 0:
            plural = "s" if pending > 1 else ""
            frame.history_hint.configure(text=f"{pending} respuesta{plural} nueva{plural}")
        else:
            frame.history_hint.configure(text="")

    def show_window(self) -> None:
        frame = self.frame
        if frame._history_window is not None:
            try:
                frame._history_window.deiconify()
                frame._history_window.lift()
                return
            except tk.TclError:
                frame._history_window = None
        window = frame._history_window = ctk.CTkToplevel(frame)
        window.title("Preguntas y respuestas de la sesión")
        window.geometry("760x620")
        window.configure(fg_color=P.bg)
        window.transient(frame.winfo_toplevel())
        window.protocol("WM_DELETE_WINDOW", frame._close_history_window)
        ctk.CTkLabel(
            window, text="Preguntas y respuestas de la sesión",
            font=(FUENTES[0], 18, "bold"), text_color=P.text,
        ).pack(anchor=tk.W, padx=20, pady=(18, 10))
        frame._history_window_body = ctk.CTkScrollableFrame(window, fg_color="transparent")
        frame._history_window_body.pack(fill=tk.BOTH, expand=True, padx=20, pady=(0, 18))
        self.fill_window()

    def close_window(self) -> None:
        frame = self.frame
        window, frame._history_window = frame._history_window, None
        if window is not None:
            try:
                window.destroy()
            except tk.TclError as exc:
                logger.debug("History window already closed: %s", exc)

    def fill_window(self) -> None:
        frame = self.frame
        body = getattr(frame, "_history_window_body", None)
        if body is None:
            return
        try:
            for child in body.winfo_children():
                child.destroy()
        except tk.TclError:
            return
        if not frame._qa_history:
            ctk.CTkLabel(
                body, text="Todavía no hay preguntas en esta sesión.",
                font=(FUENTES[0], 12), text_color=P.muted,
            ).pack(anchor=tk.W, pady=8)
            return
        titles = [label.cget("text") for label in frame.reply_titles]
        tts = self.deps.tts_provider()
        for number, entry in enumerate(frame._qa_history, start=1):
            card = ctk.CTkFrame(
                body, fg_color=P.surface, corner_radius=RADIO["panel"],
                border_color=P.line, border_width=1,
            )
            card.pack(fill=tk.X, pady=(0, 10))
            ctk.CTkLabel(
                card, text=f"#{number}  ·  {entry['hora']}",
                font=(FUENTES[0], 9, "bold"), text_color=P.muted,
            ).pack(anchor=tk.W, padx=14, pady=(10, 2))
            ctk.CTkLabel(
                card, text=entry["pregunta"] or "Pregunta detectada",
                font=(FUENTES[0], 14, "bold"), text_color=P.warn,
                wraplength=660, justify=tk.LEFT, anchor="w",
            ).pack(fill=tk.X, padx=14, pady=(0, 8))
            if answer := entry.get("respuesta_usuario", "").strip():
                ctk.CTkLabel(
                    card, text="TU RESPUESTA",
                    font=(FUENTES[0], 9, "bold"), text_color=P.accent,
                ).pack(anchor=tk.W, padx=14)
                ctk.CTkLabel(
                    card, text=answer, font=(FUENTES[0], 12), text_color=P.text,
                    wraplength=660, justify=tk.LEFT, anchor="w",
                ).pack(fill=tk.X, padx=14, pady=(2, 8))
            for i, text in enumerate(entry["respuestas"]):
                if not text.strip():
                    continue
                head = ctk.CTkFrame(card, fg_color="transparent")
                head.pack(fill=tk.X, padx=14)
                ctk.CTkLabel(
                    head,
                    text=titles[i] if i < len(titles) else f"RESPUESTA {i + 1}",
                    font=(FUENTES[0], 9, "bold"),
                    text_color=P.accent if i == 0 else P.warn,
                ).pack(side=tk.LEFT)
                ctk.CTkButton(
                    head, text="", font=(ICONOS, 12), width=30, height=24,
                    fg_color=P.sunken, hover_color=P.line,
                    command=lambda t=text: tts.speak_async(t),
                ).pack(side=tk.RIGHT, padx=(4, 0))
                ctk.CTkButton(
                    head, text="", font=(ICONOS, 12), width=30, height=24,
                    fg_color=P.sunken, hover_color=P.line,
                    command=lambda t=text: frame._copy_text(t),
                ).pack(side=tk.RIGHT)
                ctk.CTkLabel(
                    card, text=text, font=(FUENTES[0], 12), text_color=P.text,
                    wraplength=660, justify=tk.LEFT, anchor="w",
                ).pack(fill=tk.X, padx=14, pady=(2, 8))
            if entry["ideas"]:
                ctk.CTkLabel(
                    card, text=" • ".join(entry["ideas"]),
                    font=(FUENTES[0], 11), text_color=P.muted,
                    wraplength=660, justify=tk.LEFT, anchor="w",
                ).pack(fill=tk.X, padx=14, pady=(0, 10))
            else:
                ctk.CTkFrame(card, fg_color="transparent", height=4).pack()
