"""Piezas compartidas por los proveedores de IA: colector de claves, pool con
cooldowns y el POST de chat-completions OpenAI-compatible (NVIDIA y Groq)."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import ClassVar

from config import logger

# ─── Colector canónico de API keys ────────────────────────────────────────
# Este bloque es IDÉNTICO en todos los repos (Auditext, anotador, spinpredictor,
# matchanalyzer, mis_gastos_tracker). Si se toca acá, se replica en los demás.
#
# Unifica cuatro comportamientos que antes estaban repartidos y desparejos:
#   1. Limpia BOM (U+FEFF) y comillas. Bug real de agosto 2026: una key pegada
#      en Railway traía BOM y httpx reventaba con UnicodeEncodeError al armar
#      el header x-goog-api-key. Sólo matchanalyzer lo contemplaba.
#   2. Llega hasta la key N°20. Antes Auditext y anotador cortaban en la 5 y
#      cualquier key nueva se ignoraba sin log ni error.
#   3. Acepta lista en una línea: PREFIJO+S separado por comas o punto y coma
#      (GEMINI_API_KEYS=k1,k2,k3), cómodo para deploys tipo Railway.
#   4. Descarta placeholders del .env.example para que un archivo sin completar
#      falle con "no hay key" y no con un 401 críptico.

_KEY_LIMIT = 20


def _looks_like_placeholder(value: str) -> bool:
    low = value.lower()
    if low.startswith(("your", "tu_", "tu-", "<")):
        return True
    return any(
        marker in low
        for marker in ("api-key-here", "api_key_here", "xxxxxxxx", "changeme", "replace-me")
    )


def _sanitize_api_key(raw):
    """Normaliza una key suelta; devuelve None si no sirve."""
    if not raw:
        return None
    cleaned = str(raw).strip().strip("\ufeff").strip().strip('"').strip("'").strip()
    if not cleaned or _looks_like_placeholder(cleaned):
        return None
    return cleaned


def collect_api_keys(prefix: str, limit: int = _KEY_LIMIT) -> list:
    """
    Junta todas las keys de un proveedor desde el entorno.

    Lee, en este orden y deduplicando por valor:
        PREFIJO+S  (lista separada por comas o ';')
        PREFIJO
        PREFIJO1 .. PREFIJO{limit}      y      PREFIJO_1 .. PREFIJO_{limit}

    Ej. collect_api_keys("GEMINI_API_KEY") lee GEMINI_API_KEYS, GEMINI_API_KEY,
    GEMINI_API_KEY1..20 y GEMINI_API_KEY_1..20.
    """
    keys = []
    seen = set()

    def add(raw) -> None:
        if not raw:
            return
        for part in str(raw).replace(";", ",").split(","):
            key = _sanitize_api_key(part)
            if key and key not in seen:
                seen.add(key)
                keys.append(key)

    add(os.getenv(f"{prefix}S"))
    add(os.getenv(prefix))
    for n in range(1, limit + 1):
        add(os.getenv(f"{prefix}{n}"))
        add(os.getenv(f"{prefix}_{n}"))
    return keys
# ─── fin del colector canónico ────────────────────────────────────────────


def request_timeout_for(max_tokens: int, base: float, ceiling: float) -> float:
    """Scale the socket timeout with the size of the requested answer.

    `stream: False` means nothing arrives until the model finished writing, so a
    1200-token answer legitimately needs longer than a 270-token one. Using the
    short timeout for both is what turned long resolver answers into a parade of
    timeouts that then marked every key unavailable.
    """
    extra = max(0, max_tokens - 300) / 300.0 * 6.0
    return min(ceiling, base + extra)


@dataclass
class KeyPool:
    """Rotating key pool. Subclasses only set `name` and `env_prefix`."""

    name: ClassVar[str]
    env_prefix: ClassVar[str]

    _keys: list[str] | None = None
    _unavailable_until: dict[str, float] | None = None

    def __post_init__(self) -> None:
        if self._keys is None:
            self._keys = collect_api_keys(self.env_prefix)
        if self._unavailable_until is None:
            self._unavailable_until = {}

    def reload(self) -> None:
        self._keys = collect_api_keys(self.env_prefix)
        self._unavailable_until.clear()

    def is_configured(self) -> bool:
        return bool(self._keys)

    def count(self) -> int:
        return len(self._keys)

    def available(self) -> list[str]:
        now = time.monotonic()
        self._unavailable_until = {
            key: deadline
            for key, deadline in self._unavailable_until.items()
            if deadline > now
        }
        return [key for key in self._keys if key not in self._unavailable_until]

    def seconds_until_available(self) -> float:
        """Wait needed before any key comes back, or 0 if one is ready now."""
        if not self._keys or self.available():
            return 0.0
        deadlines = [
            self._unavailable_until[key]
            for key in self._keys
            if key in self._unavailable_until
        ]
        if not deadlines:
            return 0.0
        return max(0.0, min(deadlines) - time.monotonic())

    def label(self, key: str | None = None) -> str:
        total = self.count()
        if key in self._keys:
            return f"{self.name} {self._keys.index(key) + 1}/{total}"
        return f"{self.name} 0/{total}"

    def mark_unavailable(self, key: str, cooldown_seconds: float = 30.0) -> None:
        self._unavailable_until[key] = time.monotonic() + cooldown_seconds
        logger.warning(
            "%s pausada %.0f segundos antes de reintentar",
            self.label(key),
            cooldown_seconds,
        )

    def clear_cooldown(self, key: str) -> None:
        self._unavailable_until.pop(key, None)


def chat_completion(
    *,
    name: str,
    error_cls: type[Exception],
    base_url: str,
    key: str,
    body: dict,
    timeout: float,
    on_partial=None,
    extra_headers: dict | None = None,
) -> str:
    """POST /chat/completions and return the stripped answer text."""
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            **(extra_headers or {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if on_partial is not None:
                from infrastructure.services.openai_stream import read_stream
                return read_stream(response, on_partial, timeout)
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")[:500]
        except Exception:
            detail = str(exc)
        raise error_cls(f"{name} HTTP {exc.code}: {detail}") from exc
    except Exception as exc:
        raise error_cls(f"{name} conexión: {exc}") from exc

    try:
        text = payload["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise error_cls(f"{name} devolvió una respuesta sin contenido") from exc
    if not text:
        raise error_cls(f"{name} devolvió una respuesta vacía")
    return text
