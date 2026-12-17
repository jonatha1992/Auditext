"""Audio PCM conversion, STT delta merging, and Spanish oral question detection."""

from __future__ import annotations

import re

import numpy as np

from infrastructure.services.elliptical_prompts import DANGLING_QUESTION_END, expand_elliptical_prompt
from infrastructure.services.spoken_metrics import (
    is_temporal_transition,
    normalize_spoken_ml_question,
    permissive_exam_prompt,
)
from infrastructure.services.live_interview.models import QuestionInterpretation


def float32_to_pcm16(audio: np.ndarray) -> bytes:
    """Convert mono float32 [-1,1] to little-endian 16-bit PCM."""
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    pcm = np.clip(audio.astype(np.float32) * 32767.0, -32768, 32767).astype(np.int16)
    return pcm.tobytes()


def merge_transcript_delta(current: str, chunk: str) -> str:
    """Join streaming STT deltas without inventing word boundaries."""
    raw = chunk or ""
    if not raw.strip():
        return current
    return current + raw if current else raw.lstrip()


_ORAL_COMMAND_STEMS = (
    "expl[ií]c", "describ", "defin", "mencion", "justific", "compar",
    "analiz", "desarroll", "enumer", "nombr", "indic", "señal", "senal",
    "diferenci", "distingu", "relacion", "ejemplific", "caracteriz",
    "clasific", "argument", "fundament", "resolv", "calcul", "demostr",
    "plante", "detall", "ampli", "profundiz", "cont", r"cu[eé]nt", "habl",
    "decim", "dec", r"d[ií]g", "resuelv", "pens", "piens",
)
_ORAL_COMMAND_STEM_RE = r"(?:" + "|".join(_ORAL_COMMAND_STEMS) + r")"
_ORAL_IMPERATIVE_END = r"[aáeéií]"
_ORAL_COMMAND_RE = _ORAL_COMMAND_STEM_RE + r"(?:" + _ORAL_IMPERATIVE_END + r"|ar|er|ir)(?:me|nos|lo|la|los|las|le|les)?"
_TERMINAL_CONTEXT_COMMAND = re.compile(
    r"(?:^|\bahora\b[,:]?\s+)" + _ORAL_COMMAND_STEM_RE + _ORAL_IMPERATIVE_END
    + r" ?(?:me|nos)(?:los?|las?)\b[^.!?¿\"«»]*[.!?]?$",
    re.IGNORECASE,
)

_QUESTION_START = re.compile(
    r"^\s*¿?\s*(?:"
    r"qu[eé]|por\s+qu[eé]|para\s+qu[eé]|c[oó]mo|cu[aá]l(?:es)?|cu[aá]ndo|d[oó]nde|"
    r"qui[eé]n(?:es)?|cu[aá]nt[oa]s?|"
    + _ORAL_COMMAND_RE
    + r")\b",
    re.IGNORECASE,
)

