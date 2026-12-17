"""Construcción de la vista activa: barra superior, pregunta, respuestas y transcripción."""

from __future__ import annotations

import tkinter as tk
from typing import Any
import customtkinter as ctk

from design.tokens import FUENTES, OSCURO, RADIO
from presentation.views.button_styles import PELIGRO, PRIMARIO, SECUNDARIO
from presentation.views.reply_panel import build_reply_panel

P = OSCURO


def build_question_section(parent, title: str, text: str, size: int, title_color: str = P.muted):
    card = ctk.CTkFrame(
        parent, fg_color=P.surface, corner_radius=RADIO["panel"],
        border_width=1, border_color=P.line,
    )
    card.pack(fill=tk.X, padx=24, pady=(0, 8))
    title_label = ctk.CTkLabel(card, text=title, font=(FUENTES[0], 10, "bold"), text_color=title_color)
    title_label.pack(anchor=tk.W, padx=16, pady=(7, 1))
    label = ctk.CTkLabel(
        card, text=text, wraplength=720, justify=tk.LEFT, anchor="w",
        font=("Segoe UI Semibold", size), text_color=P.text,
    )
    label.pack(fill=tk.X, padx=16, pady=(0, 8))
    applied_wrap = [720]

    def fit_question_wrap(event) -> None:
        wrap = max(220, event.width - 36)
        if wrap == applied_wrap[0]:
            return
        applied_wrap[0] = wrap
        label.configure(wraplength=wrap)

    card.bind("<Configure>", fit_question_wrap)
    setattr(label, "_title_label", title_label)
    return label


def build_transcript_box(parent):
    # En segundo plano: confirma que el audio entra sin competir con la respuesta.
    return ctk.CTkTextbox(
        parent, height=54, fg_color=P.bg, text_color=P.muted,
        border_width=1, border_color=P.line, corner_radius=RADIO["control"],
        font=(FUENTES[0], 11),
    )


def set_transcripts_visible(frame, visible: bool) -> None:
    if visible:
        frame.reply_panel.transcript_divider.grid(row=4, column=0, sticky="ew", padx=16)
        frame.transcripts_frame.grid(row=5, column=0, sticky="ew", padx=16, pady=(8, 10))
    else:
        frame.reply_panel.transcript_divider.grid_remove()
        frame.transcripts_frame.grid_remove()


