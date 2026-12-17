"""Marcas **clave** del coach: solo para pantalla, nunca para voz ni historial."""

from __future__ import annotations

import re

MAX_KEYWORDS = 3
_PAIR = re.compile(r"\*\*([^*]+?)\*\*")


def plain(text: str) -> str:
    """Texto sin asteriscos: lo que lee el TTS y lo que se guarda."""
    return (text or "").replace("*", "")


def segments(text: str) -> list[tuple[str, bool]]:
    """Parte el texto en (fragmento, es_clave).

    Solo cuentan las marcas cerradas, hasta ``MAX_KEYWORDS``. Una marca abierta
    (el stream cortó a mitad de la clave) o un asterisco suelto se muestran como
    texto común sin el asterisco, así nunca aparece uno en pantalla.
    """
    text = text or ""
    parts: list[tuple[str, bool]] = []
    pos = 0
    for match in list(_PAIR.finditer(text))[:MAX_KEYWORDS]:
        parts.append((text[pos:match.start()], False))
        parts.append((match.group(1), True))
        pos = match.end()
    parts.append((text[pos:], False))
    return [(plain(chunk), bold) for chunk, bold in parts if plain(chunk)]
