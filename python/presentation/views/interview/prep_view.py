"""Construcción del encabezado, preparación, cierre y adaptación por modo."""

from __future__ import annotations

import tkinter as tk
import customtkinter as ctk

from design.tokens import FUENTES, ICONOS, OSCURO, RADIO
from infrastructure.services.live_transcriber import WHOLE_SYSTEM_LABEL
from presentation.views.button_styles import PRIMARIO, SECUNDARIO, TERCIARIO
from presentation.views.interview_config import (
    CONTEXT_PLACEHOLDER,
    INTERVIEW_MODES,
    LANG_LABELS,
    MODE_LABELS,
    RESOLVER_MODES,
    SIMULATION_MODES,
    mode_ui_copy,
)

P = OSCURO


def build_header(frame) -> None:
    copy = mode_ui_copy(None, frame._fixed_mode)
    frame._header_bar = ctk.CTkFrame(frame, fg_color="transparent")
    frame._header_bar.pack(fill=tk.X, padx=24, pady=(14, 4))
    frame.header_title = ctk.CTkLabel(
        frame._header_bar, text=copy["header_title"], font=(FUENTES[0], 22, "bold"), text_color=P.text,
    )
    frame.header_title.pack(side=tk.LEFT)
    frame.status_label = ctk.CTkLabel(
        frame._header_bar, text="Preparación", font=(FUENTES[0], 11, "bold"), text_color=P.muted,
    )
    frame.status_label.pack(side=tk.RIGHT)
    frame.header_subtitle = ctk.CTkLabel(
        frame, text=copy["header_subtitle"], font=(FUENTES[0], 12), text_color=P.muted,
    )
    if copy["header_subtitle"]:
        frame.header_subtitle.pack(anchor=tk.W, padx=24, pady=(0, 10))


def mode_labels(fixed_mode: str | None) -> list[str]:
    allowed = (
        ("practica_oral",) if fixed_mode == "practica_oral"
        else RESOLVER_MODES if fixed_mode == "resolver"
        else INTERVIEW_MODES
    )
    return [
        label
        for mode in allowed
        for label, mapped_mode in MODE_LABELS.items()
        if mapped_mode == mode
    ]


