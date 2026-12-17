"""Ciclo de vida de la sesión: inicio, pausa, detención, cierre y reinicio."""

from __future__ import annotations

import tkinter as tk

import config
from config import logger
from design.tokens import OSCURO
from infrastructure.services import (
    interview_live,
    interview_simulation,
    notebooklm_service,
    resolver_material,
)
from presentation.views.interview.constants import (
    FrameDeps,
    MODE_SETTING_KEY,
    RESOLVER_MODE_SETTING_KEY,
)
from presentation.views.interview_config import (
    ALL_PLACEHOLDERS,
    LANG_LABELS,
    MODE_LABELS,
    SIMULATION_MODES,
    mode_ui_copy,
)

P = OSCURO


class SessionRunner:
    """Orquesta arranque, pausa, parada y reinicio de sesiones vivas y simulacros."""

    def __init__(self, frame, deps: FrameDeps) -> None:
        self.frame = frame
        self.deps = deps

    def start_session(self) -> None:
        frame = self.frame
        selected_mode = MODE_LABELS.get(frame.mode_var.get(), "entrevista")
        configured = (
            interview_simulation.is_configured()
            if selected_mode in SIMULATION_MODES
            else interview_live.is_configured()
        )
        if not configured:
            self.deps.show_info(
                frame,
                "Resolver preguntas" if frame._fixed_mode == "resolver" else "Entrevista",
                "Configurá una clave Gemini en Ajustes antes de iniciar.",
            )
            return
        written_context = frame.context_box.get("1.0", tk.END).strip()
        if written_context in ALL_PLACEHOLDERS:
            written_context = ""
        uses_nlm = frame._uses_notebooklm()
        use_notebook = (
            uses_nlm and hasattr(frame, "use_notebook_var") and frame.use_notebook_var.get()
        )
        notebook_id = frame._active_notebook_id
        local_index = (
            resolver_material.index_path(frame._active_profile, notebook_id)
            if not uses_nlm and frame._fixed_mode == "resolver" and notebook_id else None
        )
        guide = notebooklm_service.cached_study_context(
            frame._load_setting, frame._active_profile, notebook_id
        ) if local_index is not None and notebook_id else ""
        if local_index is not None and not guide and not local_index.is_file():
            local_index = None
            frame._on_local_subject_change(None)
        written_ready = frame.use_written_context_var.get() and bool(written_context)
        if use_notebook and not (frame._active_notebook_context or written_ready):
            frame.notebook_combo.configure(border_color=P.danger)
            frame._set_notebook_status("Seleccioná y sincronizá una materia para continuar.", P.danger)
            frame.notebook_combo.focus_set()
            return
        if use_notebook and not frame._active_notebook_context:
            logger.info("Starting with written context while NotebookLM sync is pending")
        context_parts = []
        if frame.use_written_context_var.get() and written_context:
            context_parts.append(
                f"[Contexto escrito]\n{written_context}" if use_notebook else written_context
            )
        if use_notebook and frame._active_notebook_context:
            context_parts.append(frame._active_notebook_context)
        context = "\n\n".join(context_parts)
        if frame._fixed_mode in {"resolver", "practica_oral"} and not (context or local_index):
            self.deps.show_warning(
                frame,
                "Práctica oral" if uses_nlm else "Resolver preguntas",
                "Cargá o sincronizá material antes de empezar."
                if uses_nlm else "Cargá el material o elegí una materia local.",
            )
            frame._apply_context_source_state()
            return
        frame._save_context(written_context, frame._current_mode or "entrevista")
        assist_mode = selected_mode
        if config.repository is not None:
            try:
                setting_key = (
                    RESOLVER_MODE_SETTING_KEY
                    if frame._fixed_mode == "resolver"
                    else MODE_SETTING_KEY
                )
                config.repository.set_setting(setting_key, assist_mode)
            except Exception as exc:
                logger.exception("Failed saving assist mode: %s", exc)
        answer_lang = interview_live.resolve_answer_lang(
            assist_mode, LANG_LABELS.get(frame.lang_var.get(), "en")
        )
        stt_lang = answer_lang if answer_lang in ("es", "en") else "en"
        if assist_mode in SIMULATION_MODES:
            simulation_type = "academic" if assist_mode == "practica_oral" else "interview"
            frame._start_simulation(context, answer_lang, simulation_type)
            return
        source_type, source_value = frame._source_map.get(
            frame.source_var.get(), ("loopback", None)
        )
        frame._session_ended = False
        frame._session_paused = False
        frame.pause_button.configure(text="Pausar")
        frame._mic_error_shown = False
        frame.show_active()
        frame._set_status("Conectando...", P.accent, busy=True)
        frame.worker.start(
            language=stt_lang, out_dir=frame.out_dir, source_type=source_type,
            source_val=source_value, translate=False,
            save_audio=frame.record_var.get(), interview_mode=True,
            interview_context=resolver_material.ResolverMaterial(
                local_index, context, context, guide=guide, title=frame._active_notebook_title or ""
            ) if local_index else context,
            interview_assist_mode=assist_mode,
            interview_answer_lang=answer_lang,
            assist_queue=frame.assist_queue,
        )
        frame.candidate_listener.start(
            frame._microphone_map.get(frame.mic_var.get()),
            language=answer_lang if answer_lang in ("es", "en") else None,
        )

    def finish_session(self) -> None:
        frame = self.frame
        if frame._simulation_session is not None and frame._simulation_session.state != "completed":
            frame._simulation_session.finish()
            frame._finish_simulation()
            return
        frame.stop_session()
        frame._session_ended = True
        frame.show_closing()
        frame._set_status("Finalizada")
        frame.after(1500, frame._register_in_history)

    def toggle_pause(self) -> None:
        frame = self.frame
        if frame._session_paused:
            frame.worker.resume()
            frame.candidate_listener.resume()
            frame._session_paused = False
            frame.pause_button.configure(text="Pausar")
            frame._set_status(
                "Grabando audio" if frame.record_var.get() else "Sesión activa",
                P.danger if frame.record_var.get() else P.accent,
            )
            return
        if not (frame.worker.is_running() or frame.candidate_listener.is_running()):
            return
        frame.worker.pause()
        frame.candidate_listener.pause()
        frame._session_paused = True
        frame.pause_button.configure(text="Reanudar")
        frame._set_status("En pausa", P.warn)

    def stop_session(self) -> None:
        frame = self.frame
        frame.worker.stop()
        frame.candidate_listener.stop()
        frame._session_paused = False
        frame.pause_button.configure(text="Pausar")

    def reset_session(self) -> None:
        frame = self.frame
        self.deps.tts_provider().stop()
        frame.stop_session()
        frame._cancel_knowledge_check()
        frame._cancel_next_question_timer()
        try:
            frame.next_question_button.configure(state="disabled")
            frame.next_question_button.pack_forget()
        except tk.TclError as exc:
            logger.debug("next_question_button unavailable during reset: %s", exc)
        for dialog_name in ("_knowledge_dialog", "_next_question_dialog"):
            dialog = getattr(frame, dialog_name, None)
            if dialog is not None:
                try:
                    dialog.destroy()
                except tk.TclError as exc:
                    logger.debug("%s already destroyed: %s", dialog_name, exc)
                setattr(frame, dialog_name, None)
        frame._close_history_window()
        frame._history_window_body = None
        frame._qa_history = []
        frame._history_index = None
        frame._history_open = False
        frame.history_bar.pack_forget()
        frame._simulation_session = None
        frame._simulation_type = "interview"
        frame._simulation_answer_parts = []
        frame._simulation_answering = False
        frame._simulation_busy = False
        frame._pending_simulation_turn = None
        for btn in (
            frame.complete_answer_button, frame.start_answer_button, frame.hint_button,
            frame.mastered_button, frame.dont_know_button, frame.read_question_button,
        ):
            btn.pack_forget()
        frame.pause_button.pack(side=tk.RIGHT, padx=(0, 8))
        for box in (frame.interviewer_box, frame.candidate_box):
            box.delete("1.0", tk.END)
        copy = mode_ui_copy(frame._current_mode, frame._fixed_mode)
        frame._set_question_text(copy["question_idle"])
        for box in frame.reply_boxes:
            box._reply_text = ""
            frame._set_box_text(box, copy["reply_idle"])
        frame.show_preparation()
