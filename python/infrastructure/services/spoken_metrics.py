"""Normalización de términos hablados (F1, métricas, preguntas tras preámbulo) en STT."""

from __future__ import annotations

import re

_CLASSIFICATION = r"clasificaci[oó]n(?: binaria)?"
_DEFINITION = r"qu[eé] es "
_QUESTION_END = r"[?.]?"
_PREFIXED_F1 = re.compile(
    rf"(?P<lead>¿?en {_CLASSIFICATION},? ¿?{_DEFINITION}el )"
    rf"(?:efe uno (?:escolar|escor|score)|F1 score)(?P<tail> y [^¿?!.]+)?{_QUESTION_END}",
    re.I,
)
_SPOKEN_F1 = re.compile(
    rf"(?P<lead>¿?{_DEFINITION})(?:la puntuaci[oó]n efe uno|el efe uno (?:escor|escolar|score))"
    rf"(?P<tail> en {_CLASSIFICATION}(?: y [^¿?!.]+)?{_QUESTION_END})",
    re.I,
)
_CORRUPTED_F1 = re.compile(
    rf"(?P<lead>¿?{_DEFINITION}el )ese uno escort"
    rf"(?P<tail>(?: en {_CLASSIFICATION})?{_QUESTION_END})",
    re.I,
)
_F1_PAIR = re.compile(r"(\bprecisi[oó]n y )recae(?=\s*(?:,? en una sola frase)?$)", re.I)
_NEURAL_CUE = re.compile(
    r"\b(?:red(?:es)?\s+neuronal(?:es)?|entrenar|entrenamiento|gradiente|capas?|pesos?|modelo)\b",
    re.I,
)
_OVERFIT_CUE = re.compile(
    r"\b(?:modelo|datos|entrenamiento|generaliz\w*|clasificaci[oó]n|red(?:es)?\s+neuronal(?:es)?|validaci[oó]n)\b",
    re.I,
)
_RETRO_SPLIT = re.compile(r"\bretro\s+propagaci([oó])n\b", re.I)
_OVERFIT_SPLIT = re.compile(r"\b(el|del|un)\s+sobre\s+ajuste\b", re.I)
# Without the complete request, the clipped lead may be a statement about e.
_CLIPPED_HYPERPARAMETER = re.compile(
    rf"e es un hiper par[aá]metro[.,]? dame dos ejemplos{_QUESTION_END}", re.I,
)
_ORAL_LEAD = (
    r"(?:ah|a ver|bueno|bien|dale|dame|dane|decime|entonces|ahora|mir[aá]|"
    r"arrancamos|arranquemos|empezamos|empecemos|vamos(?: con (?:la primera(?: pregunta)?|el tema))?)"
)
_ORAL_FORMAT = r"(?:en una(?: sola)? frase|sin tecnicismos|con palabras simples|brevemente)"
_EXAM_COMMAND = (
    r"(?:defin[ií]a(?= gente inteligente\b)|defin(?:[ií](?:me)?|a)|explicá|expl[ií]came|"
    r"contame|nombrá|mencioná|describ[ií]|compará|dame un ejemplo de)"
)
# A relative clause inside feedback is not an examiner prompt; require a boundary.
_EMBEDDED_ORAL_PROMPT = re.compile(
    rf"^(?P<lead>(?:{_ORAL_LEAD}[,;: ]+)*)(?P<format>(?:{_ORAL_FORMAT}[,;: ]+)*)"
    rf"¿? *(?P<prompt>(?:qu[eé] (?:es|son)|c[oó]mo funciona(?:n)?|"
    rf"para qu[eé] sirve(?:n)?|{_EXAM_COMMAND}) +\w)",
    re.I,
)
_TRANSITION = re.compile(
    r"\b(?:ahora|chequeo r[aá]pido|otra pregunta|(?:primera|siguiente) pregunta|primera de arranque|"
    r"(?:eso est[aá] (?:bien|correct[oa])|as[ií] est[aá] bien))[,;: ]+"
    r"|(?:^|(?<=[,;:.!] ))(?:correcto|exacto|perfecto)[,;: ]+|(?<=[.;:!]) +|(?=\by si\b)",
    re.I,
)
_DIRECT_ASK = re.compile(
    rf"(?:{_ORAL_FORMAT}[,;: ]+)*(?:qu[eé]|(?:por|para) qu[eé]|"
    rf"c[oó]mo(?! (?:un[ao]?|el|la|si|regla|siempre|por)\b)|"
    rf"(?:de )?cu[aá]l(?:es)?|cu[aá]ndo|d[oó]nde|qui[eé]n(?:es)?|cu[aá]nt[oa]s?|{_EXAM_COMMAND}) +\w",
    re.I,
)
_CONDITIONAL_ASK = re.compile(
    r"^(?:y )?si (?:[^?]+\?|.+?\b(?:qu[eé] (?:pasa|ocurre|cambia|sucede|har[ií]as)|"
    r"cu[aá]l(?:es)? de|[,;] (?:cu[aá]l(?:es)?|c[oó]mo)) +\w)",
    re.I,
)
_TERMINAL_CLAUSE = re.compile(r'[^.!?¿»”"]+[.!?]?$')
_AGENT_SPLIT = re.compile(r"^¿?defin[ií]a gente(?= inteligente\b)", re.I)
_SPLIT_HYPERPARAMETERS = re.compile(
    r"¿?qu[eé] son (?:los )?hiper (?:para metos?|par[aá]metros?)"
    r"(?:[,.?]? (?:y )?(?:dame )?(?P<example>un ejemplo))?[.?]?", re.I,
)
_EXAMPLE_REQUEST = r"(?:con un ejemplo|un ejemplo|dame (?:un|\w+) ejemplos?)"
# Without accents, conjunctions and comparatives can look like interrogatives.
_ORAL_SIGNAL = re.compile(
    rf"\b(?:(?P<format>{_ORAL_FORMAT}|{_EXAMPLE_REQUEST})|"
    r"qu[eé] (?:es|son)|cu[aá]l(?:es)?|d[oó]nde|por qu[eé]|"
    r"para qué|para que(?! (?:un[ao]?|el|la|quede)\b)|"
    r"cómo|como(?! (?:un[ao]?|el|la|si|siempre|por|para|no)\b| \w+ que\b)|"
    r"cuándo|cuando(?! (?:quier[ae]s|un[ao]? de)\b)|"
    r"(?:la )?diferencia entre|la pregunta es|"
    r"def[ií]n(?:[ií][ií]?(?:me)?|[ií]?a)|explicá|expl[ií]came|contame|"
    r"describ[ií]|compará|nombrá|mencioná|dame|decime)\b",
    re.I,
)
_EXAM_PREAMBLE = re.compile(
    rf"^(?:(?:(?!(?:dame|decime)\b){_ORAL_LEAD}|claro|listo|otra(?: r[aá]pida)?|parcial|primera(?: de esas? secci[oó]n)?|"
    rf"(?:sigamos|estamos) con el parcial|{_ORAL_FORMAT}(?: tuya)?)[,;: ]+)+", re.I,
)
_EXAM_BOUNDARY = re.compile(
    r"[.;:!?]+ +|\b(?:otra r[aá]pida|ahora|primera de arranque|en una frase tuya|"
    r"ya cubrimos eso|(?:siguiente|otra) pregunta)\b[,;: ]+", re.I,
)
_TEMPORAL_NOW = re.compile(
    r"\bahora que\b[^?;.!]*\b(?:pasamos|seguimos|terminamos|cambiamos|volvemos|empezamos)\b", re.I,
)
_NOMINAL_PROMPT = re.compile(
    r"\b(?:ahora(?:[,;: ]+(?:seguimos con|pasamos a|vamos con))?|seguimos con|pasamos a|vamos con)"
    r"[,;: ]+¿? *(?:(?P<difference>la diferencia entre \w[^.!?¿;:]*? y \w[^.!?¿;:]*)"
    r"|(?P<concept>el concepto de \w[^.!?¿;:]*)|qu[eé] pasa con (?P<topic>\w[^.!?¿;:]*)"
    r"|comparemos (?P<comparison>\w[^.!?¿;:]*? y \w[^.!?¿;:]*))[.!?]?$", re.I,
)
_TOPIC_EXAMPLE = re.compile(
    r"^(?:(?:el|la|los|las|un|una) )?\w+(?: (?:de )?\w+){0,2}(?:,? )"
    r"(?:dame (?:un|\w+) ejemplos?|con un ejemplo)[.!]?$", re.I,
)


