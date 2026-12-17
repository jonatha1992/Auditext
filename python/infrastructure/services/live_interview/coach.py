"""Streaming Gemini coach execution with model/key rotation and fallbacks."""

from __future__ import annotations

from typing import Callable

from config import logger
from infrastructure.services import coach_runtime
from infrastructure.services.resolver_material import ResolverMaterial
from infrastructure.services.live_interview.models import (
    CoachUnavailable,
    DEFAULT_ANSWER_LANG,
    DEFAULT_ASSIST_MODE,
    InterviewAssist,
    ORAL_ASSIST_MODES,
    resolve_answer_lang,
)
from infrastructure.services.live_interview.parsing import (
    _has_required_answers,
    parse_assist,
    parse_assist_lines,
)
from infrastructure.services.live_interview.prompts import build_coach_prompt
from infrastructure.services.live_interview.providers import (
    _coach_config,
    _fallback_partial,
    _is_permanent_model_error,
    _rejects_thinking_budget,
)
from infrastructure.services.live_interview.question_detection import (
    _looks_like_unsupported_definition,
)


def _stream_coach_impl(
    client,
    model: str,
    prompt: str,
    config,
    on_partial,
    deadline: float | None = None,
    on_text: Callable[[str], None] | None = None,
) -> str:
    """Emit useful answer fragments before generation completes."""
    from infrastructure.services import interview_live as _live

    buffer = ""
    emitted = ""
    first_token_at: float | None = None
    start = _live.time.perf_counter()

    for chunk in client.models.generate_content_stream(
        model=model, contents=prompt, config=config
    ):
        if deadline is not None and _live.time.monotonic() >= deadline:
            raise TimeoutError("Gemini coach turn timed out")
        piece = getattr(chunk, "text", None) or ""
        if not piece:
            continue
        if first_token_at is None:
            first_token_at = _live.time.perf_counter()
            _live.latency_log.log_stage(
                "live_interview",
                "coach_ttft",
                (first_token_at - start) * 1000.0,
                model=model,
            )
        buffer += piece
        if on_text is not None:
            on_text(buffer)
        if on_partial is None:
            continue
        if "\n" in buffer:
            renderable = buffer.rsplit("\n", 1)[0]
        elif piece[-1:].isspace():
            renderable = buffer
        else:
            continue
        if renderable == emitted:
            continue
        emitted = renderable
        assist = parse_assist_lines(renderable, partial=True)
        if assist is not None:
            on_partial(assist)

    if deadline is not None and _live.time.monotonic() >= deadline:
        raise TimeoutError("Gemini coach turn timed out")
    return buffer


def _stream_coach(client, model, prompt, config, on_partial, deadline=None, on_text=None):
    from infrastructure.services import interview_live as _live

    return _live.coach_runtime.provider_call(
        "Gemini",
        lambda on_partial: _stream_coach_impl(
            client, model, prompt, config, on_partial, deadline, on_text
        ),
        on_partial,
        model=model,
    )