def build_active(frame) -> None:
    resolver = frame._fixed_mode == "resolver"
    practice = frame._fixed_mode == "practica_oral"
    toolbar_button: dict[str, Any] = {
        "height": 38,
        "corner_radius": 6,
        "font": (FUENTES[0], 11, "bold"),
        "border_width": 1,
        "text_color_disabled": P.muted,
    }
    secondary_button: dict[str, Any] = {**toolbar_button, **SECUNDARIO}
    primary_button: dict[str, Any] = {**toolbar_button, **PRIMARIO}
    danger_button: dict[str, Any] = {**toolbar_button, **PELIGRO}
    frame.active = ctk.CTkFrame(frame, fg_color="transparent")
    top = ctk.CTkFrame(frame.active, fg_color="transparent")
    top.pack(fill=tk.X, padx=24, pady=(0, 8))
    ctk.CTkLabel(
        top, text="Sesión activa", font=(FUENTES[0], 16, "bold"), text_color=P.accent,
    ).pack(side=tk.LEFT)
    frame.pause_button = ctk.CTkButton(
        top, text="Pausar", width=110,
        command=frame.toggle_pause, **secondary_button,
    )
    frame.pause_button.pack(side=tk.RIGHT, padx=(0, 8))
    frame.complete_answer_button = ctk.CTkButton(
        top, text="Terminé mi respuesta", width=170,
        command=frame._submit_simulation_answer, **primary_button,
    )
    frame.complete_answer_button.pack(side=tk.RIGHT, padx=(0, 8))
    frame.complete_answer_button.pack_forget()
    frame.start_answer_button = ctk.CTkButton(
        top, text="Voy con mi respuesta", width=185,
        command=frame._start_simulation_answer, **primary_button,
    )
    frame.start_answer_button.pack(side=tk.RIGHT, padx=(0, 8))
    frame.start_answer_button.pack_forget()
    frame.hint_button = ctk.CTkButton(
        top, text="Dame una pista", width=140,
        command=frame._request_simulation_hint, **secondary_button,
    )
    frame.hint_button.pack(side=tk.RIGHT, padx=(0, 8))
    frame.hint_button.pack_forget()
    frame.mastered_button = ctk.CTkButton(
        top, text="Ya la sé · siguiente", width=155,
        command=frame._skip_mastered_question, **secondary_button,
    )
    frame.mastered_button.pack(side=tk.RIGHT, padx=(0, 8))
    frame.mastered_button.pack_forget()
    frame.dont_know_button = ctk.CTkButton(
        top, text="No lo sé · explicame", width=165,
        command=frame._submit_dont_know, **secondary_button,
    )
    frame.dont_know_button.pack(side=tk.RIGHT, padx=(0, 8))
    frame.dont_know_button.pack_forget()
    frame.read_question_button = ctk.CTkButton(
        top, text="Leer pregunta", width=140,
        command=frame._speak_simulation_question, **secondary_button,
    )
    frame.read_question_button.pack(side=tk.RIGHT, padx=(0, 8))
    frame.read_question_button.pack_forget()
    # Barge-in inline: permite interrumpir la devolución hablada y avanzar en un click.
    frame.next_question_button = ctk.CTkButton(
        top, text="Siguiente pregunta", width=170,
        command=frame._continue_to_next_question, **secondary_button,
    )
    frame.next_question_button.pack(side=tk.RIGHT, padx=(0, 8))
    frame.next_question_button.pack_forget()
    frame.stop_button = ctk.CTkButton(
        top, text="Detener", width=110,
        command=frame.finish_session, **danger_button,
    )
    frame.stop_button.pack(side=tk.RIGHT)

    frame.question_label = build_question_section(
        frame.active,
        ("PREGUNTA DEL PROFESOR IA" if practice else "PREGUNTA DETECTADA" if resolver else "PREGUNTA EN ESPAÑOL"),
        ("Preparando la pregunta del profesor..." if practice else "Esperando una pregunta..." if resolver else "Esperando al entrevistador..."),
        18 if practice else 16,
        title_color=P.warn,
    )
    frame._build_history_bar(anchor=frame.question_label.master)
    replies = ctk.CTkFrame(frame.active, fg_color="transparent")
    replies.grid_columnconfigure(0, weight=1)
    replies.grid_rowconfigure(1, weight=1)
    frame._answer_loading = False
    frame.answer_loading_label = ctk.CTkLabel(
        replies, text="Generando respuesta nueva…",
        font=(FUENTES[0], 11, "bold"), text_color=P.warn,
    )
    frame.answer_loading_label.grid(row=0, column=0, sticky="w", pady=(0, 6))
    frame.answer_loading_label.grid_remove()
    panel = frame.reply_panel = build_reply_panel(
        replies, practice=practice,
        on_copy=lambda: frame._copy_reply(0), on_speak=lambda: frame._speak_reply(0),
        on_word_click=frame._speak_word_at,
        ideas_idle=(
            "Se extraerán del tema y de la respuesta."
            if resolver
            else "Se adaptarán a tu CV y al hilo de la conversación."
        ),
    )
    panel.frame.grid(row=1, column=0, sticky="nsew")
    frame.reply_boxes = panel.boxes
    frame.reply_titles = panel.titles
    frame.support_frame = panel.support_frame
    frame.ideas_label = panel.ideas_label
    for box in frame.reply_boxes:
        frame._set_box_text(
            box,
            "Aparecerá después de responder. Tu voz se muestra a la derecha en TU RESPUESTA."
            if practice
            else "Aparecerá cuando detectemos una pregunta",
        )
    replies.pack(fill=tk.BOTH, expand=True, padx=24, pady=(0, 12))

    transcripts = frame.transcripts_frame = ctk.CTkFrame(
        panel.side_frame, fg_color="transparent"
    )
    transcripts.grid(row=5, column=0, sticky="ew", padx=16, pady=(8, 10))
    transcripts.grid_columnconfigure(0, weight=1)
    frame.interviewer_transcript_label = ctk.CTkLabel(
        transcripts,
        text="PREGUNTA ESCUCHADA" if resolver else "ENTREVISTADOR",
        font=(FUENTES[0], 10, "bold"),
        text_color=P.faint if resolver else P.accent,
    )
    frame.interviewer_transcript_label.grid(row=0, column=0, sticky="w")
    frame.interviewer_box = build_transcript_box(transcripts)
    frame.interviewer_box.configure(height=54 if resolver else 64)
    frame.interviewer_box.grid(row=1, column=0, sticky="ew", pady=(3, 0))
    frame.interviewer_box._textbox.bind("<Button-3>", frame._speak_word_at)
    frame.candidate_transcript_label = ctk.CTkLabel(
        transcripts,
        text="TU RESPUESTA" if resolver else "VOS",
        font=(FUENTES[0], 10, "bold"),
        text_color=P.accent,
    )
    frame.candidate_transcript_label.grid(row=2, column=0, sticky="w", pady=(8, 0))
    frame.candidate_box = build_transcript_box(transcripts)
    if practice:
        frame.candidate_box.configure(height=145)
    frame.candidate_box.grid(row=3, column=0, sticky="ew", pady=(3, 0))
    frame.candidate_box._textbox.bind("<Button-3>", frame._speak_word_at)
    if resolver:
        frame.candidate_transcript_label.grid_remove()
        frame.candidate_box.grid_remove()
