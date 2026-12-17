"""Flujo principal del simulacro de entrevista y práctica oral con profesor IA."""

from __future__ import annotations

import threading
import tkinter as tk

from design.tokens import OSCURO
from infrastructure.services import interview_simulation
from presentation.views.interview.constants import FrameDeps

P = OSCURO


class SimulationController:
    """Controla turnos, pistas, envío de respuestas, reintentos y cierre del simulacro."""

    def __init__(self, frame, deps: FrameDeps) -> None:
        self.frame = frame
        self.deps = deps

    def start(self, context: str, answer_lang: str, simulation_type: str = "interview") -> None:
        frame = self.frame
        frame._session_ended = False
        frame._session_paused = False
        frame._simulation_answer_parts = []
        frame._simulation_busy = True
        frame._simulation_type = simulation_type
        frame._simulation_session = interview_simulation.InterviewSimulationSession(
            context=context,
            answer_lang=answer_lang if answer_lang in ("es", "en") else "es",
            simulation_type=simulation_type,
        )
        frame.show_active()
        if simulation_type == "academic":
            for btn in (
                frame.start_answer_button, frame.hint_button, frame.mastered_button,
                frame.dont_know_button, frame.read_question_button,
            ):
                btn.pack(side=tk.RIGHT, padx=(0, 8))
                btn.configure(state="disabled")
        else:
            frame.complete_answer_button.pack(side=tk.RIGHT, padx=(0, 8))
            frame.complete_answer_button.configure(state="disabled")
        frame.pause_button.pack_forget()
        frame._set_question_text("Preparando la primera pregunta…", busy=True)
        frame._set_status(
            "Preparando profesor IA" if simulation_type == "academic" else "Preparando simulacro",
            P.accent,
            busy=True,
        )

        def work():
            try:
                turn = frame._simulation_session.start()
            except Exception as exc:
                frame.after(0, lambda message=str(exc): frame._simulation_failed(message))
                return
            frame.after(0, lambda: frame._apply_simulation_turn(turn))

        threading.Thread(target=work, daemon=True).start()

    def apply_turn(self, turn) -> None:
        frame = self.frame
        frame._simulation_busy = False
        live = frame._history_index is None
        if turn.feedback and live:
            frame.reply_boxes[0]._reply_text = turn.feedback
            frame._set_box_text(frame.reply_boxes[0], turn.feedback)
        raw_example_answer = getattr(turn, "example_answer", "")
        example_answer = (
            raw_example_answer.strip() if isinstance(raw_example_answer, str) else ""
        )
        improvement_text = None
        if turn.improvements or example_answer:
            sections = []
            if turn.improvements:
                sections.append("Para mejorar:\n" + " • ".join(turn.improvements))
            if example_answer:
                sections.append("Ejemplo de respuesta mejorada:\n" + example_answer)
            improvement_text = "\n\n".join(sections)
            if live:
                frame.reply_boxes[1]._reply_text = improvement_text
                frame._set_box_text(frame.reply_boxes[1], improvement_text)
        if turn.strengths and live:
            frame.ideas_label.configure(text="Fortalezas: " + " • ".join(turn.strengths))
        if turn.feedback or improvement_text or turn.strengths:
            frame._history_record(
                respuestas=[turn.feedback or None, improvement_text],
                ideas=list(turn.strengths) if turn.strengths else None,
                sealed=True,
            )
        if turn.action == "finish":
            frame._finish_simulation()
            return
        simulation_type = getattr(frame._simulation_session, "simulation_type", "interview")
        has_learning_feedback = bool(turn.feedback or turn.improvements or example_answer)
        if simulation_type == "academic" and has_learning_feedback:
            frame._pending_simulation_turn = turn
            frame.candidate_listener.pause()
            for btn in (
                frame.complete_answer_button, frame.hint_button, frame.mastered_button,
                frame.dont_know_button, frame.read_question_button,
            ):
                btn.configure(state="disabled")
            frame._set_transcripts_visible(False)
            frame._set_status("Revisemos tu respuesta", P.accent, busy=True)
            frame._speak_learning_feedback(turn)
            return
        frame._present_simulation_question(turn)

    def present_question(self, turn) -> None:
        frame = self.frame
        frame._pending_simulation_turn = None
        frame._set_transcripts_visible(True)
        frame._simulation_current_question = turn.question
        if frame._history_index is None:
            frame._set_question_text(turn.question)
        frame._history_open = False
        frame._history_record(pregunta=turn.question)
        existing = frame.interviewer_box.get("1.0", tk.END).strip()
        frame.interviewer_box.insert(tk.END, ("\n" if existing else "") + turn.question)
        frame.interviewer_box.see(tk.END)
        frame._simulation_answer_parts = []
        frame._simulation_answering = False
        simulation_type = getattr(frame._simulation_session, "simulation_type", "interview")
        frame.complete_answer_button.configure(
            state="disabled" if simulation_type == "academic" else "normal"
        )
        if simulation_type == "academic":
            frame.complete_answer_button.pack_forget()
            frame.start_answer_button.pack(side=tk.RIGHT, padx=(0, 8))
            frame.start_answer_button.configure(state="normal")
        for btn in (
            frame.hint_button, frame.mastered_button,
            frame.dont_know_button, frame.read_question_button,
        ):
            btn.configure(state="normal")
        if simulation_type == "academic":
            frame._speak_simulation_question()
            return
        frame._resume_simulation_answer_capture()
        frame._set_status("Respondé y confirmá cuando termines", P.accent)

    def request_hint(self) -> None:
        frame = self.frame
        if frame._simulation_busy or frame._simulation_session is None:
            return
        frame._simulation_busy = True
        frame.hint_button.configure(state="disabled")
        frame.candidate_listener.pause()
        frame._set_status("Preparando una pista", P.accent, busy=True)

        def work():
            try:
                hint = frame._simulation_session.hint()
            except Exception as exc:
                frame.after(0, lambda message=str(exc): frame._simulation_failed(message))
                return
            frame.after(0, lambda: frame._apply_simulation_hint(hint))

        threading.Thread(target=work, daemon=True).start()

    def skip_mastered_question(self) -> None:
        frame = self.frame
        if frame._simulation_busy or frame._simulation_session is None:
            return
        self.deps.tts_provider().stop()
        frame._cancel_knowledge_check()
        frame._cancel_next_question_timer()
        frame._dismiss_knowledge_dialog()
        frame._simulation_busy = True
        frame.candidate_listener.pause()
        for button in (
            frame.start_answer_button, frame.complete_answer_button,
            frame.hint_button, frame.mastered_button,
            frame.dont_know_button, frame.read_question_button,
        ):
            button.configure(state="disabled")
        frame._set_status("Buscando otra pregunta", P.accent, busy=True)

        def work():
            try:
                turn = frame._simulation_session.skip_mastered_question()
            except Exception as exc:
                frame.after(0, lambda message=str(exc): frame._simulation_failed(message))
                return
            frame.after(0, lambda: frame._apply_simulation_turn(turn))

        threading.Thread(target=work, daemon=True).start()

    def submit_dont_know(self) -> None:
        frame = self.frame
        if frame._simulation_busy or frame._simulation_session is None:
            return
        self.deps.tts_provider().stop()
        frame._simulation_answer_parts = [
            "No lo sé. Explicame el concepto y mostrame un ejemplo."
        ]
        frame._simulation_answering = True
        frame._submit_simulation_answer()

    def apply_hint(self, hint: str) -> None:
        frame = self.frame
        frame._simulation_busy = False
        text = f"Pista: {hint}"
        if frame._history_index is None:
            frame.reply_boxes[0]._reply_text = text
            frame._set_box_text(frame.reply_boxes[0], text)
        frame._history_record(respuestas=[text, None])
        frame.hint_button.configure(state="normal")
        if frame._simulation_answering:
            frame.candidate_listener.resume()
            frame._set_status("Pista lista; seguí respondiendo", P.accent)
        else:
            frame._set_status("Pista lista; empezá cuando estés listo", P.accent)

    def submit_answer(self) -> None:
        frame = self.frame
        if frame._simulation_busy or frame._simulation_session is None:
            return
        frame._cancel_knowledge_check()
        frame._cancel_next_question_timer()
        frame._simulation_busy = True
        frame.candidate_listener.pause()
        for btn in (
            frame.complete_answer_button, frame.start_answer_button,
            frame.hint_button, frame.mastered_button,
            frame.dont_know_button, frame.read_question_button,
        ):
            btn.configure(state="disabled")
        frame._set_status("Completando transcripción", P.accent, busy=True)

        def drain_work():
            frame.candidate_listener.wait_until_idle(timeout=10.0)
            frame.after(0, frame._submit_drained_simulation_answer)

        threading.Thread(target=drain_work, daemon=True).start()

    def submit_drained_answer(self) -> None:
        frame = self.frame
        frame._append_batch(frame.candidate_box, "candidate", frame.candidate_queue)
        answer = " ".join(frame._simulation_answer_parts).strip()
        if not answer:
            frame._simulation_busy = False
            for btn in (
                frame.start_answer_button, frame.hint_button, frame.mastered_button,
                frame.dont_know_button, frame.read_question_button,
            ):
                btn.configure(state="normal")
            self.deps.show_info(frame, "Simulacro", "Respondé por micrófono antes de continuar.")
            return
        frame._history_record(respuesta_usuario=answer)
        frame._simulation_answer_parts = []
        frame.candidate_box.delete("1.0", tk.END)
        frame._set_status("Evaluando tu respuesta", P.accent, busy=True)

        def work():
            try:
                turn = frame._simulation_session.submit_answer(answer)
            except Exception as exc:
                frame.after(0, lambda message=str(exc): frame._simulation_failed(message))
                return
            frame.after(0, lambda: frame._apply_simulation_turn(turn))

        threading.Thread(target=work, daemon=True).start()

    def retry_buttons(self) -> list:
        frame = self.frame
        mode = getattr(frame._simulation_session, "simulation_type", "") or getattr(
            frame, "_simulation_type", "interview"
        )
        names = (
            (
                "start_answer_button",
                "complete_answer_button",
                "hint_button",
                "mastered_button",
                "dont_know_button",
                "read_question_button",
            )
            if mode == "academic"
            else ("complete_answer_button",)
        )
        existing = []
        for name in names:
            widget = getattr(frame, name, None)
            if widget is None:
                continue
            try:
                if not widget.winfo_exists():
                    continue
            except Exception:
                continue
            existing.append(widget)
        packed = [w for w in existing if frame._widget_is_packed(w)]
        return packed or existing

    @staticmethod
    def widget_is_packed(widget) -> bool:
        try:
            return bool(widget.winfo_manager())
        except Exception:
            return False

    def failed(self, message: str) -> None:
        frame = self.frame
        frame._simulation_busy = False
        for button in frame._simulation_retry_buttons():
            try:
                button.configure(state="normal")
            except Exception:
                continue
        frame.candidate_listener.resume()
        frame._set_status("Error en el simulacro", P.danger)
        self.deps.show_error(frame, "Simulacro", message)

    def finish(self) -> None:
        frame = self.frame
        frame.candidate_listener.stop()
        # Callar la voz antes de desarmar la pantalla evita on_done viejos en la próxima sesión.
        self.deps.tts_provider().stop()
        frame._session_ended = True
        report = frame._simulation_session.report() if frame._simulation_session else "Simulacro finalizado."
        frame.reply_boxes[0]._reply_text = report
        frame._set_box_text(frame.reply_boxes[0], report)
        for btn in (
            frame.complete_answer_button, frame.start_answer_button,
            frame.hint_button, frame.mastered_button,
            frame.dont_know_button, frame.read_question_button,
        ):
            btn.pack_forget()
        frame._cancel_next_question_timer()
        frame.next_question_button.pack_forget()
        frame.show_closing()
        frame.closing_summary.configure(text=report)
        frame.closing_hint.configure(
            text="La devolución queda incluida en el texto de la sesión.", text_color=P.accent
        )
        frame._set_status("Simulacro finalizado", P.accent)
