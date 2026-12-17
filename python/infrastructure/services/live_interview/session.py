"""Background asyncio Live session worker, queues, lifecycle, and turn hooks."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Callable

from infrastructure.services import coach_runtime
from infrastructure.services.question_classifier import QuestionClassifier
from infrastructure.services.resolver_material import ResolverMaterial
from infrastructure.services.live_interview import live_transport, turns
from infrastructure.services.live_interview.models import (
    DEFAULT_ANSWER_LANG,
    DEFAULT_ASSIST_MODE,
    InterviewAssist,
    InterviewLiveError,
    QuestionInterpretation,
    resolve_answer_lang,
)
from infrastructure.services.live_interview.prompts import _MODE_INSTRUCTIONS

_logger = logging.getLogger(__name__)


class InterviewLiveSession:
    """Background asyncio Live session fed with PCM from capture thread."""

    _MAX_RECONNECTS = 5
    _HEALTHY_SESSION_SECONDS = 60.0
    _COMPRESSION_TRIGGER_TOKENS = 16000
    _COMPRESSION_TARGET_TOKENS = 8000

    _FLUSH_IDLE_SECONDS = 2.5
    _FLUSH_ACTIONABLE_SECONDS = 1.2
    _FLUSH_FAST_SECONDS = 0.65
    _ORPHAN_TTL_SECONDS = 7.0
    _ORPHAN_MAX_PARTS = 2
    _ORPHAN_MAX_CHARS = 240

    def __init__(
        self,
        context: str | ResolverMaterial,
        on_transcript: Callable[[str], None],
        on_assist: Callable[[InterviewAssist], None],
        on_status: Callable[[str], None],
        mode: str = DEFAULT_ASSIST_MODE,
        answer_lang: str = DEFAULT_ANSWER_LANG,
        *,
        question_classifier: QuestionClassifier | None = None,
    ):
        self._question_classifier = question_classifier or QuestionClassifier()
        self._coach_session = coach_runtime.CoachSession()
        self._context = (
            context
            if isinstance(context, ResolverMaterial)
            else (context or "").strip() or "(sin contexto del candidato)"
        )
        self._mode = mode if mode in _MODE_INSTRUCTIONS else DEFAULT_ASSIST_MODE
        self._answer_lang = resolve_answer_lang(self._mode, answer_lang)
        self._on_transcript = on_transcript
        self._on_assist = on_assist
        self._on_status = on_status
        self._audio_q: asyncio.Queue[bytes | None] | None = None
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._utterance_buf = ""
        self._orphan_fragments: list[tuple[str, float]] = []
        self._last_transcript_ts = 0.0
        self._utterance_start_ts = 0.0
        self._speech_end_ts = 0.0
        self._first_paint_logged = False
        self._api_key: str | None = None
        self._coach_lock = asyncio.Lock()
        self._coach_task: asyncio.Task | None = None
        self._pending_utterance: str | None = None
        self._pending_intent: str = ""
        self._history: list[str] = []
        self._history_lock = threading.Lock()
        self._resume_handle: str | None = None
        self._reconnect_requested = False
        self._voice_controller = None

    def add_candidate_turn(self, text: str) -> None:
        """Add microphone speech to context without mixing speaker roles."""
        clean = (text or "").strip()
        if not clean:
            return
        with self._history_lock:
            self._history.append(f"CANDIDATO: {clean}")
            self._history = self._history[-12:]

    def start(self) -> None:
        from infrastructure.services import interview_live as _live

        if self._thread and self._thread.is_alive():
            return
        if not _live.is_configured():
            raise InterviewLiveError(
                "Falta GEMINI_API_KEY / GEMINI_API_KEY1. Configurala en .env (podés sumar KEY2 / KEY3)."
            )
        self._stop.clear()
        self._paused.clear()
        _live.coach_runtime.warmup_gemini()
        self._thread = threading.Thread(target=self._thread_main, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._voice_controller is not None:
            self._voice_controller.request_stop()
        loop, q = self._loop, self._audio_q
        if loop and q is not None and loop.is_running():
            loop.call_soon_threadsafe(self._stop_session_tasks)
        if self._thread:
            self._thread.join(timeout=8)
            self._thread = None

    def pause(self) -> None:
        """Pause audio intake and discard any half-spoken stale question."""
        self._paused.set()
        if self._voice_controller is not None:
            self._voice_controller.request_pause()
        loop = self._loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(self._clear_partial_utterance)
        else:
            self._clear_partial_utterance()

    def resume(self) -> None:
        """Resume with a clean turn boundary."""
        self._paused.clear()
        if self._voice_controller is not None:
            self._voice_controller.request_resume()
        loop = self._loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(self._reset_resume_clock)

    def _clear_partial_utterance(self) -> None:
        self._question_classifier.cancel()
        self._utterance_buf = ""
        self._orphan_fragments.clear()
        self._utterance_start_ts = 0.0

    def _reset_resume_clock(self) -> None:
        self._last_transcript_ts = self._loop_time()

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def send_audio(self, pcm: bytes) -> None:
        if not pcm or self._stop.is_set() or self._paused.is_set():
            return
        loop = self._loop
        q = self._audio_q
        if loop is None or q is None or not loop.is_running():
            return

        def _put():
            try:
                q.put_nowait(pcm)
            except asyncio.QueueFull:
                q.get_nowait()
                q.put_nowait(pcm)

        loop.call_soon_threadsafe(_put)

    def _thread_main(self) -> None:
        from core.errors import install_asyncio, record

        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        install_asyncio(loop)
        try:
            loop.run_until_complete(self._run())
        except Exception as exc:
            self._on_status(
                record("live.sesion", exc, modo=self._mode, user_msg=f"Error Live: {exc}")
            )
        finally:
            self._question_classifier.cancel()
            loop.run_until_complete(self._question_classifier.drain())
            try:
                task = self._coach_task
                if task is not None and not task.done():
                    task.cancel()
                    loop.run_until_complete(asyncio.gather(task, return_exceptions=True))
            except RuntimeError as exc:
                _logger.debug("coach task cleanup skipped: %s", exc)
            try:
                loop.close()
            except RuntimeError as exc:
                _logger.debug("event loop close skipped: %s", exc)
            self._loop = None
            self._audio_q = None
            self._coach_task = None

    def _loop_time(self) -> float:
        """Event loop clock, readable from the coach worker thread."""
        loop = self._loop
        return loop.time() if loop is not None else time.perf_counter()

    async def _run(self) -> None:
        await live_transport.run_live_transport(self)

    def _live_config(self, types):
        return live_transport.build_live_config(self, types)

    def _stop_session_tasks(self) -> None:
        live_transport.stop_session_tasks(self)

    async def _session_loop(self, session, types) -> None:
        await live_transport.run_session_loop(self, session, types)

    def _idle_threshold(self) -> float:
        return turns.idle_threshold(self)

    async def _flush_watchdog(self) -> None:
        await live_transport.flush_watchdog(self)

    async def _send_loop(self, session, types) -> None:
        await live_transport.send_loop(self, session, types)

    async def _recv_loop(self, session) -> None:
        await live_transport.recv_loop(self, session)

    async def _handle_message(self, msg) -> None:
        await live_transport.handle_message(self, msg)

    def _flush_utterance(self) -> None:
        turns.flush_utterance(self)

    def _accept_classified(self, buf: str, now: float, start: float, end: float, question: str) -> None:
        turns.accept_classified(self, buf, now, start, end, question)

    def _show_question(self, buf: str, result: QuestionInterpretation) -> None:
        turns.show_question(self, buf, result)

    def _dispatch_question(
        self, buf: str, intent: str, now: float, speech_start: float, speech_end: float, fast: bool
    ) -> None:
        turns.dispatch_question(self, buf, intent, now, speech_start, speech_end, fast)

    def _interpret_or_hold(self, fragment: str, now: float | None = None) -> QuestionInterpretation | None:
        return turns.interpret_or_hold(self, fragment, now)

    async def _run_coach(self, utterance: str, intent: str = "") -> None:
        await turns.run_coach(self, utterance, intent)

    def _emit_assist(self, assist: InterviewAssist) -> None:
        turns.emit_assist(self, assist)

    async def _coach_once(self, utterance: str, intent: str = "") -> bool:
        return await turns.coach_once(self, utterance, intent)
