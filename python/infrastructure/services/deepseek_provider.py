"""DeepSeek Flash: proveedor de texto sin thinking.

API compatible con OpenAI, así que reutiliza el mismo cliente HTTP, la
clasificación de errores y los enfriamientos que Groq y NVIDIA.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import ClassVar

from dotenv import load_dotenv

from core.paths import data_root

from config import logger
from infrastructure.services.nvidia_provider import PERMANENT, classify_error, cooldown_for
from infrastructure.services.provider_keys import KeyPool, chat_completion, request_timeout_for

load_dotenv(data_root() / ".env")

DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "").strip() or "https://api.deepseek.com"
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "").strip() or "deepseek-flash"
DEEPSEEK_TOTAL_BUDGET_SECONDS = float(os.getenv("DEEPSEEK_TOTAL_BUDGET_SECONDS", "25"))
_MIN_ATTEMPT_SECONDS = 2.0
_DEFAULT_SYSTEM = "Respondé en español, claro y preciso."


@dataclass
class DeepSeekKeyPool(KeyPool):
    name: ClassVar[str] = "DeepSeek"
    env_prefix: ClassVar[str] = "DEEPSEEK_API_KEY"


pool = DeepSeekKeyPool()


class DeepSeekError(RuntimeError):
    pass


def _request(key, prompt, max_tokens, history, system, timeout, on_partial) -> str:
    messages: list[dict] = [{"role": "system", "content": system or _DEFAULT_SYSTEM}]
    messages.extend(history or [])
    messages.append({"role": "user", "content": prompt})
    return chat_completion(
        name="DeepSeek",
        error_cls=DeepSeekError,
        base_url=DEEPSEEK_BASE_URL,
        key=key,
        body={
            "model": DEEPSEEK_MODEL,
            "thinking": {"type": "disabled"},
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": max_tokens,
            "stream": on_partial is not None,
        },
        timeout=timeout,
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
    """Una respuesta, rotando claves dentro de un presupuesto de tiempo fijo."""
    if not pool.is_configured():
        raise DeepSeekError("No hay claves DeepSeek configuradas")
    budget = budget_seconds if budget_seconds is not None else DEEPSEEK_TOTAL_BUDGET_SECONDS
    deadline = time.monotonic() + budget
    last_exc: BaseException | None = None
    for key in pool.available():
        remaining = deadline - time.monotonic()
        if remaining < _MIN_ATTEMPT_SECONDS:
            break
        started = time.monotonic()
        try:
            text = _request(
                key, prompt, max_tokens, history, system,
                min(request_timeout_for(max_tokens, 20.0, 45.0), remaining), on_partial,
            )
        except Exception as exc:
            last_exc = exc
            kind = classify_error(exc)
            logger.warning("%s falló (%s): %s", pool.label(key), kind, exc)
            if kind == PERMANENT:
                raise DeepSeekError(str(exc)) from exc
            pool.mark_unavailable(key, cooldown_for(kind))
            continue
        pool.clear_cooldown(key)
        logger.info(
            "Respuesta generada con %s modelo=%s en %.0f ms",
            pool.label(key), DEEPSEEK_MODEL, (time.monotonic() - started) * 1000.0,
        )
        return text
    raise DeepSeekError(f"DeepSeek sin respuesta dentro de {budget:.0f}s: {last_exc}")


def is_configured() -> bool:
    return pool.is_configured()