def build_preparation(frame) -> None:
    resolver = frame._fixed_mode == "resolver"
    practice = frame._fixed_mode == "practica_oral"
    # Sin scroll ni tarjeta: el formulario entra en la ventana.
    frame.prep = ctk.CTkFrame(frame, fg_color="transparent")
    frame.prep.grid_columnconfigure(0, weight=0, minsize=400)
    frame.prep.grid_columnconfigure(1, weight=1)
    frame.prep.grid_rowconfigure(0, weight=1)
    col_izq = ctk.CTkFrame(frame.prep, fg_color="transparent")
    col_izq.grid(row=0, column=0, sticky="nsew", padx=(18, 16), pady=(14, 12))
    col_der = ctk.CTkFrame(frame.prep, fg_color="transparent")
    col_der.grid(row=0, column=1, sticky="nsew", padx=(0, 18), pady=(14, 12))

    ctk.CTkLabel(
        col_izq,
        text="Prepará el tema" if resolver or practice else "Prepará la entrevista",
        font=(FUENTES[0], 17, "bold"), text_color=P.text,
    ).pack(anchor=tk.W, padx=0, pady=(0, 2))
    frame.prep_subtitle = ctk.CTkLabel(
        col_izq, text=mode_ui_copy(None, frame._fixed_mode)["prep_subtitle"],
        font=(FUENTES[0], 11), text_color=P.muted,
    )
    frame.prep_subtitle.pack(anchor=tk.W, padx=0, pady=(0, 10))

    mode_row = ctk.CTkFrame(col_izq, fg_color="transparent")
    mode_row.pack(fill=tk.X, pady=(0, 10))
    ctk.CTkLabel(
        mode_row,
        text="TIPO DE AYUDA" if resolver else "MODO DE SESIÓN",
        font=(FUENTES[0], 9, "bold"), text_color=P.accent,
    ).pack(anchor=tk.W)
    frame.mode_var = tk.StringVar(value=frame._load_saved_mode_label())
    frame.mode_combo = ctk.CTkComboBox(
        mode_row, variable=frame.mode_var, state="readonly",
        values=frame._mode_labels(),
        fg_color=P.sunken, border_color=P.line, button_color=P.line,
        dropdown_fg_color=P.surface, dropdown_hover_color=P.accent,
        command=frame._on_mode_change,
    )
    frame.mode_combo.pack(fill=tk.X, pady=(4, 0))

    lang_row = ctk.CTkFrame(col_izq, fg_color="transparent")
    lang_row.pack(fill=tk.X, pady=(0, 10))
    ctk.CTkLabel(
        lang_row, text="IDIOMA DE LAS RESPUESTAS",
        font=(FUENTES[0], 9, "bold"), text_color=P.accent,
    ).pack(anchor=tk.W)
    frame._mode_langs = {}
    frame.lang_var = tk.StringVar(value=frame._load_saved_lang_label())
    frame.lang_combo = ctk.CTkComboBox(
        lang_row, variable=frame.lang_var, state="readonly",
        values=list(LANG_LABELS),
        fg_color=P.sunken, border_color=P.line, button_color=P.line,
        dropdown_fg_color=P.surface, dropdown_hover_color=P.accent,
        command=frame._on_lang_change,
    )
    frame.lang_combo.pack(fill=tk.X, pady=(4, 0))

    context_header = ctk.CTkFrame(col_der, fg_color="transparent")
    context_header.pack(fill=tk.X, pady=(0, 4))
    frame.context_label = ctk.CTkLabel(
        context_header, text="CV / CONTEXTO",
        font=(FUENTES[0], 9, "bold"), text_color=P.warn,
    )
    frame.context_label.pack(side=tk.LEFT)
    frame.cv_button = ctk.CTkButton(
        context_header, text="Cargar CV…",
        command=frame._upload_cv_file, width=140, height=28, **SECUNDARIO,
    )
    frame.cv_button.pack(side=tk.RIGHT)
    frame.clear_context_button = ctk.CTkButton(
        context_header, text="Limpiar",
        command=frame._clear_written_context, width=82, height=28, **TERCIARIO,
    )
    frame.clear_context_button.pack(side=tk.RIGHT, padx=(0, 8))
    frame.use_written_context_var = tk.BooleanVar(value=not practice)
    frame.use_written_context_var.trace_add("write", frame._sync_written_box_state)
    frame.use_written_context_check = ctk.CTkCheckBox(
        context_header,
        text="Usar este contexto",
        variable=frame.use_written_context_var,
        command=frame._select_written_context,
        width=140,
        fg_color=P.accent,
        hover_color=P.accent_hover,
        border_color=P.line,
        text_color=P.text,
    )
    frame.use_written_context_check.pack(side=tk.RIGHT, padx=(0, 10))

    frame.context_box = ctk.CTkTextbox(
        col_der, height=240, fg_color=P.sunken, text_color=P.text,
        corner_radius=RADIO["control"], font=(FUENTES[0], 12),
    )
    frame.context_box.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
    frame.context_box.bind("<KeyRelease>", lambda _event: frame._apply_context_source_state())
    frame._context_placeholder = CONTEXT_PLACEHOLDER
    frame._current_mode = None
    frame._mode_contexts = {}
    frame._on_mode_change(frame.mode_var.get())

    if resolver or practice:
        frame._material_host = ctk.CTkFrame(col_izq, fg_color="transparent")
        frame._material_host.pack(fill=tk.X, pady=(0, 10))
        frame._sync_material_panel(trigger_catalog=False)

    sources = ctk.CTkFrame(col_der, fg_color="transparent")
    sources.pack(fill=tk.X)
    sources.grid_columnconfigure(0, weight=1)
    sources.grid_columnconfigure(1, weight=1)
    frame.source_label = ctk.CTkLabel(
        sources,
        text="PREGUNTA · AUDIO DEL SISTEMA" if resolver else "ENTREVISTADOR · AUDIO DEL SISTEMA",
        font=(FUENTES[0], 9, "bold"), text_color=P.accent,
    )
    frame.source_label.grid(row=0, column=0, sticky="w", padx=(0, 8))
    frame.mic_label = ctk.CTkLabel(
        sources,
        text="TU RESPUESTA · MICRÓFONO" if resolver or practice else "VOS · MICRÓFONO",
        font=(FUENTES[0], 9, "bold"), text_color=P.accent,
    )
    frame.mic_label.grid(row=0, column=1, sticky="w", padx=(8, 0))
    frame.source_var = tk.StringVar(value=WHOLE_SYSTEM_LABEL)
    frame.source_combo = ctk.CTkComboBox(
        sources, variable=frame.source_var, state="readonly",
        fg_color=P.sunken, border_color=P.line, button_color=P.line,
        dropdown_fg_color=P.surface, dropdown_hover_color=P.accent,
    )
    frame.source_combo.grid(row=1, column=0, sticky="ew", padx=(0, 48), pady=(4, 0))
    frame.refresh_sources_button = ctk.CTkButton(
        sources, text="", font=(ICONOS, 13), width=36, height=28,
        fg_color=P.sunken, hover_color=P.line, command=frame._refresh_audio_sources,
    )
    frame.refresh_sources_button.grid(row=1, column=0, sticky="e", padx=(0, 8), pady=(4, 0))
    frame.mic_var = tk.StringVar()
    frame.mic_combo = ctk.CTkComboBox(
        sources, variable=frame.mic_var, state="readonly",
        fg_color=P.sunken, border_color=P.line, button_color=P.line,
        dropdown_fg_color=P.surface, dropdown_hover_color=P.accent,
    )
    frame.mic_combo.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=(4, 0))

    consent = ctk.CTkFrame(col_der, fg_color=P.sunken, corner_radius=RADIO["panel"])
    consent.pack(fill=tk.X, pady=(0, 8))
    ctk.CTkLabel(
        consent,
        text=(
            "Gemini procesa la pregunta del audio del sistema. Tu respuesta del micrófono se transcribe localmente y se incorpora al historial."
            if resolver
            else "Gemini procesa el audio del entrevistador. Tu voz se transcribe localmente y se envía como texto para mantener el contexto."
        ),
        wraplength=840, justify=tk.LEFT, font=(FUENTES[0], 11), text_color=P.muted,
    ).pack(anchor=tk.W, padx=12, pady=10)
    # On by default so Historial can play the interview back.
    frame.record_var = tk.BooleanVar(value=True)
    ctk.CTkCheckBox(
        col_der,
        text=(
            "Guardar audio de las preguntas y tus respuestas"
            if resolver
            else "Guardar audio de la entrevista (ambos) — activado, podés reproducirlo en Historial"
        ),
        variable=frame.record_var, fg_color=P.danger, hover_color=P.danger,
        border_color=P.line, text_color=P.text,
    ).pack(anchor=tk.W)
    ctk.CTkLabel(
        col_der,
        text=(
            "Usá auriculares: la pregunta llega desde la llamada y tu respuesta se toma por el micrófono."
            if resolver
            else "Tip: usá auriculares para evitar eco entre el sistema y el micrófono."
        ),
        font=(FUENTES[0], 10), text_color=P.muted,
    ).pack(anchor=tk.W, pady=(6, 12))
    frame.start_button = ctk.CTkButton(
        col_der,
        text="Empezar a resolver" if resolver else "Iniciar entrevista",
        command=frame.start_session,
        height=40, **{**PRIMARIO, "font": (FUENTES[0], 12, "bold")},
    )
    frame.start_button.pack(anchor=tk.E, pady=(0, 4))
    frame._apply_simulation_mode_ui()
    if resolver:
        # El botón queda bloqueado hasta que alguna fuente tenga material real.
        frame.start_ready_label = ctk.CTkLabel(
            col_der, text="", font=(FUENTES[0], 10), text_color=P.muted,
        )
        frame.start_ready_label.pack(anchor=tk.E, padx=18, pady=(0, 18))
        frame._apply_context_source_state()


