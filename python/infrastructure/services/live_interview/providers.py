"""Coach provider configuration, client caching, and fallback chain execution."""

from __future__ import annotations

from typing import Any

from config import logger
from infrastructure.services.live_interview.models import (
    CoachUnavailable,
    DEFAULT_ASSIST_MODE,
    InterviewAssist,
    ORAL_ASSIST_MODES,
    _LONG_FORM_MODES,
)
from infrastructure.services.live_interview.parsing import (
    _MIN_ANSWER_WORDS,
    _MIN_EXPANSION_WORDS,
    _has_required_answers,
    parse_assist,
    parse_assist_lines,
)

_NVIDIA_TURN_BUDGET_SECONDS = 55.0
_NVIDIA_REPAIR_MIN_SECONDS = 22.0


def _nvidia_token_budget(mode: str) -> int:
    return 700 if mode in _LONG_FORM_MODES else 270


def _generate_nvidia_assist(prompt: str, mode: str, provider=None, on_partial=None) -> InterviewAssist | None:
    """Repair a shallow answer only within the shared remaining budget."""
    from infrastructure.services import interview_live as _live

    provider = provider or _live.nvidia_provider
    budget = min(_NVIDIA_TURN_BUDGET_SECONDS, _live.coach_runtime.remaining(_NVIDIA_TURN_BUDGET_SECONDS))
    deadline = _live.time.monotonic() + budget
    max_tokens = _nvidia_token_budget(mode)
    assist = parse_assist(
        provider.generate(
            prompt,
            max_tokens=max_tokens,
            budget_seconds=budget,
            **({"on_partial": on_partial} if on_partial is not None else {}),
        )
    )
    if assist is None or _has_required_answers(assist, mode):
        return assist

    remaining = deadline - _live.time.monotonic()
    if remaining < _NVIDIA_REPAIR_MIN_SECONDS:
        logger.info(
            "Sin presupuesto para reintentar la ampliación NVIDIA (%.0f s restantes)",
            remaining,
        )
        return assist

    previous = "\n".join(
        f"{'R' if index == 0 else 'A'}: {text}"
        for index, text in enumerate(assist.respuestas[:2])
    )
    repair_prompt = (
        prompt
        + "\n\nLa salida anterior fue demasiado breve y no cumple los mínimos.\n"
        + previous
        + f"\nReescribí las cuatro líneas completas. R debe tener al menos "
        f"{_MIN_ANSWER_WORDS} palabras; A debe tener al menos {_MIN_EXPANSION_WORDS} "
        "palabras, aportar información nueva y mantener el registro indicado arriba."
    )
    try:
        repaired = parse_assist(
            provider.generate(
                repair_prompt,
                max_tokens=max_tokens,
                budget_seconds=remaining,
            )
        )
    except Exception as exc:
        logger.warning("Reintento de ampliación falló, se usa la original: %s", exc)
        return assist
    if repaired is None:
        return assist
    if _has_required_answers(repaired, mode):
        return repaired
    original_words = sum(len(text.split()) for text in assist.respuestas)
    repaired_words = sum(len(text.split()) for text in repaired.respuestas)
    return repaired if repaired_words > original_words else assist


def _provider_reason(name: str, exc: BaseException) -> str:
    """Translate a provider failure into something the user can act on."""
    from infrastructure.services import interview_live as _live

    kind = _live.nvidia_provider.classify_error(exc)
    if kind == _live.nvidia_provider.SATURATION:
        return f"{name} saturado ahora mismo; repetí la pregunta en unos segundos"
    if kind == _live.nvidia_provider.RATE_LIMIT:
        return f"{name} sin cuota; esperá o sumá otra clave en .env"
    if kind == _live.nvidia_provider.AUTH:
        return f"Clave {name} rechazada; revisá el .env"
    if kind == _live.nvidia_provider.NETWORK:
        return f"Sin respuesta de {name} (red o timeout); reintentá la pregunta"
    return f"{name} no pudo responder este turno"


def _fallback_providers() -> list[tuple[str, Any]]:
    """Configured non-Gemini providers, fastest first."""
    from infrastructure.services import provider_chain

    return provider_chain.fallback_providers()


