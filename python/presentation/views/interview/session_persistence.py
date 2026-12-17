"""Armado de transcripciones y guardado/descarte de sesiones en Historial."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
import re
import tkinter as tk

import config
from config import logger
from core.domain.entities import TranscriptionRecord
from design.tokens import OSCURO
from presentation.views.interview.constants import FrameDeps

P = OSCURO


class SessionPersistence:
    """Compone el texto final de la sesión y lo persiste en disco y SQLite."""

    def __init__(self, frame, deps: FrameDeps) -> None:
        self.frame = frame
        self.deps = deps

    def combined_transcript(self) -> str:
        frame = self.frame
        interviewer = frame.interviewer_box.get("1.0", tk.END).strip()
        candidate = frame.candidate_box.get("1.0", tk.END).strip()
        if frame._simulation_session is not None:
            if not interviewer and not candidate and not frame._qa_history:
                return ""
            academic = frame._simulation_type == "academic" or frame._fixed_mode in {"resolver", "practica_oral"}
            interviewer_role = "PROFESOR IA" if academic else "ENTREVISTADOR IA"
            candidate_role = "ESTUDIANTE" if academic else "CANDIDATO"
            report = frame._simulation_session.report()
            report_text = f"\n\nDEVOLUCIÓN\n{report}" if report else ""
            if frame._qa_history:
                turns = self.simulation_history_text(interviewer_role, candidate_role)
                return f"{turns}{report_text}\n"
            return f"{interviewer_role}\n{interviewer}\n\n{candidate_role}\n{candidate}{report_text}\n"
        if frame._fixed_mode == "resolver":
            labels = ("RESPUESTA CORTA", "RESPUESTA AMPLIADA")
            if frame._qa_history:
                turns = self.history_as_text(labels)
                user_answer = f"\n\nTU RESPUESTA\n{candidate}" if candidate else ""
                heard = f"\n\nTRANSCRIPCIÓN ESCUCHADA\n{interviewer}" if interviewer else ""
                return f"{turns}{user_answer}{heard}\n"
            answers = [
                (labels[i] if i < len(labels) else f"RESPUESTA {i + 1}", text)
                for i, box in enumerate(frame.reply_boxes)
                if (text := box._reply_text.strip())
            ]
            if not interviewer and not answers:
                return ""
            answer_text = "\n\n".join(f"{label}\n{text}" for label, text in answers)
            user_answer = f"\n\nTU RESPUESTA\n{candidate}" if candidate else ""
            return f"PREGUNTA\n{interviewer}\n\n{answer_text}{user_answer}\n"
        if not interviewer and not candidate:
            return ""
        base = f"ENTREVISTADOR\n{interviewer}\n\nCANDIDATO\n{candidate}\n"
        if frame._qa_history:
            turns = self.history_as_text(("RESPUESTA", "DETALLES Y EJEMPLOS"))
            return f"{base}\nSUGERENCIAS DEL COACH\n\n{turns}\n"
        return base

    def simulation_history_text(self, interviewer_role: str, candidate_role: str) -> str:
        blocks = []
        for number, entry in enumerate(self.frame._qa_history, start=1):
            question = entry["pregunta"].strip()
            answer = entry.get("respuesta_usuario", "").strip()
            feedback = "\n\n".join(
                text for raw in entry["respuestas"] if (text := raw.strip())
            )
            if not (question or answer or feedback):
                continue
            block = f"{interviewer_role} · PREGUNTA {number}\n{question}"
            if answer:
                block += f"\n\n{candidate_role}\n{answer}"
            if feedback:
                block += f"\n\nDEVOLUCIÓN\n{feedback}"
            if entry["ideas"]:
                block += "\n\nFORTALEZAS\n" + " • ".join(entry["ideas"])
            blocks.append(block)
        return "\n\n".join(blocks)

    def history_as_text(self, labels: tuple[str, ...]) -> str:
        blocks = []
        for number, entry in enumerate(self.frame._qa_history, start=1):
            answers = "\n\n".join(
                f"{labels[i] if i < len(labels) else f'RESPUESTA {i + 1}'}\n{text}"
                for i, raw in enumerate(entry["respuestas"])
                if (text := raw.strip())
            )
            question = entry["pregunta"].strip()
            if not question and not answers:
                continue
            block = f"PREGUNTA {number}\n{question}"
            if answers:
                block += f"\n\n{answers}"
            blocks.append(block)
        return "\n\n".join(blocks)

    def audio_ready(self) -> tuple[bool, object | None]:
        wav = getattr(self.frame.worker, "current_wav_path", None)
        has_audio = bool(wav) and os.path.exists(wav) and os.path.getsize(wav) > 44
        return has_audio, wav

    def register_in_history(self) -> None:
        frame = self.frame
        if config.repository is None:
            return
        has_audio, wav = self.audio_ready()
        txt = getattr(frame.worker, "current_transcript_path", None)
        has_txt = bool(txt) and os.path.exists(txt)
        transcript = self.combined_transcript()
        if not transcript and has_txt:
            try:
                with open(txt, encoding="utf-8") as fh:
                    transcript = fh.read().strip()
            except Exception as exc:
                logger.exception("Failed reading interview transcript: %s", exc)
        if not has_audio and not transcript and not has_txt:
            frame._set_status("Sin audio ni texto para guardar", P.danger)
            return
        if has_audio:
            file_path = str(wav)
        elif has_txt:
            file_path = str(txt)
        else:
            frame.out_dir.mkdir(parents=True, exist_ok=True)
            stamp = dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            prefix = "resolucion" if frame._fixed_mode == "resolver" else "entrevista"
            file_path = str(frame.out_dir / f"{prefix}_{stamp}.txt")
            Path(file_path).write_text(transcript, encoding="utf-8")
        secs = int(getattr(frame.worker, "duration_seconds", 0) or 0)
        try:
            config.repository.save(
                TranscriptionRecord(
                    file_path=file_path,
                    file_name=(
                        f"Resolución {dt.datetime.now():%Y-%m-%d %H.%M}"
                        if frame._fixed_mode == "resolver"
                        else f"Entrevista {dt.datetime.now():%Y-%m-%d %H.%M}"
                    ),
                    duration=f"{secs // 60:02d}:{secs % 60:02d}",
                    transcription=transcript,
                    language="es" if frame._fixed_mode == "resolver" else "en",
                )
            )
            frame._set_status(
                "Guardada en Historial (con audio)" if has_audio else "Guardada en Historial",
                P.accent,
            )
            if hasattr(frame, "closing_hint"):
                frame.closing_hint.configure(
                    text=(
                        "Lista en Historial — abrí la pestaña y tocá para escuchar."
                        if has_audio
                        else "Texto guardado en Historial (sin audio para reproducir)."
                    ),
                    text_color=P.accent if has_audio else P.muted,
                )
        except Exception as exc:
            logger.exception("Failed saving interview to history: %s", exc)
            frame._set_status("Error al guardar", P.danger)

    def save_session(self) -> None:
        frame = self.frame
        combined = self.combined_transcript()
        resolver = frame._fixed_mode == "resolver"
        title = "Resolver preguntas" if resolver else "Entrevista"
        if not combined:
            self.deps.show_warning(
                frame, title,
                "No hay preguntas para guardar." if resolver else "No hay conversación para guardar.",
            )
            return
        name = self.deps.ask_input(
            frame,
            "Guardar resolución" if resolver else "Guardar entrevista",
            "Nombre del tema:" if resolver else "Nombre de la entrevista:",
        )
        if not name:
            return
        safe = re.sub(r'[\\/*?:"<>|]', "_", name.strip())
        frame.out_dir.mkdir(parents=True, exist_ok=True)
        path = Path(frame.out_dir) / f"{safe}.txt"
        path.write_text(combined, encoding="utf-8")
        has_audio, wav = self.audio_ready()
        file_path = str(wav) if has_audio else str(path)
        secs = int(getattr(frame.worker, "duration_seconds", 0) or 0)
        if config.repository is None:
            self.deps.show_error(frame, title, "No hay base de datos disponible.")
            return
        config.repository.save(TranscriptionRecord(
            file_path=file_path,
            file_name=safe,
            duration=f"{secs // 60:02d}:{secs % 60:02d}",
            transcription=combined,
            language="es" if resolver else "en",
        ))
        frame._set_status("Guardada", P.accent)
        msg = (
            "Guardada en Historial. Podés reproducir el audio con."
            if has_audio
            else "Guardada en Historial (solo texto; no hay audio para reproducir)."
        )
        self.deps.show_info(frame, title, msg)

    def discard_session(self) -> None:
        temp = getattr(self.frame.worker, "current_transcript_path", None)
        if temp:
            try:
                Path(temp).unlink(missing_ok=True)
            except OSError as exc:
                logger.debug("Could not remove temporary transcript %s: %s", temp, exc)
        self.frame.reset_session()