_CONFIRMATION_TAG = (
    r"(?:no|verdad|cierto|s[ií]|ok|viste|entend[eé]s|se\s+entiende|"
    r"me\s+explico|correcto|vale)"
)
_LEADING_CONFIRMATION_TAG = re.compile(
    r"^\s*¿\s*" + _CONFIRMATION_TAG + r"\s*\?\s*", re.IGNORECASE
)
_TRAILING_CONFIRMATION_TAG = re.compile(
    r"\s*,?\s*¿\s*" + _CONFIRMATION_TAG + r"\s*\?\s*$", re.IGNORECASE
)
_LEADING_DISCOURSE = re.compile(
    r"^\s*(?:bueno(?:\s+a\s+ver)?|bien|y\s+bueno|eh|este|a\s+ver|"
    r"entonces|ahora|ah\b|vale\b|est[aá]\s+bien|mir[aá])\s*[,.:;!?-]*\s*",
    re.IGNORECASE,
)
_ORAL_COMMAND_START = re.compile(
    r"^\s*(?:" + _ORAL_COMMAND_RE + r")\b", re.IGNORECASE
)
_INDIRECT_COMMAND_START = re.compile(
    r"^\s*(?:necesito|quiero|quisiera|te\s+pido)(?:\s+que)?\s+"
    r"(?:me\s+)?(?:explic|describ|defin|mencion|justific|compar|analiz|desarroll|"
    r"enumer|nombr|indic|diferenci|relacion|ejemplific|resolv|calcul|demostr)\w*\b",
    re.IGNORECASE,
)
_POLITE_REQUEST = re.compile(
    r"^\s*(?:(?:a\s+ver\s+si\s+)?(?:me\s+)?(?:pod[eé]s|puede|podr[ií]as?)\s+"
    r"(?:explic|dec|cont|describ|compar)\w*|(?:quiero|quisiera)\s+saber\b|"
    r"necesito\s+(?:una\s+)?(?:comparaci[oó]n|explicaci[oó]n|definici[oó]n)\b)",
    re.IGNORECASE,
)
_EMBEDDED_COMMAND = re.compile(
    r"(?:^|:\s+|a\s+ver\s+si\s+)(?:" + _ORAL_COMMAND_RE + r")\b",
    re.IGNORECASE,
)
_EMBEDDED_QUESTION = re.compile(
    r"\b(?:para\s+qu[eé]\s+sirv(?:e|en)|qu[eé]\s+(?:diferencia\s+hay|"
    r"representa|muestra|modela|significa)|c[oó]mo\s+funciona|"
    r"por\s+qu[eé]\s+importa|cu[aá]l(?:es)?\s+ser[ií]a(?:n)?)\b",
    re.IGNORECASE,
)
_EXPLANATORY_LEAD = re.compile(
    r"^\s*(?:el\s+profesor|la\s+profesora|ya\s+sabemos|despu[eé]s\s+veremos|"
    r"luego\s+veremos|estuvimos|estuve|hemos|se\s+explic[oó])\b",
    re.IGNORECASE,
)
_FEEDBACK_CONTEXT = re.compile(
    r"\b(?:porque|explicaste|falt[oó]|estuvo|fue|qued[oó]|muy\s+buena?)\b",
    re.IGNORECASE,
)
_SHORT_CONTEXTUAL_QUESTION = re.compile(
    r"^\s*¿\s*(?:(?:y\s+)?(?:qué|por\s+qué|para\s+qué|cómo|cuál(?:es)?|"
    r"cuándo|dónde|quién(?:es)?|cuánt[oa]s?)\b|y\s+.+?)\s*\?\s*$",
    re.IGNORECASE,
)
_COORDINATED_OBJECT_QUESTION = re.compile(
    r"(¿[^¿?!.]{8,})\? y ((?:qu[eé] (?:intervalos?|subintervalos?|mitad(?:es)?|ramas?)|"
    r"cu[aá]l(?:es)?) (?:conserva|retiene|descarta)\?)$",
    re.IGNORECASE,
)
_EXAMPLE_FOLLOW_UP = re.compile(r"(?<=\?) dame un ejemplo[.!]?$", re.I)


def _strip_leading_discourse(text: str) -> str:
    """Expose the examiner's verb after a short run of conversational filler."""
    clean = text
    for _ in range(4):
        stripped = _LEADING_DISCOURSE.sub("", clean, count=1)
        if stripped == clean:
            break
        clean = stripped
    return clean


def _has_incompatible_script(text: str) -> bool:
    """Reject obvious non-Latin STT hallucinations in Spanish oral modes."""
    return bool(re.search(r"[぀-ヿ㐀-鿿가-힯]", text or ""))