def has_fallback_provider() -> bool:
    from infrastructure.services import interview_live as _live

    return bool(_live._fallback_providers())


def _fallback_assist(prompt: str, mode: str, origen: str, on_partial=None) -> InterviewAssist | None:
    """Walk the fallback chain, journaling failures instead of swallowing them."""
    from core.errors import record
    from infrastructure.services import interview_live as _live

    chain = _live._fallback_providers()
    if not chain:
        raise CoachUnavailable("No hay proveedor de respaldo configurado (Groq/NVIDIA)")

    reason = ""
    last_exc: BaseException | None = None
    for name, provider in chain:
        if _live.coach_runtime.unavailable(name):
            continue
        try:
            assist = _live.coach_runtime.provider_call(
                name,
                lambda on_partial: _generate_nvidia_assist(prompt, mode, provider, on_partial),
                on_partial=on_partial,
            )
        except Exception as exc:
            last_exc = exc
            reason = _provider_reason(name, exc)
            record(
                f"coach.{name.lower()}.{origen}",
                exc,
                user_msg=reason,
                modo=mode,
                clase=_live.nvidia_provider.classify_error(exc),
            )
            continue
        if assist is not None:
            assist.provider = name
            return assist
    if last_exc is not None:
        raise CoachUnavailable(reason) from last_exc
    raise CoachUnavailable("Proveedores deshabilitados en esta sesión")


def _fallback_partial(callback):
    def publish(text):
        assist = parse_assist_lines(text, partial=True)
        if callback and assist:
            callback(assist)

    return publish


def is_configured() -> bool:
    from infrastructure.services import interview_live as _live

    return _live.gemini_keys.is_configured()


def _session_status(mode: str, provider: str = "Gemini") -> str:
    """Reader-facing status with module and active/fallback provider."""
    from infrastructure.services import interview_live as _live

    title = "Resolver activo" if mode == "resolver" else "Entrevista activa"
    if provider != "Gemini":
        for name, module in _live._fallback_providers():
            if name == provider:
                return f"{title} · {name} · {module.pool.count()} claves"
        return f"{title} · {provider}"
    gemini = _live.gemini_keys.pool.current_label().replace("API", "Gemini", 1)
    ready = ", ".join(
        f"{name} ({module.pool.count()})" for name, module in _live._fallback_providers()
    )
    fallback = f" · respaldo: {ready}" if ready else ""
    return f"{title} · {gemini}{fallback}"


def _rejects_thinking_budget(exc: BaseException) -> bool:
    """True when a 400 looks like the model refusing thinking_budget."""
    detail = str(exc).lower()
    return "400" in detail or "invalid_argument" in detail


def _is_permanent_model_error(exc: BaseException) -> bool:
    detail = str(exc).lower()
    return (
        "invalid_argument" in detail
        or "not found" in detail
        or "not supported" in detail
        or "400" in detail
        or "404" in detail
    )


def _get_client(genai, api_key: str):
    from infrastructure.services import interview_live as _live

    client = _live._client_cache.get(api_key)
    if client is None:
        from google.genai import types

        client = _live.gemini_keys.new_client(genai, types, api_key)
        _live._client_cache[api_key] = client
    return client


def _coach_config(
    model: str,
    mode: str = DEFAULT_ASSIST_MODE,
    thinking: bool = True,
    timeout_seconds: float | None = None,
):
    """Low-latency generation config with thinking_budget=0 when supported."""
    from google.genai import types
    from infrastructure.services import interview_live as _live

    effective_timeout = _live._COACH_REQUEST_TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds
    kwargs: dict[str, Any] = dict(
        temperature=0.2 if mode in ORAL_ASSIST_MODES else 0.4,
        max_output_tokens=700 if mode in _LONG_FORM_MODES else 240,
        http_options=types.HttpOptions(
            timeout=int(
                max(
                    _live._COACH_MIN_REQUEST_SECONDS,
                    min(effective_timeout, _live._COACH_REQUEST_TIMEOUT_SECONDS),
                )
                * 1000
            )
        ),
    )
    if thinking and "2.0" not in model and model not in _live._no_thinking_models:
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    return types.GenerateContentConfig(**kwargs)