def has_exam_context(text: str) -> bool:
    return bool(re.match(r"^(?:en|con|para|dado|dada|si)\b", text, re.I))


def is_temporal_transition(text: str) -> bool:
    return bool(_TEMPORAL_NOW.search(text))


_ORAL_WORD = re.compile(r"[^\W_]+")


def permissive_exam_prompt(text: str) -> str:
    if len(_ORAL_WORD.findall(text)) < 4:
        return ""
    starts = [0, *(m.end() for m in _EXAM_BOUNDARY.finditer(text) if not is_temporal_transition(text[m.start():]))]
    for start in reversed(starts):
        clause = text[start:].lstrip()
        if is_temporal_transition(clause):
            continue
        head = _EXAM_PREAMBLE.sub("", clause).lstrip("¿ ")
        signal = _ORAL_SIGNAL.match(head)
        if signal and _ORAL_WORD.search(head, signal.end()):
            if signal["format"] and not head.startswith("un ejemplo de "):
                continue
            return head
        if _TOPIC_EXAMPLE.fullmatch(head):
            return clause
    return ""


def _terminal_exam_prompt(text: str) -> str:
    terminal = ""
    for transition in _TRANSITION.finditer(text, max(0, len(text) - 600)):
        boundary = transition.start()
        if is_temporal_transition(text[boundary:]):
            continue
        suffix = text[transition.end():]
        # Don't split an attached conditional from an existing question.
        if text.rfind("¿", 0, boundary) > text.rfind("?", 0, boundary):
            continue
        if 0 < boundary == transition.end() and _DIRECT_ASK.match(terminal or text):
            continue
        if _TERMINAL_CLAUSE.fullmatch(suffix) and (
            _DIRECT_ASK.match(suffix) or _CONDITIONAL_ASK.match(suffix)
        ):
            terminal = suffix
    return terminal


