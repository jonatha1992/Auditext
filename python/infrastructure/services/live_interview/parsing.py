"""Parsing and spoken-text sanitization for coach responses."""

from __future__ import annotations

import json
import re

from infrastructure.services import keyword_marks
from infrastructure.services.live_interview.models import InterviewAssist

_MIN_ANSWER_WORDS = 20
_MIN_EXPANSION_WORDS = 20

_ASSIST_LINE = re.compile(r"^\s*([RAPI])\s*[:：]\s*(.*)$")
_LATEX_WRAPPER = re.compile(
    r"\\(?:text|textbf|textit|mathrm|mathit|mathbf|operatorname)\s*\{([^{}]*)\}"
)
_LATEX_FRACTION = re.compile(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
_LATEX_SQRT = re.compile(r"\\sqrt\s*\{([^{}]*)\}")
_LATEX_OPERATORS = {
    r"\cdot": " por ",
    r"\times": " por ",
    r"\div": " dividido ",
    r"\leq": " menor o igual que ",
    r"\le": " menor o igual que ",
    r"\geq": " mayor o igual que ",
    r"\ge": " mayor o igual que ",
    r"\neq": " distinto de ",
    r"\equiv": " congruente con ",
    r"\pm": " más o menos ",
    r"\mid": " divide a ",
    r"\in": " pertenece a ",
    r"\infty": " infinito ",
}
_LATEX_OPERATOR_RE = re.compile(
    "|".join(re.escape(k) for k in sorted(_LATEX_OPERATORS, key=len, reverse=True))
)
_MATH_DELIMS = re.compile(r"\$\$?|\\[()\[\]]|\\\\")
_LATEX_LEFTOVER = re.compile(r"\\([a-zA-Z]+)")
_LATEX_TYPOGRAPHIC = frozenset(
    {"left", "right", "displaystyle", "textstyle", "quad", "qquad", "limits"}
)
_BRACES = re.compile(r"[{}]" )
_MD_MARKS = re.compile(r"__|`+")
_EXAMPLE_MARKERS = re.compile(
    r"\s*\b(Por ejemplo,|Otro caso:|Otro ejemplo:|Segundo caso:)\s*",
    re.IGNORECASE,
)


def _has_required_answers(assist: InterviewAssist, mode: str) -> bool:
    """Require useful spoken depth, not merely non-empty answer cards."""
    answers = [text for text in assist.respuestas if (text or "").strip()]
    if mode != "examen_oral":
        return bool(answers)
    if len(answers) < 2:
        return False
    return (
        len(answers[0].split()) >= _MIN_ANSWER_WORDS
        and len(answers[1].split()) >= _MIN_EXPANSION_WORDS
    )


def _format_examples(value: str) -> str:
    """Split the expansion into bullets so the examples are scannable."""
    if not value:
        return value
    text = _EXAMPLE_MARKERS.sub(lambda m: "\n• " + m.group(1) + " ", value)
    return text.strip()


def _clean_spoken(value: str, keep_keywords: bool = False) -> str:
    """Turn LaTeX/markdown markup into something sayable out loud."""
    text = _LATEX_WRAPPER.sub(r"\1", value or "")
    text = _LATEX_FRACTION.sub(r"\1 sobre \2", text)
    text = _LATEX_SQRT.sub(r"raíz de \1", text)
    text = _LATEX_OPERATOR_RE.sub(lambda m: _LATEX_OPERATORS[m.group(0)], text)
    text = _MATH_DELIMS.sub("", text)
    text = _LATEX_LEFTOVER.sub(
        lambda m: "" if m.group(1) in _LATEX_TYPOGRAPHIC else m.group(1), text
    )
    text = _BRACES.sub("", text)
    text = _MD_MARKS.sub("", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text if keep_keywords else keyword_marks.plain(text)


def parse_assist_text(text: str) -> InterviewAssist | None:
    """Extract InterviewAssist from model TEXT (JSON, optionally fenced)."""
    raw = (text or "").strip()
    if not raw:
        return None

    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
    if fence:
        raw = fence.group(1).strip()

    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return None
    blob = raw[start : end + 1]
    try:
        data = json.loads(blob)
    except json.JSONDecodeError:
        return None

    pregunta = str(data.get("pregunta_es") or "").strip()
    respuestas_raw = data.get("respuestas") or []
    if not isinstance(respuestas_raw, list):
        respuestas_raw = [respuestas_raw]
    respuestas = [c for r in respuestas_raw if (c := _clean_spoken(str(r)))][:2]
    ideas_raw = data.get("ideas_clave") or []
    if not isinstance(ideas_raw, list):
        ideas_raw = [ideas_raw]
    ideas = [c for v in ideas_raw if (c := _clean_spoken(str(v)))][:3]
    if not pregunta and not respuestas:
        return None
    return InterviewAssist(pregunta, respuestas, ideas)


def parse_assist_lines(text: str, partial: bool = False) -> InterviewAssist | None:
    """Extract InterviewAssist from the line format (R:/A:/P:/I:)."""
    raw = (text or "").strip()
    if not raw:
        return None

    respuesta = ampliada = pregunta = ""
    ideas: list[str] = []
    for line in raw.splitlines():
        match = _ASSIST_LINE.match(line)
        if not match:
            continue
        tag, value = match.group(1), _clean_spoken(match.group(2), keep_keywords=True)
        if tag == "R":
            respuesta = value
        elif tag == "A":
            ampliada = value
        elif tag == "P":
            pregunta = keyword_marks.plain(value)
        elif tag == "I":
            ideas = [p.strip() for p in keyword_marks.plain(value).split(";") if p.strip()][:3]

    if not respuesta and not pregunta:
        return None
    marcadas = [respuesta] if respuesta else []
    if respuesta and ampliada:
        marcadas.append(_format_examples(ampliada))
    return InterviewAssist(
        pregunta,
        [keyword_marks.plain(m) for m in marcadas],
        ideas,
        partial=partial,
        marcadas=marcadas,
    )


def parse_assist(text: str, partial: bool = False) -> InterviewAssist | None:
    """Parse coach output in either format (lines or legacy JSON)."""
    return parse_assist_lines(text, partial=partial) or parse_assist_text(text)
