"""Gemini API key pool with rotation on quota exhaustion.

Reads keys from .env (never hardcoded):

    GEMINI_API_KEY=...
    GEMINI_API_KEY_2=...
    GEMINI_API_KEY_3=...

Or a single comma-separated line:

    GEMINI_API_KEYS=key1,key2,key3
"""

from __future__ import annotations

from dataclasses import dataclass, field

from dotenv import load_dotenv

from core.paths import data_root

from config import logger
from infrastructure.services.provider_keys import collect_api_keys

load_dotenv(data_root() / ".env")


def _collect_keys() -> list[str]:
    """Keys de Gemini. Nombre histórico; la lógica vive en collect_api_keys()."""
    return collect_api_keys("GEMINI_API_KEY")


def new_client(genai, types, api_key, timeout_ms=None, single_attempt=False):
    """Única construcción de genai.Client. `timeout_ms` va en MILISEGUNDOS."""
    # google-genai 3.6 arma la URL de Live contra una versión que hoy responde
    # 404 ("server rejected WebSocket connection"); con v1beta explícita el
    # handshake pasa en todos los modelos live. Fijarlo acá evita que cada
    # feature tenga que acordarse.
    opciones: dict = {"api_version": "v1beta"}
    if timeout_ms is not None:
        opciones["timeout"] = timeout_ms
    if single_attempt:
        opciones["retry_options"] = types.HttpRetryOptions(attempts=1)
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(**opciones))


# Modelos retirados por Google: responden 404 "no longer available" con
# cualquier key. Se filtran en un solo lugar porque llegan desde el .env
# (GEMINI_MODEL) y envenenan varias features a la vez — coach, resumen y
# transcripción apuntaban todas a gemini-2.5-flash.
# Verificado contra models.list el 2026-08-06.
RETIRED_MODELS = frozenset(
    {
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-1.5-flash",
        "gemini-1.5-pro",
        "gemini-1.0-pro",
        "gemini-pro",
    }
)


def usable_models(models) -> list[str]:
    """Deduplicate a model preference list and drop the retired ones.

    Order is preserved: the caller's priority is the whole point. An empty
    result means every configured model is dead, which the caller must handle —
    silently substituting a model would hide a broken .env.
    """
    seen: set[str] = set()
    usable: list[str] = []
    for model in models:
        name = (model or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        if name in RETIRED_MODELS:
            logger.warning(
                "Modelo %s esta retirado por Google (404); se omite. "
                "Actualiza GEMINI_MODEL en .env",
                name,
            )
            continue
        usable.append(name)
    return usable


@dataclass
class KeyPool:
    """Ordered API keys; skip exhausted ones within a run."""

    _keys: list[str] = field(default_factory=_collect_keys)
    _exhausted: set[str] = field(default_factory=set)
    _index: int = 0

    def reload(self) -> None:
        self._keys = _collect_keys()
        self._exhausted.clear()
        self._index = 0

    def is_configured(self) -> bool:
        return bool(self._keys)

    def count(self) -> int:
        return len(self._keys)

    def available(self) -> list[str]:
        return [k for k in self._keys if k not in self._exhausted]

    def current_label(self) -> str:
        """Human label like 'API 1/3' (never exposes the key)."""
        total = self.count()
        if not total:
            return "API 0/0"
        avail = self.available()
        if not avail:
            return f"API agotadas 0/{total}"
        # Position among all keys of the current one
        cur = avail[0]
        pos = self._keys.index(cur) + 1
        return f"API {pos}/{total}"

    def current(self) -> str | None:
        for k in self._keys[self._index :] + self._keys[: self._index]:
            if k not in self._exhausted:
                self._index = self._keys.index(k)
                return k
        return None

    def mark_exhausted(self, key: str | None = None) -> str | None:
        """Mark key exhausted; return next available key or None."""
        k = key or self.current()
        if k:
            self._exhausted.add(k)
            logger.warning("Gemini key marcada agotada (%s)", self.current_label())
        return self.current()

    def is_quota_error(self, exc: BaseException) -> bool:
        detail = str(exc).lower()
        return (
            "429" in detail
            or "quota" in detail
            or "resource_exhausted" in detail
            or "rate limit" in detail
            or "rate_limit" in detail
        )


# Process-wide pool (reloadable).
pool = KeyPool()


def is_configured() -> bool:
    return pool.is_configured()