def build_closing(frame) -> None:
    resolver = frame._fixed_mode == "resolver"
    frame.closing = ctk.CTkFrame(frame, fg_color=P.surface, corner_radius=RADIO["panel"])
    ctk.CTkLabel(
        frame.closing,
        text="Resolución finalizada" if resolver else "Entrevista lista",
        font=(FUENTES[0], 18, "bold"), text_color=P.accent,
    ).pack(pady=(24, 6))
    frame.closing_summary = ctk.CTkLabel(frame.closing, text="", font=(FUENTES[0], 12), text_color=P.muted)
    frame.closing_summary.pack(pady=(0, 8))
    frame.closing_hint = ctk.CTkLabel(
        frame.closing,
        text="El audio se está guardando en Historial para que puedas escucharlo.",
        font=(FUENTES[0], 11), text_color=P.accent,
    )
    frame.closing_hint.pack(pady=(0, 14))
    actions = ctk.CTkFrame(frame.closing, fg_color="transparent")
    actions.pack(pady=(0, 24))
    ctk.CTkButton(
        actions,
        text="Guardar preguntas y respuestas" if resolver else "Guardar con nombre",
        command=frame.save_session, **PRIMARIO,
    ).pack(side=tk.LEFT, padx=6)
    ctk.CTkButton(
        actions,
        text="Resolver otra pregunta" if resolver else "Nueva entrevista",
        command=frame.reset_session, **SECUNDARIO,
    ).pack(side=tk.LEFT, padx=6)
    ctk.CTkButton(
        actions, text="Descartar", command=frame.discard_session, **TERCIARIO,
    ).pack(side=tk.LEFT, padx=6)


