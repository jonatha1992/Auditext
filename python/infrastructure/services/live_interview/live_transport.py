"""Gemini Live websocket transport, reconnection, and audio send/recv loops."""

from __future__ import annotations

import asyncio

from config import logger
from infrastructure.services.live_interview.models import InterviewLiveError
from infrastructure.services.live_interview.prompts import _LIVE_SYSTEM
from infrastructure.services.live_interview.question_detection import merge_transcript_delta


def build_live_config(session, types):
    """Build the connect config, carrying any resumption handle we hold."""
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=_LIVE_SYSTEM,
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        session_resumption=types.SessionResumptionConfig(handle=session._resume_handle),
        context_window_compression=types.ContextWindowCompressionConfig(
            trigger_tokens=session._COMPRESSION_TRIGGER_TOKENS,
            sliding_window=types.SlidingWindow(
                target_tokens=session._COMPRESSION_TARGET_TOKENS
            ),
        ),
    )


def stop_session_tasks(session) -> None:
    """End the current session cleanly by enqueueing the sentinel."""
    q = session._audio_q
    if q is None:
        return
    try:
        q.put_nowait(None)
    except asyncio.QueueFull:
        q.get_nowait()
        q.put_nowait(None)


async def run_live_transport(session) -> None:
    """Run local Rust+Vosk voice or Gemini Live websocket with key/model fallback."""
    from infrastructure.services import interview_live as _live

    _live.gemini_keys.pool.reload()
    _live.nvidia_provider.pool.reload()
    for _name, _module in _live._fallback_providers():
        _module.pool.reload()
    keys = list(_live.gemini_keys.pool.available())
    session._api_key = keys[0] if keys else next(
        (k for _, m in _live._fallback_providers() for k in m.pool.available()), None
    )
    if await _live.rust_voice_engine.run_rust_session(session, status_fn=_live._session_status):
        return
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise InterviewLiveError("Falta google-genai (pip install google-genai).") from exc
    if not keys:
        raise InterviewLiveError("No hay claves Gemini disponibles.")

    models = [m for m in _live.LIVE_MODELS if m]
    last_exc: BaseException | None = None

    for key in keys:
        if session._stop.is_set():
            return
        session._api_key = key
        model_index = 0
        reconnects = 0
        session._resume_handle = None
        while model_index < len(models):
            model = models[model_index]
            if session._stop.is_set():
                return
            try:
                session._on_status(
                    f"Reconectando Live ({_live.gemini_keys.pool.current_label()})..."
                    if reconnects
                    else f"Conectando Live ({_live.gemini_keys.pool.current_label()})..."
                )
                client = _live.gemini_keys.new_client(genai, types, key)
                config = session._live_config(types)
                session._reconnect_requested = False
                session_started = _live.time.monotonic()
                async with client.aio.live.connect(model=model, config=config) as live_conn:
                    session._on_status(_live._session_status(session._mode))
                    logger.info(
                        "Interview Live connected model=%s reconnect=%d resumed=%s",
                        model,
                        reconnects,
                        bool(session._resume_handle),
                    )
                    session._audio_q = asyncio.Queue(maxsize=80)
                    session._utterance_buf = ""
                    await session._session_loop(live_conn, types)
                session_seconds = _live.time.monotonic() - session_started
                if session_seconds >= session._HEALTHY_SESSION_SECONDS:
                    reconnects = 0
                if session._reconnect_requested and not session._stop.is_set():
                    reconnects += 1
                    if reconnects <= session._MAX_RECONNECTS:
                        continue
                    logger.warning(
                        "Live reconnect limit reached on %s; trying next model",
                        model,
                    )
                    reconnects = 0
                    session._resume_handle = None
                    model_index += 1
                    continue
                return
            except Exception as exc:
                last_exc = exc
                detail = str(exc).lower()
                if _live.gemini_keys.pool.is_quota_error(exc):
                    _live.gemini_keys.pool.mark_exhausted(key)
                    session._on_status(
                        f"Cuota agotada ({_live.gemini_keys.pool.current_label()}), rotando..."
                    )
                    break
                if "1008" in detail and reconnects < session._MAX_RECONNECTS:
                    reconnects += 1
                    logger.warning(
                        "Live session closed by server (%s); reconnecting to %s",
                        exc,
                        model,
                    )
                    continue
                if "not found" in detail or "not supported" in detail or "1007" in detail or "1008" in detail:
                    logger.warning("Live model unavailable %s: %s", model, exc)
                    reconnects = 0
                    session._resume_handle = None
                    model_index += 1
                    continue
                logger.exception("Live connect failed: %s", exc)
                if "api key" in detail or "401" in detail or "403" in detail or "permission" in detail:
                    _live.gemini_keys.pool.mark_exhausted(key)
                    break
                reconnects = 0
                model_index += 1
                continue

    msg = "No se pudo conectar a Gemini Live con las keys/modelos disponibles."
    if last_exc:
        msg = f"{msg} ({last_exc})"
    session._on_status(msg)
    raise InterviewLiveError(msg) from last_exc


