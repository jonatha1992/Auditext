"""Turn buffering, oral question holding/interpretation, and coach task dispatch."""

from __future__ import annotations

import asyncio
from functools import partial
import time

from config import logger
from infrastructure.services.spoken_metrics import has_exam_context
from infrastructure.services.live_interview.models import (
    CoachUnavailable,
    InterviewAssist,
    ORAL_ASSIST_MODES,
    QuestionInterpretation,
)
from infrastructure.services.live_interview.prompts import _COACH_HISTORY_TURNS
from infrastructure.services.live_interview.question_detection import (
    _infer_question_intent,
    interpret_question_candidate,
    looks_actionable_question,
    looks_complete_question,
)


def idle_threshold(session) -> float:
    if looks_complete_question(session._utterance_buf):
        return session._FLUSH_FAST_SECONDS
    if looks_actionable_question(session._utterance_buf):
        return session._FLUSH_ACTIONABLE_SECONDS
    return session._FLUSH_IDLE_SECONDS


def flush_utterance(session) -> None:
    from infrastructure.services import interview_live as _live

    buf = session._utterance_buf.strip()
    session._utterance_buf = ""
    if not buf:
        return
    session._on_transcript("\n")
    now = asyncio.get_event_loop().time()
    speech_start, speech_end = session._utterance_start_ts, session._last_transcript_ts
    fast = looks_complete_question(buf)
    if session._mode not in ORAL_ASSIST_MODES:
        session._dispatch_question(buf, "", now, speech_start, speech_end, fast)
        return
    interpretation = session._interpret_or_hold(buf, now)
    if interpretation is not None:
        session._show_question(buf, interpretation)
        session._dispatch_question(interpretation.question, interpretation.intent, now, speech_start, speech_end, fast)
        return

    logger.info("Coach retained incomplete/non-question oral turn (%d chars)", len(buf))
    if session._api_key and not session._paused.is_set() and not session._stop.is_set():
        session._question_classifier.schedule(
            buf, session._context, partial(session._accept_classified, buf, now, speech_start, speech_end),
        )
    _live.latency_log.log_stage(
        "live_interview",
        "flush_discarded",
        (now - speech_end) * 1000,
        mode=session._mode,
        chars=len(buf),
    )


def accept_classified(session, buf: str, now: float, start: float, end: float, question: str) -> None:
    if session._stop.is_set() or session._paused.is_set():
        return
    session._orphan_fragments = [item for item in session._orphan_fragments if item != (buf, now)]
    result = QuestionInterpretation(question, question, 0.9, ("llm",), _infer_question_intent(question))
    session._show_question(buf, result)
    session._dispatch_question(question, result.intent, now, start, end, False)


def show_question(session, buf: str, result: QuestionInterpretation) -> None:
    changed = result.normalized != buf
    if changed:
        logger.info(
            "STT question interpreted confidence=%.2f reasons=%s chars=%d->%d",
            result.confidence,
            ",".join(result.reasons),
            len(buf),
            len(result.question),
        )
    label = "Pregunta interpretada" if changed else "Pregunta detectada"
    session._on_assist(InterviewAssist(pregunta_es=f"{label}: {result.question}", respuestas=[], partial=True))


def dispatch_question(
    session,
    buf: str,
    intent: str,
    now: float,
    speech_start: float,
    speech_end: float,
    fast: bool,
) -> None:
    from infrastructure.services import interview_live as _live

    if not session._api_key:
        return
    logger.info("Coach turn accepted (%d chars)", len(buf))
    if speech_start:
        _live.latency_log.log_stage(
            "live_interview",
            "stt_window",
            (speech_end - speech_start) * 1000,
            mode=session._mode,
            chars=len(buf),
        )
    _live.latency_log.log_stage(
        "live_interview",
        "flush_wait",
        (now - speech_end) * 1000,
        mode=session._mode,
        branch="fast" if fast else "idle",
    )
    session._speech_end_ts = speech_end
    session._first_paint_logged = False
    with session._history_lock:
        session._history.append(f"ENTREVISTADOR: {buf}")
        session._history = session._history[-12:]
    if session._coach_task and not session._coach_task.done():
        session._pending_utterance = buf
        session._pending_intent = intent
    else:
        session._coach_task = asyncio.create_task(session._run_coach(buf, intent))