@coach_runtime.turn_deadline
def coach_assist(
    context: str | ResolverMaterial,
    utterance: str,
    api_key: str | None = None,
    conversation_history: str = "",
    mode: str = DEFAULT_ASSIST_MODE,
    answer_lang: str = DEFAULT_ANSWER_LANG,
    on_partial: Callable[[InterviewAssist], None] | None = None,
    intent: str = "",
) -> InterviewAssist | None:
    """Streaming coach call. Tries keys + model fallbacks."""
    from infrastructure.services import interview_live as _live

    utterance = (utterance or "").strip()
    if not utterance:
        return None
    answer_lang = resolve_answer_lang(mode, answer_lang)
    try:
        from google import genai
    except ImportError:
        return None

    prompt, local, fallback = build_coach_prompt(
        context, utterance, conversation_history, mode, answer_lang, intent
    )
    if (isinstance(context, ResolverMaterial) and not (local or fallback)) or (
        mode in ORAL_ASSIST_MODES and _looks_like_unsupported_definition(local or fallback, utterance)
    ):
        return InterviewAssist(
            pregunta_es="La pregunta parece haberse transcripto incorrectamente.",
            respuestas=[
                "No se entendió con claridad el término de la pregunta; pedí que la repitan."
            ],
            ideas_clave=["transcripción dudosa", "no inventar definiciones"],
            provider="Validación local",
        )

    models = []
    for m in _live.COACH_MODELS:
        if m and m not in models and m not in _live._broken_models and not _live.coach_runtime.unavailable("Gemini"):
            models.append(m)
    if not models:
        if _live.has_fallback_provider():
            return _live._fallback_assist(prompt, mode, "modelos_agotados", _fallback_partial(on_partial))
        raise CoachUnavailable("Todos los modelos Gemini fallaron y no hay respaldo configurado")

    keys: list[str] = []
    if api_key and api_key in _live.gemini_keys.pool.available():
        keys.append(api_key)
    for k in _live.gemini_keys.pool.available():
        if k not in keys:
            keys.append(k)
    if (not keys or _live._COACH_SKIPS_GEMINI) and _live.has_fallback_provider():
        return _live._fallback_assist(prompt, mode, "sin_claves_gemini", _fallback_partial(on_partial))
    if not keys:
        raise CoachUnavailable("Sin claves Gemini disponibles y sin respaldo configurado")

    last_exc = None
    incomplete_assist: InterviewAssist | None = None
    emitted_assist: InterviewAssist | None = None
    streamed_text = ""

    def remember_text(text: str) -> None:
        nonlocal incomplete_assist, streamed_text
        streamed_text = text
        assist = parse_assist(text, partial=True)
        if assist is not None:
            incomplete_assist = assist

    def remember_partial(assist: InterviewAssist) -> None:
        nonlocal emitted_assist
        if on_partial is not None:
            on_partial(assist)
        if "\n" in streamed_text and _has_required_answers(assist, mode):
            emitted_assist = assist

    skipped_models: set[str] = set()
    deadline: float | None = None
    budget_exhausted = False
    for key in keys:
        if budget_exhausted or _live.coach_runtime.unavailable("Gemini"):
            break
        if not _live.coach_runtime.select_key(key):
            continue
        client = _live._get_client(genai, key)
        attempted_models: set[str] = set()
        quota_models: set[str] = set()
        for model in models:
            if model in _live._broken_models or model in skipped_models or _live.coach_runtime.model_unavailable(key, model):
                continue
            now = _live.time.monotonic()
            if deadline is None:
                deadline = now + _live.COACH_GEMINI_BUDGET_SECONDS
            remaining = deadline - now
            if remaining < _live._COACH_MIN_REQUEST_SECONDS:
                last_exc = TimeoutError("Gemini coach budget below minimum request timeout")
                budget_exhausted = True
                break
            attempted_models.add(model)
            try:
                try:
                    text = _stream_coach(
                        client,
                        model,
                        prompt,
                        _coach_config(model, mode, timeout_seconds=remaining),
                        remember_partial if on_partial is not None else None,
                        deadline=deadline,
                        on_text=remember_text,
                    )
                except Exception as exc:
                    if emitted_assist is not None:
                        raise
                    if not (_rejects_thinking_budget(exc) and model not in _live._no_thinking_models):
                        raise
                    _live._no_thinking_models.add(model)
                    logger.info(
                        "Coach model %s no acepta thinking_budget; reintentando sin él",
                        model,
                    )
                    remaining = deadline - _live.time.monotonic()
                    if remaining < _live._COACH_MIN_REQUEST_SECONDS:
                        raise TimeoutError("Gemini coach budget below minimum request timeout")
                    text = _stream_coach(
                        client,
                        model,
                        prompt,
                        _coach_config(model, mode, thinking=False, timeout_seconds=remaining),
                        remember_partial if on_partial is not None else None,
                        deadline=deadline,
                        on_text=remember_text,
                    )
                assist = parse_assist(text)
                if assist is not None and _has_required_answers(assist, mode):
                    return assist
                if assist is not None:
                    incomplete_assist = assist
                    logger.warning(
                        "Coach model %s returned an incomplete answer; trying fallback",
                        model,
                    )
                    continue
                logger.warning(
                    "Coach model %s returned no valid assistance; trying fallback",
                    model,
                )
                continue
            except Exception as exc:
                last_exc = exc
                if emitted_assist is not None:
                    return emitted_assist
                if _live.gemini_keys.pool.is_quota_error(exc):
                    logger.warning("Coach quota on model=%s; trying remaining models and keys", model)
                    quota_models.add(model)
                    continue
                logger.warning("Coach model %s failed: %s", model, exc)
                kind = _live.nvidia_provider.classify_error(exc)
                if kind == _live.nvidia_provider.AUTH:
                    break
                if kind in (_live.nvidia_provider.SATURATION, _live.nvidia_provider.NETWORK):
                    skipped_models.add(model)
                    continue
                if _is_permanent_model_error(exc):
                    _live._broken_models.add(model)
                    logger.warning(
                        "Coach model %s deshabilitado para esta sesión (error permanente)",
                        model,
                    )
                continue
        if (
            attempted_models
            and attempted_models == quota_models
            and not skipped_models
            and not budget_exhausted
        ):
            _live.gemini_keys.pool.mark_exhausted(key)
    _live.coach_runtime.finish_gemini_turn(keys, models, _live._broken_models)
    if _live.has_fallback_provider():
        logger.warning("Gemini coach unavailable; trying fallback providers")
        try:
            reason = (
                "respaldo_cuota"
                if last_exc and _live.gemini_keys.pool.is_quota_error(last_exc)
                else "respaldo_error"
            )
            assist = _live._fallback_assist(prompt, mode, reason, _fallback_partial(on_partial))
            if assist is not None:
                return assist
        except CoachUnavailable:
            if incomplete_assist is not None:
                return incomplete_assist
            raise
    if incomplete_assist is not None:
        return incomplete_assist
    if last_exc:
        from core.errors import record

        record("coach.gemini", last_exc, modo=mode)
        raise CoachUnavailable(f"Gemini no pudo responder: {last_exc}") from last_exc
    return None