def extract_question_candidate(text: str) -> str:
    """Return only the latest actual question/academic instruction in STT text."""
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if _SHORT_CONTEXTUAL_QUESTION.match(clean) and not _has_incompatible_script(clean):
        return clean
    if len(clean) < 12:
        return ""
    last_open = clean.rfind("¿")
    if last_open >= 0 and (coordinated := _COORDINATED_OBJECT_QUESTION.match(clean, last_open)):
        main, continuation = coordinated.groups()
        if not (
            _LEADING_CONFIRMATION_TAG.match(main + "?")
            or DANGLING_QUESTION_END.search(main)
            or _has_incompatible_script(coordinated.group(0))
        ):
            return f"{main} y {continuation}"

    closed_questions = list(re.finditer(r"¿[^?]{2,}\?", clean))
    if len(closed_questions) >= 2:
        previous_match, latest_match = closed_questions[-2:]
        previous, latest = previous_match.group(0), latest_match.group(0)
        gap = clean[previous_match.end():latest_match.start()]
        if not gap.strip() and not _has_incompatible_script(previous + latest):
            return f"{previous.strip()} {latest.strip()}"

    had_leading_confirmation = False
    while True:
        without_leading_tag = _LEADING_CONFIRMATION_TAG.sub("", clean, count=1)
        if without_leading_tag == clean:
            break
        had_leading_confirmation = True
        clean = without_leading_tag.strip()
    clean = _TRAILING_CONFIRMATION_TAG.sub("", clean, count=1).strip()
    if len(clean) < 12:
        return ""
    if _TERMINAL_CONTEXT_COMMAND.search(clean, max(0, len(clean) - 600)) and not _has_incompatible_script(clean):
        return _strip_leading_discourse(clean)[-600:]

    last_open = clean.rfind("¿")
    if last_open >= 0:
        tail = clean[last_open:]
        closed = re.match(r"¿[^?]{8,}\?", tail)
        if closed:
            return tail if _EXAMPLE_FOLLOW_UP.match(tail, closed.end()) else closed.group(0).strip()
        if len(tail) >= 12:
            return tail[:600].strip()

    sentences = [
        part.strip(" -–—")
        for part in re.split(r"(?<=[.!?。！？])\s+|\n+", clean)
        if part.strip()
    ]
    for sentence in reversed(sentences):
        if is_temporal_transition(sentence) and not sentence.endswith("?"):
            continue
        candidate = _strip_leading_discourse(sentence)
        if _has_incompatible_script(candidate):
            continue
        is_explanatory = bool(_EXPLANATORY_LEAD.match(candidate))
        embedded_q = _EMBEDDED_QUESTION.search(candidate) if not is_explanatory else None
        if embedded_q and _FEEDBACK_CONTEXT.search(candidate[:embedded_q.start()]):
            embedded_q = None
        qualifies = (
            candidate.endswith("?")
            or bool(_QUESTION_START.match(candidate))
            or bool(_INDIRECT_COMMAND_START.match(candidate))
            or bool(_POLITE_REQUEST.match(candidate))
            or bool(_EMBEDDED_COMMAND.search(candidate))
            or bool(embedded_q)
        )
        if had_leading_confirmation and not candidate.endswith("?"):
            qualifies = bool(_ORAL_COMMAND_START.match(candidate))
        if len(candidate) >= 12 and qualifies:
            return candidate[-600:]
    return ""


def _canonical_question(text: str) -> str:
    clean = re.sub(r"\s+", " ", text).strip().rstrip(".!?").strip()
    clean = clean.lstrip("¿").strip()
    clean = re.sub(
        r"^(qué\s+diferencia(?:\s+(?!hay\b|existe\b|entre\b)[\wáéíóúñ-]+)?)\s+entre\b",
        r"\1 hay entre",
        clean,
        flags=re.I,
    )
    if re.match(r"^diferencia\s+entre\b", clean, re.I):
        clean = f"Cuál es la {clean}"
    if _EXAMPLE_FOLLOW_UP.search(clean):
        return f"¿{clean}"
    return f"¿{clean}?" if clean else ""


def _infer_question_intent(text: str) -> str:
    """Classify the examiner's requested operation, independent of phrasing."""
    clean = (text or "").casefold()
    intents = (
        ("compare", r"\b(?:diferenci|distingu|compar|versus|ventajas?\s+[^?]+?\s+frente\s+a\b)"),
        ("define", r"\b(?:defin|qu[eé]\s+(?:es|son)\b|significa)"),
        ("explain", r"\b(?:explic|describ|funci[oó]n|c[oó]mo|para\s+qu[eé])"),
        ("enumerate", r"\b(?:enumer|nombr|mencion|elementos|tipos|caracter[ií]sticas)"),
        ("justify", r"\b(?:justific|por\s+qu[eé]|fundament)"),
        ("exemplify", r"\b(?:ejemplific|ejemplo)"),
        ("solve", r"\b(?:resolv|calcul|demostr|plante)"),
    )
    for intent, pattern in intents:
        if re.search(pattern, clean):
            return intent
    return "question"


