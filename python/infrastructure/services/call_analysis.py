"""Sugerencia de clasificación de llamadas: reglas locales + Ollama opcional.

Ollama nunca es requisito: si no responde dentro del timeout (corto) o devuelve
algo inválido, se degrada a las reglas. Nada se conecta al importar el módulo.
"""

from __future__ import annotations

import json
import re
import unicodedata
import urllib.error
import urllib.request
from typing import Callable, Protocol

from core.domain.diligencia import Suggestion

DEFAULT_MODEL = "qwen2.5:7b-instruct"
OLLAMA_URL = "http://localhost:11434/api/generate"
DEFAULT_TIMEOUT_S = 2.0
BUILTIN_KEYWORDS = ["porro", "merca", "plata", "fierro", "paquete", "transa", "cana", "gendarmería"]

_AUTOMATED = ("el numero que usted marco", "deje su mensaje", "despues del tono", "comuniquese mas tarde",
              "no se encuentra disponible", "fuera del area", "buzon de voz")
_FILLER = {"hola", "adios", "chau", "alo", "si", "no", "bueno", "eh", "ah", "che", "dale", "buenas", "buen", "dia",
           "tardes", "noches", "que", "tal", "hello", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete",
           "ocho", "nueve", "cero", "diez"}
_AI_FIELDS = {"summary", "personas", "lugares", "horarios", "propuesta"}


class LocalLLM(Protocol):
    def analyze(self, text: str, model: str, timeout: float) -> dict | None: ...


def _normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value.casefold())
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", _normalize(text))


def rule_outcome(text: str, keywords: list[str]) -> tuple[str | None, str, list[str]]:
    words = _words(text)
    normalized = " ".join(words)
    hits = [item for item in keywords
            if _normalize(item).strip() and re.search(rf"(?<![a-z0-9]){re.escape(_normalize(item).strip())}(?![a-z0-9])", normalized)]
    if hits:
        return "review", "Se detectaron palabras clave configuradas.", hits
    if len(words) < 3 or not any(char.isalpha() for char in _normalize(text)):
        return "negative", "No hay suficiente diálogo para transcribir.", []
    if any(phrase in normalized for phrase in _AUTOMATED):
        return "negative", "Mensaje automático o buzón de voz.", []
    if all(word in _FILLER or word.isdigit() for word in words):
        return "negative", "Sólo saludos, despedidas o números: no hay conversación.", []
    return None, "Sin regla concluyente; revisá la transcripción.", []


class OllamaClient:
    """Cliente HTTP mínimo; devuelve None ante cualquier falla (servicio caído, JSON inválido)."""

    def __init__(self, url: str = OLLAMA_URL, opener: Callable = urllib.request.urlopen) -> None:
        self._url = url
        self._opener = opener

    def analyze(self, text: str, model: str = DEFAULT_MODEL, timeout: float = DEFAULT_TIMEOUT_S) -> dict | None:
        payload = {"model": model, "prompt": (
            "Analizá esta transcripción y devolvé sólo JSON con exactamente summary (1-2 líneas), personas (array), "
            "lugares (array), horarios (array), propuesta (negative|review|transcribe). No inventes.\n" + text),
            "stream": False, "format": "json", "options": {"temperature": 0}}
        try:
            request = urllib.request.Request(self._url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
            with self._opener(request, timeout=timeout) as response:
                envelope = json.loads(response.read().decode())
            data = json.loads(envelope["response"])
        except (OSError, urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError):
            return None
        return data if _valid_ai_payload(data) else None


def _valid_ai_payload(data: object) -> bool:
    if not isinstance(data, dict) or set(data) != _AI_FIELDS:
        return False
    lists = ("personas", "lugares", "horarios")
    return (isinstance(data["summary"], str)
            and all(isinstance(data[key], list) and all(isinstance(item, str) for item in data[key]) for key in lists)
            and data["propuesta"] in {"negative", "review", "transcribe"})


class CallAnalyzer:
    def __init__(self, llm: LocalLLM | None = None) -> None:
        self._llm = llm if llm is not None else OllamaClient()

    def suggest(self, text: str, duration_s: float = 0, keywords: list[str] | None = None,
                model: str = DEFAULT_MODEL, timeout: float = DEFAULT_TIMEOUT_S) -> Suggestion:
        rule, reason, hits = rule_outcome(text, (keywords or []) + BUILTIN_KEYWORDS)
        if rule == "negative":
            return Suggestion(rule, reason, "", hits, "reglas")
        data = self._llm.analyze(text, model, timeout)
        if data is None:
            return Suggestion(rule or ("review" if duration_s > 60 else "transcribe"), reason, "", hits, "reglas")
        outcome = data["propuesta"]
        if (hits or duration_s > 60) and outcome == "negative":
            outcome = "review"
        source = "reglas+ia" if rule or hits else "ia"
        return Suggestion(outcome, reason if rule else f"Propuesta local: {outcome}.", data["summary"].strip(), hits, source)


def suggest(text: str, duration_s: float = 0, keywords: list[str] | None = None,
            model: str = DEFAULT_MODEL, timeout: float = DEFAULT_TIMEOUT_S) -> Suggestion:
    return CallAnalyzer().suggest(text, duration_s, keywords, model, timeout)
