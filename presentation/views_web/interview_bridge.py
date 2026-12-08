"""Puente de la ventana de Entrevista para pywebview.

Reusa por composición ``Transcriber``, ``CandidateListener`` y ``tts``: no
reimplementa captura ni coach. La clase solo drena las cuatro colas en un hilo
propio y expone un estado JSON que la plantilla ``interview.html`` lee con
``poll()``. No usa ``evaluate_js``: todo el tráfico Python->JS pasa por el
retorno de ``poll()``, así que no hay cruce de hilos sobre la UI.
"""

from __future__ import annotations

import datetime as dt
import queue
import re
import sys
import threading
import time
from pathlib import Path

import config
from config import logger
from core.domain.entities import TranscriptionRecord
from infrastructure.services import interview_live, tts
from infrastructure.services.candidate_listener import CandidateListener
from infrastructure.services.live_transcriber import (
    DEFAULT_DIR,
    WHOLE_SYSTEM_LABEL,
    Transcriber,
)

# Modos de la entrevista en vivo. ``simulacro`` queda *listado* (aparece en el
# desplegable) pero ``start_session`` lo rechaza: la simulación con IA sigue
# viviendo en InterviewFrame, no en la ventana web.
INTERVIEW_MODES = ("entrevista", "practica", "general")
SIMULATION_MODES = frozenset({"simulacro", "practica_oral"})

# Espejo de interview_frame.MODE_LABELS / LANG_LABELS, sin arrastrar el stack de
# Tk al importar este módulo.
MODE_LABELS = {
    "Entrevista laboral": "entrevista",
    "Práctica de idioma": "practica",
    "Conversación general": "general",
    "Simulacro con IA": "simulacro",
}
LANG_LABELS = {
    "Español": "es",
    "Inglés": "en",
    "El del examinador (automático)": "auto",
}

# Mismas claves de persistencia que interview_frame para no bifurcar settings.
_MODE_SETTING_KEY = "interview_assist_mode"
_LANG_SETTING_KEY = "interview_answer_lang"
_CONTEXT_SETTING_KEY = "interview_context"

_MAX_TURNS = 300


def _copy_to_clipboard(text: str) -> None:
    """Copia al portapapeles del sistema (Windows). No-op fuera de win32."""
    if sys.platform != "win32" or not text:
        return
    try:
        import ctypes

        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        if not user32.OpenClipboard(None):
            return
        try:
            user32.EmptyClipboard()
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, (len(text) + 1) * 2)
            if not handle:
                return
            ptr = kernel32.GlobalLock(handle)
            try:
                ctypes.windll.kernel32.lstrcpyW(ptr, text)
            finally:
                kernel32.GlobalUnlock(handle)
            user32.SetClipboardData(CF_UNICODETEXT, handle)
        finally:
            user32.CloseClipboard()
    except Exception:
        logger.debug("No se pudo copiar al portapapeles", exc_info=True)


