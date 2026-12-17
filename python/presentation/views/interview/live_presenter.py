"""Drenado de colas del worker, render de respuestas del coach, copiar y TTS."""

from __future__ import annotations

import queue
import re
import tkinter as tk

from config import logger
from design.tokens import OSCURO
from presentation.views.interview.constants import FrameDeps, NO_IDEAS
from presentation.views.keyword_text import insert_marked

P = OSCURO


class LivePresenter:
    """Drena colas de transcripción/coach y actualiza las tarjetas de respuesta."""

    # Tope en pantalla: la transcripción completa vive en transcript_*.txt.
    _BOX_MAX_LINES = 1200
    _BOX_TRIM_LINES = 300

    def __init__(self, frame, deps: FrameDeps) -> None:
        self.frame = frame
        self.deps = deps

    def drain_queues(self) -> None:
        frame = self.frame
        while not frame.status_queue.empty():
            status = frame.status_queue.get_nowait()
            if status.startswith(("Resolviendo pregunta", "Generando sugerencias")):
                frame._set_answer_loading(True)
            if not frame._session_paused:
                frame._set_status(status)
            if status.startswith("Error de micrófono") and not frame._mic_error_shown:
                frame._mic_error_shown = True
                self.deps.show_error(frame, "Micrófono", status)
        frame._append_batch(frame.interviewer_box, "interviewer", frame.interviewer_queue)
        frame._append_batch(frame.candidate_box, "candidate", frame.candidate_queue)
        while not frame.assist_queue.empty():
            frame._apply_assist(frame.assist_queue.get_nowait())
        frame.after(100, frame._drain_queues)

    def append_batch(self, box, role: str, source: "queue.Queue[str]") -> None:
        frame = self.frame
        items = []
        while not source.empty():
            items.append(source.get_nowait())
        if not items:
            return
        if (
            role == "candidate"
            and frame._simulation_session is not None
            and getattr(frame._simulation_session, "simulation_type", "") == "academic"
            and not frame._simulation_answering
        ):
            return
        if role == "interviewer":
            box.insert(tk.END, "".join(items))
        else:
            prefix = "" if box.get("1.0", "1.1") == "" else "\n"
            box.insert(tk.END, prefix + "\n".join(items))
        try:
            if int(str(box.index("end-1c")).split(".")[0]) > self._BOX_MAX_LINES:
                box.delete("1.0", f"{self._BOX_TRIM_LINES}.0")
        except (ValueError, tk.TclError) as exc:
            logger.debug("Skipping transcript trim: %s", exc)
        box.see(tk.END)
        if role == "candidate":
            for text in items:
                if frame._simulation_session is not None and frame._simulation_session.state != "completed":
                    frame._simulation_answer_parts.append(text)
                else:
                    frame.worker.add_candidate_turn(text)
            if items:
                frame._cancel_knowledge_check()
                frame._cancel_next_question_timer()
                frame._dismiss_knowledge_dialog()

    def apply_assist(self, assist) -> None:
        frame = self.frame
        partial = getattr(assist, "partial", False)
        frame._set_answer_loading(False)
        live = frame._history_index is None
        continuing_reply = (
            frame._current_mode == "resolver" and frame._history_open
            and bool(frame._qa_history[-1]["respuestas"][0])
        )
        pregunta = None
        if assist.pregunta_es or not partial:
            pregunta = assist.pregunta_es or "Pregunta detectada"
            if live:
                frame._set_question_text(pregunta)

        respuestas: list[str | None] = []
        for i, box in enumerate(frame.reply_boxes):
            text = assist.respuestas[i] if i < len(assist.respuestas) else ""
            if partial and not text:
                respuestas.append(None)
                continue
            respuestas.append(text)
            if live:
                box._reply_text = text
                marked = assist.marcadas[i] if i < len(assist.marcadas) else text
                frame._set_box_text(
                    box, marked or "Sin sugerencia", keywords=True,
                    keep_view=i == 0 and continuing_reply,
                )

        ideas = assist.ideas_clave or []
        if ideas or not partial:
            if live:
                frame.ideas_label.configure(
                    text="\n".join(f"• {idea}" for idea in ideas) if ideas else NO_IDEAS
                )
        else:
            ideas = None

        frame._history_record(
            pregunta=pregunta,
            respuestas=respuestas,
            ideas=ideas,
            sealed=not partial,
        )

    def set_answer_loading(self, loading: bool) -> None:
        frame = self.frame
        frame._answer_loading = loading
        if loading:
            frame._history_open = False
            frame.answer_loading_label.grid()
            frame._answer_loader.show("Generando respuesta nueva…", busy=True)
            if frame._history_index is None:
                for box in frame.reply_boxes:
                    box._reply_text = ""
                    frame._set_box_text(box, "Esperando respuesta…")
        else:
            frame._answer_loader.stop()
            frame.answer_loading_label.grid_remove()

    def set_box_text(self, box, text: str, keywords: bool = False, *, keep_view: bool = False) -> None:
        if keep_view:
            widget = box._textbox
            top = widget.index("@0,0")
            line = widget.dlineinfo(top)
        box.configure(state="normal")
        box.delete("1.0", tk.END)
        if keywords:
            insert_marked(box, text)
        else:
            box.insert("1.0", text)
        box.configure(state="disabled")
        getattr(box, "_on_set", lambda: None)()
        if keep_view and line is not None:
            widget.yview(top)
            restored = widget.dlineinfo(top)
            if restored is not None and restored[1] != line[1]:
                widget.yview_scroll(restored[1] - line[1], "pixels")

    def copy_text(self, text: str) -> None:
        frame = self.frame
        frame.clipboard_clear()
        frame.clipboard_append(text)
        frame._set_status("Respuesta copiada", P.accent)

    def copy_reply(self, index: int) -> None:
        text = self.frame.reply_boxes[index]._reply_text
        if text:
            self.copy_text(text)

    def speak_reply(self, index: int) -> None:
        text = self.frame.reply_boxes[index]._reply_text
        if text:
            self.deps.tts_provider().speak_async(text)
            self.frame._set_status("Reproduciendo respuesta", P.accent)

    def speak_word_at(self, event) -> str | None:
        widget = event.widget
        text = ""
        try:
            if widget.tag_ranges("sel"):
                text = widget.get("sel.first", "sel.last").strip()
        except tk.TclError:
            text = ""
        if not text:
            idx = widget.index(f"@{event.x},{event.y}")
            start = widget.index(f"{idx} wordstart")
            end = widget.index(f"{idx} wordend")
            text = widget.get(start, end).strip()
        if not text or not re.search(r"[A-Za-z]", text):
            return None
        self.deps.tts_provider().speak_async(text)
        self.frame._set_status(f"Reproduciendo: {text[:40]}", P.accent)
        return "break"