def interpret_question_candidate(text: str, *, material: object = "", permissive: bool = False) -> QuestionInterpretation:
    """Recover high-confidence Spanish questions without inventing their intent."""
    raw = re.sub(r"\s+", " ", (text or "")).strip()
    if not raw or _has_incompatible_script(raw):
        return QuestionInterpretation(normalized=raw)

    normalized = raw
    reasons: list[str] = []

    repaired = re.sub(r"\bd[ií]a\s+rama\b", "diagrama", normalized, flags=re.I)
    repaired = re.sub(r"\bd[ií]a\s+grama\b", "diagrama", repaired, flags=re.I)
    if repaired != normalized:
        normalized = repaired
        reasons.append("diagrama")

    repaired = re.sub(r"\bcasos?\s+de\s+usoy\b", "casos de uso y", normalized, flags=re.I)
    if repaired != normalized:
        normalized = repaired
        reasons.append("uso_y")

    repaired = re.sub(r"\bcas\s+del\s+uso\b", "caso de uso", normalized, flags=re.I)
    if repaired != normalized:
        normalized = repaired
        reasons.append("caso_de_uso")

    if re.search(r"\b(?:nodos?|join)\b", normalized, re.I):
        repaired = re.sub(r"\bfor\b(?=\s+o\s+join\b)", "fork", normalized, flags=re.I)
        if repaired != normalized:
            normalized = repaired
            reasons.append("fork_join")

    academic_cue = re.search(
        r"\b(?:diagramas?|nodos?|asociaci[oó]n|multiplicidad|modelos?|clases?|grafos?)\b",
        normalized,
        re.I,
    )
    if academic_cue:
        repaired = re.sub(
            r"\beh\s+(?=(?:representa|muestra|modela|sirve)\b)",
            "qué ",
            normalized,
            flags=re.I,
        )
        if repaired != normalized:
            normalized = repaired
            reasons.append("interrogativo")

    multipart = re.match(
        r"^(en\s+un\s+caso\s+de\s+uso\s+de\s+[^.?!]+)\.\s*"
        r"([^.?!]{3,100}?\s+incluir[ií]as)\.\s*"
        r"(considerando\s+[^.?!]+)[.?!]?$",
        normalized,
        re.I,
    )
    if multipart:
        context, request, constraint = multipart.groups()
        normalized = f"¿{context}, qué {request}, {constraint}?"
        reasons.append("contexto_consigna_restriccion")

    normalized, ml_reasons = normalize_spoken_ml_question(normalized, material)
    reasons.extend(ml_reasons)

    candidate = extract_question_candidate(normalized)
    if not candidate:
        elliptical = _strip_leading_discourse(normalized).rstrip(".!? ")
        if expanded := expand_elliptical_prompt(elliptical):
            candidate = normalized = expanded
            reasons.append("consigna_eliptica")
    if candidate and len(candidate.split()) > 2 and DANGLING_QUESTION_END.search(candidate.rstrip(".!? …")):
        return QuestionInterpretation(normalized=normalized, reasons=tuple(reasons))
    if not candidate:
        if not permissive or not (candidate := permissive_exam_prompt(normalized)):
            return QuestionInterpretation(normalized=normalized, reasons=tuple(reasons))
        normalized = candidate
        reasons.append("senal_oral")

    confidence = 0.9 if reasons else 1.0
    return QuestionInterpretation(
        question=_canonical_question(candidate),
        normalized=normalized,
        confidence=confidence,
        reasons=tuple(reasons) or ("directa",),
        intent=_infer_question_intent(candidate),
    )


def looks_actionable_question(text: str) -> bool:
    """True for a clear unpunctuated prompt that is not cut mid-phrase."""
    clean = (text or "").strip()
    if len(clean.split()) < 6 or DANGLING_QUESTION_END.search(clean):
        return False
    return bool(interpret_question_candidate(clean).question)


def looks_complete_question(text: str) -> bool:
    """Gate the fast flush path on punctuation and a complete local interpretation."""
    clean = (text or "").strip()
    if len(clean) < 12 or not clean.endswith(("?", ".", "!")):
        return False
    return bool(interpret_question_candidate(clean).question)


def _looks_like_unsupported_definition(context: str, utterance: str) -> bool:
    """Fast local guard against defining a corrupted, out-of-context term."""
    question = (utterance or "").casefold()
    match = re.search(r"\bqu[eé]\s+es\s+(?:un[ao]?\s+)?([a-záéíóúñ]{10,})", question)
    if not match:
        return False
    term = match.group(1)
    material = (context or "").casefold()
    if len(material) < 40 or material == "(sin contexto)":
        return False
    return term not in material
