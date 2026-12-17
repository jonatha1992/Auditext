"""Lectura por voz (TTS), barge-in y temporizadores del simulacro/práctica oral."""

from __future__ import annotations

import queue
import tkinter as tk

from config import logger
from design.tokens import OSCURO
from presentation.views.interview.constants import FrameDeps

P = OSCURO


class SimulationPacing:
    """Maneja TTS, captura de respuesta y temporizadores de avance del simulacro."""

    def __init__(self, frame, deps: FrameDeps) -> None:
        self.frame = frame
        self.deps = deps

    def speak_learning_feedback(self, turn) -> None:
        frame = self.frame
        parts = []
        if turn.feedback:
            parts.append(turn.feedback)
        if turn.improvements:
            parts.append("Para mejorar: " + ". ".join(turn.improvements))
        example = getattr(turn, "example_answer", "")
        if isinstance(example, str) and example.strip():
            parts.append("Ejemplo de respuesta mejorada: " + example.strip())
        spoken = " ".join(parts).strip()
        if not spoken:
            frame._show_next_question_dialog()
            return
        # Barge-in de la devolución: usable desde que arranca a hablar.
        frame.next_question_button.pack(side=tk.RIGHT, padx=(0, 8))
        frame.next_question_button.configure(state="normal")
        language = getattr(frame._simulation_session, "answer_lang", "es")
        self.deps.tts_provider().speak_async(
            spoken,
            language=language,
            on_done=lambda: frame.after(0, frame._show_next_question_dialog),
        )

    def resume_answer_capture(self) -> None:
        frame = self.frame
        answer_lang = getattr(frame._simulation_session, "answer_lang", "es")
        if frame.candidate_listener.is_running():
            frame.candidate_listener.resume()
        else:
            frame.candidate_listener.start(
                frame._microphone_map.get(frame.mic_var.get()),
                language=answer_lang,
            )

    def start_answer(self) -> None:
        frame = self.frame
        if frame._simulation_busy or frame._simulation_session is None:
            return
        # Barge-in: corta la pregunta si todavía suena; el generation token cancela on_done.
        self.deps.tts_provider().stop()
        frame._cancel_knowledge_check()
        frame._cancel_next_question_timer()
        frame._dismiss_knowledge_dialog()
        frame._simulation_answer_parts = []
        frame.candidate_box.delete("1.0", tk.END)
        while True:
            try:
                frame.candidate_queue.get_nowait()
            except queue.Empty:
                break
        frame._simulation_answering = True
        frame.start_answer_button.configure(state="disabled")
        frame.start_answer_button.pack_forget()
        frame.complete_answer_button.pack(side=tk.RIGHT, padx=(0, 8))
        frame.complete_answer_button.configure(state="normal")
        frame.read_question_button.configure(state="normal")
        frame._resume_simulation_answer_capture()
        frame._set_status("Te escucho; terminá cuando completes tu respuesta", P.accent)

    def speak_question(self) -> None:
        frame = self.frame
        if not frame._simulation_current_question or frame._simulation_busy:
            return
        frame.candidate_listener.pause()
        frame.read_question_button.configure(state="disabled")
        frame._set_status("Leyendo la pregunta", P.accent, busy=True)
        language = getattr(frame._simulation_session, "answer_lang", "es")
        self.deps.tts_provider().speak_async(
            frame._simulation_current_question,
            language=language,
            on_done=lambda: frame.after(0, frame._question_speech_finished),
        )

    def question_speech_finished(self) -> None:
        frame = self.frame
        if frame._session_ended:
            return
        frame.read_question_button.configure(state="normal")
        if getattr(frame._simulation_session, "simulation_type", "") == "academic":
            frame.complete_answer_button.pack_forget()
            frame.start_answer_button.pack(side=tk.RIGHT, padx=(0, 8))
            frame.start_answer_button.configure(state="normal")
            frame.complete_answer_button.configure(state="disabled")
            frame._set_status("Cuando estés listo, iniciá tu respuesta", P.accent)
            frame._schedule_knowledge_check()
            return
        frame._resume_simulation_answer_capture()
        frame._set_status("Respondé y confirmá cuando termines", P.accent)

    def schedule_knowledge_check(self) -> None:
        frame = self.frame
        frame._cancel_knowledge_check()
        frame._knowledge_check_after_id = frame.after(10_000, frame._show_knowledge_check)

    def cancel_knowledge_check(self) -> None:
        frame = self.frame
        timer_id = frame._knowledge_check_after_id
        frame._knowledge_check_after_id = None
        if timer_id is not None:
            try:
                frame.after_cancel(timer_id)
            except tk.TclError as exc:
                logger.debug("Failed cancelling knowledge check timer: %s", exc)

    def show_knowledge_check(self) -> None:
        frame = self.frame
        frame._knowledge_check_after_id = None
        if (
            frame._session_ended
            or frame._simulation_busy
            or frame._simulation_answer_parts
            or frame._knowledge_dialog is not None
            or frame._simulation_answering
        ):
            return
        frame._set_status(
            "¿La sabés? Arrancá tu respuesta o pedí la explicación", P.accent
        )

    def dismiss_knowledge_dialog(self) -> None:
        frame = self.frame
        dialog = frame._knowledge_dialog
        frame._knowledge_dialog = None
        if dialog is not None:
            try:
                dialog.grab_release()
                dialog.destroy()
            except tk.TclError as exc:
                logger.debug("Knowledge dialog already dismissed: %s", exc)

    def cancel_next_question_timer(self) -> None:
        frame = self.frame
        timer_id = frame._next_question_after_id
        frame._next_question_after_id = None
        if timer_id is not None:
            try:
                frame.after_cancel(timer_id)
            except tk.TclError as exc:
                logger.debug("Failed cancelling next question timer: %s", exc)

    def show_next_question_dialog(self) -> None:
        frame = self.frame
        if frame._session_ended or frame._pending_simulation_turn is None:
            return
        frame.next_question_button.pack(side=tk.RIGHT, padx=(0, 8))
        frame.next_question_button.configure(state="normal")
        frame._next_question_dialog = True
        frame._set_status("Devolución lista · continuá cuando quieras", P.accent)
        frame._cancel_next_question_timer()
        grace_ms = self.deps.grace_ms_provider()
        if grace_ms is not None:
            frame._next_question_after_id = frame.after(
                grace_ms, frame._continue_to_next_question
            )

    def continue_to_next_question(self) -> None:
        frame = self.frame
        self.deps.tts_provider().stop()
        frame._cancel_next_question_timer()
        frame._next_question_dialog = None
        try:
            frame.next_question_button.configure(state="disabled")
            frame.next_question_button.pack_forget()
        except tk.TclError as exc:
            logger.debug("next_question_button unavailable on continue: %s", exc)
        turn = frame._pending_simulation_turn
        if turn is not None:
            frame._present_simulation_question(turn)