def apply_simulation_mode_ui(frame) -> None:
    """Adapt headers, audio controls and active layout to the selected mode."""
    current_mode = getattr(frame, "_current_mode", None)
    copy = mode_ui_copy(current_mode, frame._fixed_mode)
    if hasattr(frame, "header_title") and frame._fixed_mode in {"resolver", "practica_oral"}:
        frame.header_title.configure(text=copy["header_title"])
        frame.header_subtitle.configure(text=copy["header_subtitle"])
        if copy["header_subtitle"]:
            if not frame.header_subtitle.winfo_manager():
                frame.header_subtitle.pack(
                    after=frame._header_bar, anchor=tk.W, padx=24, pady=(0, 10)
                )
        else:
            frame.header_subtitle.pack_forget()
        if hasattr(frame, "prep_subtitle"):
            frame.prep_subtitle.configure(text=copy["prep_subtitle"])
    if not hasattr(frame, "start_button"):
        return
    simulation = current_mode in SIMULATION_MODES
    frame.start_button.configure(text=copy["start_text"])
    if not hasattr(frame, "source_combo"):
        return
    if simulation:
        frame.source_label.grid_remove()
        frame.source_combo.grid_remove()
        frame.refresh_sources_button.grid_remove()
    else:
        frame.source_label.grid()
        frame.source_combo.grid()
        frame.refresh_sources_button.grid()
    if hasattr(frame, "candidate_box") and frame._fixed_mode in {"resolver", "practica_oral"}:
        if current_mode == "practica_oral":
            frame.candidate_box.configure(height=145)
            frame.candidate_transcript_label.grid(row=2, column=0, sticky="w", pady=(8, 0))
            frame.candidate_box.grid(row=3, column=0, sticky="ew", pady=(3, 0))
        else:
            frame.candidate_box.configure(height=64)
            frame.candidate_transcript_label.grid_remove()
            frame.candidate_box.grid_remove()
    if hasattr(frame, "question_label") and frame._fixed_mode in {"resolver", "practica_oral"}:
        title_lbl = getattr(frame.question_label, "_title_label", None)
        if title_lbl is not None:
            title_lbl.configure(text=copy["question_title"])
        if not frame._qa_history and frame._simulation_session is None:
            frame._set_question_text(copy["question_idle"])
        for lbl, text in zip(frame.reply_titles, copy["reply_titles"]):
            lbl.configure(text=text)
        for box in frame.reply_boxes:
            if not getattr(box, "_reply_text", ""):
                frame._set_box_text(box, copy["reply_idle"])
