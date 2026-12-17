"""Core data models, exceptions, and mode/language constants for interview_live."""

from __future__ import annotations

from dataclasses import dataclass, field

DEFAULT_ASSIST_MODE = "entrevista"
ORAL_ASSIST_MODES = frozenset({"examen_oral", "prueba_oral", "resolver"})
_LONG_FORM_MODES = frozenset({"resolver", "examen_oral"})

DEFAULT_ANSWER_LANG = "en"
ANSWER_LANGS = {
    "en": "SIEMPRE en inglés",
    "es": "SIEMPRE en español",
    "auto": "en el mismo idioma en que habla el INTERLOCUTOR",
}


def resolve_answer_lang(mode: str, answer_lang: str | None) -> str:
    """Return the effective answer language for an assistance mode."""
    if mode in ORAL_ASSIST_MODES:
        return "es"
    return answer_lang if answer_lang in ANSWER_LANGS else DEFAULT_ANSWER_LANG


@dataclass
class InterviewAssist:
    pregunta_es: str
    respuestas: list[str]
    ideas_clave: list[str] | None = None
    frase_puente: str = ""
    provider: str = "Gemini"
    partial: bool = False
    marcadas: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class QuestionInterpretation:
    """Conservative reconstruction of a question damaged by streaming STT."""

    question: str = ""
    normalized: str = ""
    confidence: float = 0.0
    reasons: tuple[str, ...] = ()
    intent: str = ""


class InterviewLiveError(Exception):
    """Live session cannot start or all keys/models failed."""


class CoachUnavailable(Exception):
    """No provider could answer this turn. Carries a user-facing reason."""