async def run_session_loop(session, live_conn, types) -> None:
    assert session._audio_q is not None
    send_task = asyncio.create_task(session._send_loop(live_conn, types))
    recv_task = asyncio.create_task(session._recv_loop(live_conn))
    watch_task = asyncio.create_task(session._flush_watchdog())
    try:
        done, pending = await asyncio.wait(
            {send_task, recv_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for t in pending:
            t.cancel()
        for t in done:
            exc = t.exception() if not t.cancelled() else None
            if exc and not session._stop.is_set() and not session._reconnect_requested:
                raise exc
    finally:
        tasks = (send_task, recv_task, watch_task)
        for t in tasks:
            t.cancel()
        if (
            session._coach_task
            and not session._coach_task.done()
            and not session._reconnect_requested
        ):
            session._coach_task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def flush_watchdog(session) -> None:
    while not session._stop.is_set():
        await asyncio.sleep(0.10)
        if session._paused.is_set() or not session._utterance_buf:
            continue
        loop = asyncio.get_event_loop()
        if loop.time() - session._last_transcript_ts >= session._idle_threshold():
            session._flush_utterance()


async def send_loop(session, live_conn, types) -> None:
    assert session._audio_q is not None
    while not session._stop.is_set():
        chunk = await session._audio_q.get()
        if chunk is None:
            break
        try:
            await live_conn.send_realtime_input(
                audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000")
            )
        except Exception:
            if session._stop.is_set():
                return
            raise


async def recv_loop(session, live_conn) -> None:
    while not session._stop.is_set():
        received = False
        async for msg in live_conn.receive():
            received = True
            if session._stop.is_set():
                return
            await session._handle_message(msg)
            if session._reconnect_requested:
                return
        if not received:
            return


async def handle_message(session, msg) -> None:
    resumption = getattr(msg, "session_resumption_update", None)
    if resumption is not None and getattr(resumption, "resumable", False):
        handle = getattr(resumption, "new_handle", None)
        if handle:
            session._resume_handle = handle

    if getattr(msg, "go_away", None) is not None:
        time_left = getattr(msg.go_away, "time_left", None)
        logger.info("Live GoAway received (time_left=%s); reconnecting", time_left)
        session._reconnect_requested = True
        session._stop_session_tasks()
        return

    sc = getattr(msg, "server_content", None)
    if sc is None:
        return

    in_tx = getattr(sc, "input_transcription", None)
    if in_tx is not None:
        raw = getattr(in_tx, "text", None) or ""
        if raw.strip():
            now = asyncio.get_event_loop().time()
            if not session._utterance_buf:
                session._utterance_start_ts = now
            session._utterance_buf = merge_transcript_delta(session._utterance_buf, raw)
            session._last_transcript_ts = now
            session._on_transcript(raw)