def interpret_or_hold(session, fragment: str, now: float | None = None) -> QuestionInterpretation | None:
    """Reuse a recognized split question; otherwise accept signals in the current turn."""
    current_time = session._loop_time() if now is None else now
    fragment = fragment.strip()
    session._orphan_fragments = [
        item for item in session._orphan_fragments if current_time - item[1] <= session._ORPHAN_TTL_SECONDS
    ]
    combined = " ".join([item[0] for item in session._orphan_fragments] + [fragment]).strip()
    interpretation = interpret_question_candidate(combined, material=session._context, permissive=combined == fragment)
    standalone = None
    if combined != fragment:
        standalone = interpret_question_candidate(fragment, material=session._context, permissive=True)
        if not interpretation.question:
            interpretation = standalone
        elif interpretation.question != standalone.question:
            for text, _ in session._orphan_fragments:
                session._question_classifier.cancel(text)
    if interpretation.question:
        if standalone is not None and interpretation.question == standalone.question:
            antecedent = " ".join(t for t, _ in session._orphan_fragments if has_exam_context(t)).strip()[:160]
            if antecedent:
                with session._history_lock:
                    session._history.append(f"ANTECEDENTE: {antecedent}")
                    session._history = session._history[-12:]
        session._orphan_fragments.clear()
        return interpretation

    if fragment:
        session._orphan_fragments.append((fragment, current_time))
        session._orphan_fragments = session._orphan_fragments[-session._ORPHAN_MAX_PARTS :]
        while sum(len(item[0]) for item in session._orphan_fragments) > session._ORPHAN_MAX_CHARS:
            session._orphan_fragments.pop(0)
    return None


async def run_coach(session, utterance: str, intent: str = "") -> None:
    async with session._coach_lock:
        attempts = 0
        while True:
            if session._stop.is_set() or not session._api_key:
                return
            attempts += 1
            delivered = await session._coach_once(utterance, intent)
            if not delivered and attempts < 2 and session._pending_utterance is None:
                session._on_status("Pregunta sin respuesta; reintentando una vez...")
                continue
            if session._pending_utterance is None:
                return
            utterance, session._pending_utterance = session._pending_utterance, None
            intent, session._pending_intent = session._pending_intent, ""
            attempts = 0


def emit_assist(session, assist: InterviewAssist) -> None:
    """Push an assist to the UI and time the first one that reaches it."""
    from infrastructure.services import interview_live as _live

    if not session._first_paint_logged and session._speech_end_ts:
        session._first_paint_logged = True
        _live.latency_log.log_stage(
            "live_interview",
            "perceived_total",
            (session._loop_time() - session._speech_end_ts) * 1000.0,
            mode=session._mode,
            partial="yes" if assist.partial else "no",
        )
    session._on_assist(assist)


async def coach_once(session, utterance: str, intent: str = "") -> bool:
    from infrastructure.services import interview_live as _live

    session._on_status(
        "Resolviendo pregunta..."
        if session._mode == "resolver"
        else "Generando sugerencias..."
    )
    start = time.perf_counter()
    try:
        with session._history_lock:
            history = "\n".join(session._history[-_COACH_HISTORY_TURNS:])
        assist = await asyncio.to_thread(
            _live.coach_assist,
            session._context,
            utterance,
            session._api_key,
            history,
            session._mode,
            session._answer_lang,
            session._emit_assist,
            intent,
            session=session._coach_session,
        )
        if assist:
            session._emit_assist(assist)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        logger.info(
            "Coach turn complete in %.0f ms (mode=%s, assist=%s)",
            elapsed_ms,
            session._mode,
            "yes" if assist else "none",
        )
        _live.latency_log.log_stage(
            "live_interview",
            "coach",
            elapsed_ms,
            mode=session._mode,
            assist="yes" if assist else "none",
            provider=assist.provider if assist else None,
        )
        if assist:
            session._on_status(_live._session_status(session._mode, assist.provider))
            return True
        session._on_status(
            "No se pudo generar una respuesta válida; intentá repetir la pregunta"
        )
        return False
    except CoachUnavailable as exc:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        _live.latency_log.log_stage(
            "live_interview",
            "coach",
            elapsed_ms,
            mode=session._mode,
            assist="unavailable",
        )
        logger.warning(
            "Coach sin proveedor tras %.0f ms (mode=%s): %s",
            elapsed_ms,
            session._mode,
            exc,
        )
        session._on_status(str(exc))
        return False
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        logger.info("Coach turn failed after %.0f ms (mode=%s)", elapsed_ms, session._mode)
        _live.latency_log.log_stage(
            "live_interview", "coach", elapsed_ms, mode=session._mode, assist="error"
        )
        if _live.gemini_keys.pool.is_quota_error(exc):
            nxt = _live.gemini_keys.pool.mark_exhausted(session._api_key)
            if nxt:
                session._api_key = nxt
                session._on_status(f"Cuota coach: rotando a {_live.gemini_keys.pool.current_label()}")
            else:
                session._on_status("Cuota agotada en todas las keys (coach)")
        else:
            from core.errors import record

            session._on_status(
                record(
                    "coach.turno",
                    exc,
                    modo=session._mode,
                    user_msg=f"Error coach: {exc}",
                )
            )
        return False