def _material_text(material: object) -> str:
    if isinstance(material, str):
        return material
    parts = (
        getattr(material, "guide", ""),
        getattr(material, "written", ""),
        getattr(material, "fallback", ""),
    )
    return "\n".join(part for part in parts if isinstance(part, str) and part)


def recover_f1_question(text: str, material: object = "") -> str:
    if match := _PREFIXED_F1.fullmatch(text):
        lead = match["lead"].removeprefix("¿").replace("¿", "")
        tail = _F1_PAIR.sub(r"\1recall", match["tail"] or "")
        return f"¿{lead}F1 score{tail}?"
    if match := _SPOKEN_F1.fullmatch(text):
        tail = _F1_PAIR.sub(r"\1recall", match["tail"] or "")
        return f"{match['lead']}el F1 score{tail}"
    # The distorted phrase alone does not establish a classification topic.
    mat = _material_text(material)
    if (
        (match := _CORRUPTED_F1.fullmatch(text))
        and re.search(r"\bF1 score\b", mat, re.I)
        and re.search(rf"\b{_CLASSIFICATION}\b", mat, re.I)
    ):
        return f"{match['lead']}F1 score{match['tail']}"
    return ""


def normalize_spoken_ml_question(text: str, material: object = "") -> tuple[str, list[str]]:
    if _CLIPPED_HYPERPARAMETER.fullmatch(text):
        return "qué es un hiperparámetro dame dos ejemplos", ["hiperparametro"]
    reasons: list[str] = []
    if recovered := recover_f1_question(text, material):
        return recovered, ["f1_score"]
    nominal = _NOMINAL_PROMPT.search(text, max(0, len(text) - 600))
    if nominal and not is_temporal_transition(text):
        if nominal["difference"]:
            prompt = f"Cuál es {nominal['difference'].strip()}"
        elif nominal["concept"]:
            prompt = f"Cuál es {nominal['concept'].strip()}"
        elif nominal["topic"]:
            prompt = f"Qué pasa con {nominal['topic'].strip()}"
        else:
            prompt = f"Cómo se comparan {nominal['comparison'].strip()}"
        return f"¿{prompt}?", ["pregunta_tras_transicion"]
    terminal = _terminal_exam_prompt(text)
    normalized = f"¿{terminal}" if terminal else text
    if terminal:
        reasons.append("pregunta_tras_transicion")
    elif not is_temporal_transition(text) and (match := _EMBEDDED_ORAL_PROMPT.match(text)):
        if match["lead"] or match["format"]:
            request = text[match.start("prompt"):]
            format_hint = match["format"].rstrip(" ,;:")
            normalized = f"¿{format_hint}, {request}" if format_hint else f"¿{request}"
            reasons.append("pregunta_tras_preambulo")
    if match := _SPLIT_HYPERPARAMETERS.fullmatch(normalized):
        example = " Dame un ejemplo" if match["example"] else ""
        return f"¿Qué son los hiperparámetros?{example}", [*reasons, "hiperparametros"]
    if match := _AGENT_SPLIT.match(normalized):
        normalized = f"¿definí agente{normalized[match.end():]}"
        reasons.append("agente_inteligente")
    if _NEURAL_CUE.search(normalized):
        repaired = _RETRO_SPLIT.sub(r"retropropagaci\1n", normalized)
        if repaired != normalized:
            normalized = repaired
            reasons.append("retropropagacion")
    if _OVERFIT_CUE.search(normalized):
        repaired = _OVERFIT_SPLIT.sub(r"\1 sobreajuste", normalized)
        if repaired != normalized:
            normalized = repaired
            reasons.append("sobreajuste")
    return normalized, reasons
