"""NVIDIA NIM text generation with API-key rotation.

Latency contract: this provider runs inside a live conversation, so a call that
takes longer than the user is willing to wait is worth less than no call at all.
Every request is therefore bounded twice — a per-request socket timeout and a
total budget across key rotation — and failures are classified so a transient
saturation error does not park a key for half a minute.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import ClassVar

from dotenv import load_dotenv

from core.paths import data_root

from config import logger
from infrastructure.services.provider_keys import (
    KeyPool,
    chat_completion,
    request_timeout_for as _request_timeout_for,
)

load_dotenv(data_root() / ".env")

NVIDIA_BASE_URL = os.getenv(
    "NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"
).rstrip("/")
# Default verificado contra el endpoint real (763 ms, devolvió "OK") el
# 2026-09-20. El anterior, `nvidia/nemotron-3-nano-30b-a3b`, llegó a su end of
# life el 2026-09-01 y responde HTTP 410 con cualquier key.
#
# Aparecer en el catálogo de /v1/models NO prueba que el modelo sirva:
# `nvidia/nemotron-nano-3-30b-a3b` está listado y contesta HTTP 404
# "Function not found for account". Cualquier reemplazo se prueba con una
# llamada real antes de entrar acá.
NVIDIA_MODEL = (
    os.getenv("NVIDIA_MODEL", "").strip() or "nvidia/nemotron-3.5-lightning-30b-a3b"
)

# Socket timeout for a small request. Non-streaming responses arrive in one go,
# so a long answer needs proportionally more room than a short one.
NVIDIA_REQUEST_TIMEOUT_SECONDS = 20
NVIDIA_MAX_REQUEST_TIMEOUT_SECONDS = 40

# Hard ceiling for a whole generate() call, key rotation and retries included.
# This is the value that stops the app from appearing frozen: whatever happens
# upstream, the coach gets an answer or an error back within this window.
NVIDIA_TOTAL_BUDGET_SECONDS = float(
    os.getenv("NVIDIA_TOTAL_BUDGET_SECONDS", "").strip() or 45.0
)
# Below this there is no point starting another HTTP request.
_MIN_ATTEMPT_SECONDS = 3.0

# Cooldowns per failure class. The old flat 30 s was the bug: NVIDIA's
# "Worker local total request limit reached" clears in seconds, so parking the
# only configured key for 30 s turned one transient 503 into half a minute of
# dead app.
_COOLDOWN_SATURATION = 6.0
_COOLDOWN_RATE_LIMIT = 45.0
_COOLDOWN_AUTH = 600.0
_COOLDOWN_DEFAULT = 30.0

# Pause before re-trying a saturated endpoint, when the budget allows it.
_SATURATION_BACKOFF_SECONDS = 1.5


@dataclass
class NvidiaKeyPool(KeyPool):
    name: ClassVar[str] = "NVIDIA"
    env_prefix: ClassVar[str] = "NVIDIA_API_KEY"


pool = NvidiaKeyPool()


class NvidiaError(RuntimeError):
    pass


class NvidiaBudgetExceeded(NvidiaError):
    """The total time budget ran out before any key produced an answer."""


# Failure classes. The string is what decides the cooldown and whether another
# attempt is worth the remaining budget.
SATURATION = "saturacion"
RATE_LIMIT = "cuota"
AUTH = "auth"
NETWORK = "red"
PERMANENT = "permanente"

_SATURATION_MARKERS = (
    "worker local total request limit",
    "resourceexhausted",
    "503",
    "502",
    "504",
    "overloaded",
    "capacity",
)
_RATE_LIMIT_MARKERS = ("429", "rate limit", "rate_limit", "quota", "too many requests")
_AUTH_MARKERS = ("401", "402", "403", "credit", "invalid api key", "unauthorized")
_NETWORK_MARKERS = (
    "timed out", "timeout", "408", "connection", "conexión", "conexion",
    "temporarily unavailable", "reset by peer", "500",
)


def classify_error(exc: BaseException) -> str:
    """Bucket a failure so the caller knows how long to back off."""
    detail = str(exc).lower()
    for marker in _SATURATION_MARKERS:
        if marker in detail:
            return SATURATION
    for marker in _RATE_LIMIT_MARKERS:
        if marker in detail:
            return RATE_LIMIT
    for marker in _AUTH_MARKERS:
        if marker in detail:
            return AUTH
    for marker in _NETWORK_MARKERS:
        if marker in detail:
            return NETWORK
    return PERMANENT


_COOLDOWNS = {
    SATURATION: _COOLDOWN_SATURATION,
    RATE_LIMIT: _COOLDOWN_RATE_LIMIT,
    AUTH: _COOLDOWN_AUTH,
    NETWORK: _COOLDOWN_DEFAULT,
}


def cooldown_for(kind: str) -> float:
    return _COOLDOWNS.get(kind, _COOLDOWN_DEFAULT)


# Un 400 de argumento no dice nada de la clave ni del endpoint: dice que el
# request estaba mal armado. Rotar claves contra eso es tiempo tirado, porque
# las diez fallan igual.
#
# Esto es una función aparte y NO una clase nueva de `classify_error` a
# propósito. `nvidia_provider.generate` y `groq_provider.generate` hacen
# `if kind == PERMANENT: raise` como atajo de aborto total; meter un bucket
# nuevo los haría caer en `pool.mark_unavailable` y barrer todas las claves
# justo en el caso donde barrerlas no sirve para nada. La clasificación queda
# como está —la comparten coach, Groq y NVIDIA— y quien necesite el matiz lo
# pregunta acá.
#
# Sin "400" pelado en la lista: matchearía cosas como "4000 tokens".
_CLIENT_REQUEST_MARKERS = (
    "invalid_argument",
    "invalid argument",
    "400 bad request",
    "http 400",
    "minimum allowed deadline",
)


def is_client_request_error(exc: BaseException) -> bool:
    """True when OUR request was malformed — not the key, not the endpoint."""
    # Cuota y auth mandan: ahí la clave sí es el problema y hay que marcarla.
    if classify_error(exc) in (RATE_LIMIT, AUTH):
        return False
    detail = str(exc).lower()
    return any(marker in detail for marker in _CLIENT_REQUEST_MARKERS)


def request_timeout_for(max_tokens: int) -> float:
    return _request_timeout_for(
        max_tokens, NVIDIA_REQUEST_TIMEOUT_SECONDS, NVIDIA_MAX_REQUEST_TIMEOUT_SECONDS
    )


_DEFAULT_SYSTEM = (
    "/no_think\nSeguí exactamente las instrucciones. "
    "Entregá únicamente la respuesta final."
)


def _request(
    key: str,
    prompt: str,
    max_tokens: int,
    history: list[dict] | None = None,
    system: str | None = None,
    timeout: float | None = None,
    on_partial=None,
) -> str:
    messages: list[dict] = [{"role": "system", "content": system or _DEFAULT_SYSTEM}]
    # Prior turns go between the system prompt and the new question so the model
    # can follow up without the caller re-stating the conversation by hand.
    messages.extend(history or [])
    messages.append({"role": "user", "content": prompt})

    return chat_completion(
        name="NVIDIA",
        error_cls=NvidiaError,
        base_url=NVIDIA_BASE_URL,
        key=key,
        body={
            "model": NVIDIA_MODEL,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": max_tokens,
            "reasoning_budget": 0,
            "stream": on_partial is not None,
        },
        timeout=timeout or NVIDIA_REQUEST_TIMEOUT_SECONDS,
        on_partial=on_partial,
    )


def generate(
    prompt: str,
    *,
    max_tokens: int = 480,
    history: list[dict] | None = None,
    system: str | None = None,
    budget_seconds: float | None = None,
    on_partial=None,
) -> str:
    """Generate text, rotating through every configured NVIDIA key.

    `history` carries prior chat turns as {"role": "user"|"assistant", "content": ...}.
    `budget_seconds` caps the whole call — rotation and retries included — so a
    saturated endpoint costs a bounded wait instead of freezing the session.
    """
    if not pool.is_configured():
        raise NvidiaError("No hay claves NVIDIA configuradas")

    budget = budget_seconds if budget_seconds is not None else NVIDIA_TOTAL_BUDGET_SECONDS
    deadline = time.monotonic() + budget
    base_timeout = request_timeout_for(max_tokens)
    min_attempt = 0.05 if on_partial is not None else _MIN_ATTEMPT_SECONDS

    last_exc: BaseException | None = None
    attempts = 0
    saturated_only = True

    while True:
        remaining = deadline - time.monotonic()
        if remaining < min_attempt:
            break

        keys = pool.available()
        if not keys:
            # Every key is cooling down. Waiting is only worth it when the
            # cooldown is shorter than what is left of the budget.
            wait = pool.seconds_until_available()
            if wait <= 0 or wait >= remaining - _MIN_ATTEMPT_SECONDS:
                break
            time.sleep(wait)
            continue

        progressed = False
        for key in keys:
            remaining = deadline - time.monotonic()
            if remaining < min_attempt:
                break
            progressed = True
            attempts += 1
            started = time.monotonic()
            try:
                text = _request(
                    key,
                    prompt,
                    max_tokens,
                    history,
                    system,
                    timeout=min(base_timeout, remaining),
                    **({"on_partial": on_partial} if on_partial is not None else {}),
                )
                pool.clear_cooldown(key)
                logger.info(
                    "Respuesta generada con %s modelo=%s en %.0f ms (intento %d)",
                    pool.label(key),
                    NVIDIA_MODEL,
                    (time.monotonic() - started) * 1000.0,
                    attempts,
                )
                return text
            except Exception as exc:
                last_exc = exc
                kind = classify_error(exc)
                if kind != SATURATION:
                    saturated_only = False
                logger.warning(
                    "%s falló (%s, %.0f ms): %s",
                    pool.label(key),
                    kind,
                    (time.monotonic() - started) * 1000.0,
                    exc,
                )
                if kind == PERMANENT:
                    raise NvidiaError(str(exc)) from exc
                pool.mark_unavailable(key, cooldown_for(kind))

        if not progressed:
            break
        # Only saturation is worth a second sweep: the endpoint frees workers in
        # seconds, whereas quota and auth failures will fail identically.
        if not saturated_only:
            break
        remaining = deadline - time.monotonic()
        if remaining < min_attempt + _SATURATION_BACKOFF_SECONDS:
            break
        time.sleep(_SATURATION_BACKOFF_SECONDS)

    elapsed = budget - max(0.0, deadline - time.monotonic())
    if last_exc is None:
        raise NvidiaBudgetExceeded(
            f"NVIDIA sin claves disponibles dentro de {budget:.0f}s"
        )
    message = (
        f"Todas las claves NVIDIA fallaron tras {attempts} intento(s) "
        f"en {elapsed:.0f}s: {last_exc}"
    )
    if attempts == 0:
        raise NvidiaBudgetExceeded(message) from last_exc
    raise NvidiaError(message) from last_exc


def is_configured() -> bool:
    return pool.is_configured()