class InterviewBridge:
    """API de pywebview para la entrevista en vivo. Thread-safe."""

    def __init__(self) -> None:
        self.interviewer_queue: "queue.Queue[str]" = queue.Queue()
        self.candidate_queue: "queue.Queue[str]" = queue.Queue()
        self.status_queue: "queue.Queue[str]" = queue.Queue()
        self.assist_queue: "queue.Queue" = queue.Queue()

        self.worker = Transcriber(self.interviewer_queue, self.status_queue)
        self.candidate_listener = CandidateListener(
            self.candidate_queue.put,
            self.status_queue.put,
            on_audio=self.worker.push_candidate_audio,
        )
        self.out_dir = DEFAULT_DIR

        self._lock = threading.Lock()
        self._stop = threading.Event()

        self._source_map: dict = {WHOLE_SYSTEM_LABEL: ("loopback", None)}
        self._mic_map: dict = {}

        self._mode = "entrevista"
        self._lang = "auto"
        self._context = ""
        self._load_saved_settings()

        self._phase = "preparacion"
        self._status = "Preparación"
        self._error: str | None = None
        self._paused = False
        self._started = False
        self._start_ts: float | None = None
        self._assist = None
        self._last_question = ""
        self._transcript: list[dict] = []
        self._interviewer_open: dict | None = None
        self._candidate_open: dict | None = None
        self._source_label = WHOLE_SYSTEM_LABEL
        self._saved = False

        self._drain_thread = threading.Thread(
            target=self._drain_loop, daemon=True, name="interview-bridge-drain"
        )
        self._drain_thread.start()

    # ------------------------------------------------------------------
    # js_api: preparación / sesión
    # ------------------------------------------------------------------

    def start_session(self, data: dict | None = None) -> None:
        data = data or {}
        mode = str(data.get("modo") or self._mode)
        lang = str(data.get("idioma") or self._lang)
        context = (data.get("contexto") or self._context).strip()

        with self._lock:
            self._error = None
            if mode in SIMULATION_MODES:
                self._error = "Simulacro con IA no disponible en esta versión"
                return
            if not interview_live.is_configured():
                self._error = "Configurá una clave Gemini en Ajustes antes de iniciar."
                return

            self._mode = mode if mode in INTERVIEW_MODES else "entrevista"
            self._lang = lang
            self._context = context
            answer_lang = interview_live.resolve_answer_lang(
                self._mode, LANG_LABELS.get(lang, "en")
            )
            stt_lang = answer_lang if answer_lang in ("es", "en") else "en"
            source_type, source_value = self._source_map.get(
                data.get("fuente"), ("loopback", None)
            )
            mic_name = self._mic_map.get(data.get("mic"))

            self._reset_runtime_state()
            self._phase = "activo"
            self._status = "Conectando..."
            self._paused = False
            self._started = True
            self._start_ts = time.time()
            self._saved = False
            self._source_label = data.get("fuente") or WHOLE_SYSTEM_LABEL

        self._persist_setting(_MODE_SETTING_KEY, self._mode)
        self._persist_setting(_LANG_SETTING_KEY, self._lang)
        self._persist_setting(_CONTEXT_SETTING_KEY, self._context)

        try:
            self.worker.start(
                language=stt_lang,
                out_dir=self.out_dir,
                source_type=source_type,
                source_val=source_value,
                translate=False,
                save_audio=True,
                interview_mode=True,
                interview_context=context,
                interview_assist_mode=self._mode,
                interview_answer_lang=answer_lang,
                assist_queue=self.assist_queue,
            )
            self.candidate_listener.start(
                mic_name,
                language=answer_lang if answer_lang in ("es", "en") else None,
            )
        except Exception as exc:
            logger.exception("No se pudo iniciar la entrevista")
            with self._lock:
                self._error = f"No se pudo iniciar la sesión: {exc}"
                self._phase = "preparacion"
                self._started = False
                self._start_ts = None

    def stop_session(self) -> None:
        """Corta la sesión en curso (también lo usa main.py al cerrar la app)."""
        try:
            self.worker.stop()
        except Exception:
            logger.exception("Fallo al detener el transcriber")
        try:
            self.candidate_listener.stop()
        except Exception:
            logger.exception("Fallo al detener el listener de candidato")
        tts.stop()
        with self._lock:
            self._paused = False
            self._started = False

    def toggle_pause(self) -> None:
        with self._lock:
            if self._phase != "activo":
                return
            if self._paused:
                self._paused = False
            elif not (self.worker.is_running() or self.candidate_listener.is_running()):
                return
            else:
                self._paused = True
            paused = self._paused
        if paused:
            self.worker.pause()
            self.candidate_listener.pause()
            with self._lock:
                self._status = "En pausa"
        else:
            self.worker.resume()
            self.candidate_listener.resume()
            with self._lock:
                self._status = "Grabando audio"

    def finish_session(self) -> None:
        with self._lock:
            was_active = self._phase == "activo"
            self._phase = "cerrando"
            self._status = "Finalizada"
        if was_active:
            self.stop_session()
            # El worker finaliza la cabecera del WAV al cerrar; darle un momento
            # antes de registrar el archivo en Historial.
            threading.Timer(1.5, self._register_in_history).start()

    def reset_session(self) -> None:
        tts.stop()
        self.stop_session()
        with self._lock:
            self._reset_runtime_state()
            self._phase = "preparacion"
            self._status = "Preparación"
            self._error = None
            self._saved = False

    def discard_session(self) -> None:
        temp = getattr(self.worker, "current_transcript_path", None)
        if temp:
            try:
                Path(temp).unlink(missing_ok=True)
            except OSError as exc:
                logger.debug("No se pudo borrar el transcript temporal: %s", exc)
        self.reset_session()

    def set_mode(self, mode: str) -> None:
        if mode in MODE_LABELS.values():
            with self._lock:
                self._mode = mode
            self._persist_setting(_MODE_SETTING_KEY, mode)

    def set_lang(self, lang: str) -> None:
        if lang in LANG_LABELS.values():
            with self._lock:
                self._lang = lang
            self._persist_setting(_LANG_SETTING_KEY, lang)

    def set_context(self, context: str) -> None:
        text = (context or "").strip()
        with self._lock:
            self._context = text
        self._persist_setting(_CONTEXT_SETTING_KEY, text)

    def list_devices(self) -> dict:
        sources = [{"label": WHOLE_SYSTEM_LABEL, "value": "loopback", "id": None}]
        source_map = {WHOLE_SYSTEM_LABEL: ("loopback", None)}
        try:
            from infrastructure.audio import process_loopback

            for name, pid in process_loopback.list_audio_apps():
                label = f"💻  App: {name} (PID {pid})"
                sources.append({"label": label, "value": "app", "id": pid})
                source_map[label] = ("app", pid)
        except Exception:
            logger.warning("No se pudo listar las apps con audio", exc_info=True)

        mics: list[dict] = []
        mic_map: dict = {}
        try:
            import soundcard as sc

            for mic in sc.all_microphones():
                label = f"🎤  {mic.name}"
                mics.append({"label": label, "value": mic.name})
                mic_map[label] = mic.name
        except Exception:
            logger.exception("No se pudo listar los micrófonos")

        with self._lock:
            self._source_map = source_map
            self._mic_map = mic_map
        return {
            "sources": sources,
            "mics": mics,
            "source": WHOLE_SYSTEM_LABEL,
            "mic": next(iter(mic_map.values()), None),
        }

    # ------------------------------------------------------------------
    # js_api: acciones sobre la respuesta
    # ------------------------------------------------------------------

    def read_aloud(self) -> None:
        text = self._answer_spoken_text()
        if not text:
            return
        tts.speak_async(text, language=self._answer_tts_lang())

    def copy_answer(self) -> str | None:
        text = self._answer_spoken_text()
        if not text:
            return None
        _copy_to_clipboard(text)
        return text

    def another_version(self) -> None:
        with self._lock:
            if self._phase != "activo":
                return
            question = self._last_question
            if not question:
                return
            context = self._context
            mode = self._mode
            answer_lang = interview_live.resolve_answer_lang(
                mode, LANG_LABELS.get(self._lang, "en")
            )
            history = self._conversation_history()
        threading.Thread(
            target=self._regenerate_answer,
            args=(context, question, mode, answer_lang, history),
            daemon=True,
            name="interview-another-version",
        ).start()

    def save_session(self, name: str | None = None) -> None:
        if not self._combined_transcript():
            with self._lock:
                self._status = "No hay conversación para guardar"
            return
        self._register_in_history(name=name)

    # ------------------------------------------------------------------
    # js_api: estado
    # ------------------------------------------------------------------

    def poll(self) -> dict:
        with self._lock:
            return self._snapshot()

    def shutdown(self) -> None:
        """Detiene la sesión y el hilo de drenaje (cierre de ventana/app)."""
        self.stop_session()
        self._stop.set()

    # ------------------------------------------------------------------
    # drenaje de colas
    # ------------------------------------------------------------------

    def _drain_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._drain_once()
            except Exception:
                logger.exception("Error drenando colas de entrevista")
            self._stop.wait(0.1)

    def _drain_once(self) -> None:
        with self._lock:
            while not self.status_queue.empty():
                status = self.status_queue.get_nowait()
                self._status = status
                if status.startswith("Error") or "error" in status.lower():
                    self._error = status

            while not self.interviewer_queue.empty():
                self._append_interviewer(self.interviewer_queue.get_nowait())

            while not self.candidate_queue.empty():
                self._append_candidate(self.candidate_queue.get_nowait())

            while not self.assist_queue.empty():
                assist = self.assist_queue.get_nowait()
                if getattr(assist, "pregunta_es", ""):
                    self._last_question = assist.pregunta_es
                self._assist = assist

    def _append_interviewer(self, chunk: str) -> None:
        # Gemini Live emite deltas que pueden cortar una palabra a la mitad, y
        # cierra cada turno con un "\n". Dividir por "\n" sella el turno previo y
        # deja solo el fragmento en streaming como turno abierto.
        parts = chunk.split("\n")
        for i, part in enumerate(parts):
            if part:
                if self._interviewer_open is None:
                    self._interviewer_open = self._new_turn("entrevistador")
                self._interviewer_open["texto"] += part
            if i < len(parts) - 1:
                if self._interviewer_open is not None:
                    self._interviewer_open["en_curso"] = False
                    self._interviewer_open = None
                self._seal_candidate()

    def _append_candidate(self, chunk: str) -> None:
        if self._candidate_open is None:
            self._candidate_open = self._new_turn("vos")
        self._candidate_open["texto"] += chunk
        # El coach necesita la respuesta del candidato como contexto del próximo
        # turno (igual que InterviewFrame._append_batch).
        self.worker.add_candidate_turn(chunk)

    def _seal_candidate(self) -> None:
        if self._candidate_open is not None:
            self._candidate_open["en_curso"] = False
            self._candidate_open = None

    def _new_turn(self, role: str) -> dict:
        turn = {
            "hora": time.strftime("%H:%M"),
            "hablante": role,
            "texto": "",
            "en_curso": True,
        }
        self._transcript.append(turn)
        if len(self._transcript) > _MAX_TURNS:
            del self._transcript[: len(self._transcript) - _MAX_TURNS]
        return turn

    # ------------------------------------------------------------------
    # estado / snapshot
    # ------------------------------------------------------------------

    def _snapshot(self) -> dict:
        state: dict = {"phase": self._phase, "header": self._header()}
        if self._phase == "preparacion":
            state["modos"] = [{"label": l, "value": v} for l, v in MODE_LABELS.items()]
            state["idiomas"] = [{"label": l, "value": v} for l, v in LANG_LABELS.items()]
            state["contexto"] = self._context
        elif self._phase == "activo":
            state["pregunta"] = self._question_state()
            state["respuesta"] = self._answer_state()
            state["transcripcion"] = [dict(t) for t in self._transcript]
            state["fuente"] = self._source_label
            state["nivel"] = list(getattr(self.worker, "last_bands", []) or [])[:24]
        else:
            state["resumen"] = self._resumen()
            state["hint"] = self._hint()
        return state

    def _header(self) -> dict:
        if self._error:
            return {"status": "error", "label": self._error}
        if self._phase == "preparacion":
            return {"status": "preparando", "label": "Preparación"}
        if self._phase == "cerrando":
            return {"status": "finalizada", "label": "Entrevista lista"}
        kind = "escuchando"
        if self._paused:
            kind = "pausada"
        elif self._status.startswith(
            ("Resolviendo pregunta", "Generando sugerencias", "Conectando")
        ) or (self._assist is not None and getattr(self._assist, "partial", False)):
            kind = "procesando"
        header = {"status": kind, "label": self._status}
        tiempo = self._elapsed()
        if tiempo:
            header["tiempo"] = tiempo
        return header

    def _question_state(self) -> dict:
        if self._last_question:
            provider = getattr(self._assist, "provider", "Gemini") or "Gemini"
            return {"texto": self._last_question, "meta": f"Entrevistador · {provider}"}
        return {"texto": "", "meta": ""}

    def _answer_state(self) -> dict:
        assist = self._assist
        if assist is None:
            return {
                "clave": "", "texto": "", "streaming": False,
                "ideas": [], "frase_puente": "",
            }
        respuestas = assist.respuestas or []
        return {
            "clave": respuestas[0] if len(respuestas) > 0 else "",
            "texto": respuestas[1] if len(respuestas) > 1 else "",
            "streaming": bool(getattr(assist, "partial", False)),
            "ideas": list(assist.ideas_clave or []),
            "frase_puente": assist.frase_puente or "",
        }

    def _resumen(self) -> str:
        interviewer = sum(len(t["texto"].split()) for t in self._transcript if t["hablante"] == "entrevistador")
        candidate = sum(len(t["texto"].split()) for t in self._transcript if t["hablante"] == "vos")
        return f"Entrevistador: {interviewer} palabras · Vos: {candidate} palabras."

    def _hint(self) -> str:
        if self._saved:
            return "✅  Lista en Historial — abrí la pestaña y tocá ▶ para escuchar."
        return "El audio se está guardando en Historial para que puedas escucharlo."

    def _elapsed(self) -> str | None:
        if self._start_ts is None:
            return None
        secs = int(time.time() - self._start_ts)
        return f"{secs // 60:02d}:{secs % 60:02d}"

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    def _reset_runtime_state(self) -> None:
        self._assist = None
        self._last_question = ""
        self._transcript.clear()
        self._interviewer_open = None
        self._candidate_open = None

    def _answer_spoken_text(self) -> str:
        with self._lock:
            assist = self._assist
        if assist is None:
            return ""
        return " ".join(
            r.strip() for r in (assist.respuestas or []) if r and r.strip()
        ).strip()

    def _answer_tts_lang(self) -> str:
        with self._lock:
            lang = interview_live.resolve_answer_lang(
                self._mode, LANG_LABELS.get(self._lang, "en")
            )
        return lang if lang in ("es", "en") else "es"

    def _conversation_history(self) -> str:
        lines = []
        for t in self._transcript:
            role = "ENTREVISTADOR" if t["hablante"] == "entrevistador" else "CANDIDATO"
            lines.append(f"{role}: {t['texto']}")
        return "\n".join(lines[-12:])

    def _regenerate_answer(
        self, context: str, question: str, mode: str, answer_lang: str, history: str
    ) -> None:
        try:
            assist = interview_live.coach_assist(
                context,
                question,
                conversation_history=history,
                mode=mode,
                answer_lang=answer_lang,
            )
            if assist is not None:
                with self._lock:
                    self._assist = assist
        except Exception:
            logger.exception("No se pudo generar otra versión")
            with self._lock:
                self._error = "No se pudo generar otra versión"

    def _combined_transcript(self) -> str:
        with self._lock:
            turns = [dict(t) for t in self._transcript]
            assist = self._assist
        parts = []
        for t in turns:
            if not t["texto"].strip():
                continue
            role = "ENTREVISTADOR" if t["hablante"] == "entrevistador" else "CANDIDATO"
            parts.append(f"{role}\n{t['texto']}")
        text = "\n\n".join(parts).strip()
        if assist is not None:
            respuestas = [r for r in (assist.respuestas or []) if r and r.strip()]
            if respuestas:
                text += "\n\nSUGERENCIAS DEL COACH\n\n" + "\n\n".join(respuestas)
        return text

    def _audio_ready(self) -> tuple[bool, object | None]:
        import os

        wav = getattr(self.worker, "current_wav_path", None)
        has_audio = bool(wav) and os.path.exists(wav) and os.path.getsize(wav) > 44
        return has_audio, wav

    def _register_in_history(self, name: str | None = None) -> None:
        if config.repository is None:
            return
        import os

        has_audio, wav = self._audio_ready()
        txt = getattr(self.worker, "current_transcript_path", None)
        has_txt = bool(txt) and os.path.exists(txt)
        transcript = self._combined_transcript()
        if not transcript and has_txt:
            try:
                with open(txt, encoding="utf-8") as fh:
                    transcript = fh.read().strip()
            except Exception as exc:
                logger.exception("No se pudo leer la transcripción: %s", exc)
        if not has_audio and not transcript and not has_txt:
            with self._lock:
                self._status = "Sin audio ni texto para guardar"
            return
        if has_audio:
            file_path = str(wav)
        elif has_txt:
            file_path = str(txt)
        else:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            stamp = dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            file_path = str(self.out_dir / f"entrevista_{stamp}.txt")
            Path(file_path).write_text(transcript, encoding="utf-8")
        secs = int(getattr(self.worker, "duration_seconds", 0) or 0)
        if name:
            safe = re.sub(r'[\\/*?:"<>|]', "_", name.strip())
        else:
            safe = f"Entrevista {dt.datetime.now():%Y-%m-%d %H.%M}"
        try:
            config.repository.save(
                TranscriptionRecord(
                    file_path=file_path,
                    file_name=safe,
                    duration=f"{secs // 60:02d}:{secs % 60:02d}",
                    transcription=transcript,
                    language="en",
                )
            )
            with self._lock:
                self._saved = True
                self._status = (
                    "Guardada en Historial (con audio)"
                    if has_audio
                    else "Guardada en Historial"
                )
        except Exception as exc:
            logger.exception("No se pudo guardar la entrevista en Historial: %s", exc)
            with self._lock:
                self._status = "Error al guardar"

    def _persist_setting(self, key: str, value: str) -> None:
        if config.repository is None:
            return
        try:
            config.repository.set_setting(key, value)
        except Exception:
            logger.exception("No se pudo guardar el setting %s", key)

    def _load_saved_settings(self) -> None:
        if config.repository is None:
            return
        try:
            mode = config.repository.get_setting(_MODE_SETTING_KEY)
            if mode in MODE_LABELS.values():
                self._mode = mode
            lang = config.repository.get_setting(_LANG_SETTING_KEY)
            if lang in LANG_LABELS.values():
                self._lang = lang
            context = config.repository.get_setting(_CONTEXT_SETTING_KEY)
            if context:
                self._context = context
        except Exception:
            logger.exception("No se pudieron cargar los settings de entrevista")
