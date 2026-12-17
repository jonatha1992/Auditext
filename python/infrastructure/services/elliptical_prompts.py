"""Convierte consignas elípticas del examinador en preguntas completas.

"La comparación entre TCP y UDP" no lleva signo de pregunta pero es una
consigna; sin expandirla el detector la descartaba como frase suelta.
"""
import re

_NARRATIVE_VERB = re.compile(
    r"\b(?:permite|representa|muestra|modela|qued[oó]|quedaron|fue|fueron|"
    r"vimos|analizamos|explicamos|estuvimos|usamos|comentamos|hablamos|sirve|son|es)\b",
    re.I,
)

DANGLING_QUESTION_END = re.compile(
    r"\b(?:y|o|de|del|la|el|los|las|que|qué|entre|para|por|con|sin|un|una|frente(?:\s+a)?)\s*$",
    re.I,
)
_POLITE_LEAD = re.compile(r"^(?:me\s+gustar[ií]a|quisiera|quiero)\s+(?:conocer|saber|entender)\s+", re.I)

_EXPANSIONS = (
    (r"^(?:las\s+)?caracter[ií]sticas(\s+principales)?\s+(del?\s+.+)$",
     "¿Cuáles son las características{0} {1}?"),
    (r"^([^,;:.?!]+?)[,;:]?\s+((?:en\s+)?una\s+(?:sola\s+)?(?:frase|oraci[oó]n)"
     r"(?:\s+(?:(?:bien|muy)\s+)?(?:simple|sencilla|breve))?)$", "¿Qué es {0}, {1}?"),
    (r"^(?:la\s+)?comparaci[oó]n(?:\s+entre)?\s+(.+?)\s+y\s+(.+)$", "¿Cómo se comparan {0} y {1}?"),
    (r"^(.+?)\s+versus\s+(.+)$", "¿Cuál es la diferencia entre {0} y {1}?"),
    (r"^(?:la\s+)?funci[oó]n\s+(de(?:l|\s+la)?\s+.+)$", "¿Cuál es la función {0}?"),
    (r"^(?:los\s+)?elementos\s+(de(?:l|\s+la)?\s+.+)$", "¿Cuáles son los elementos {0}?"),
    (r"^(?:las\s+)?(ventajas|desventajas)\s+(de(?:l|\s+la)?\s+.+)$", "¿Cuáles son las {0} {1}?"),
    (r"^(?:un\s+)?ejemplo\s+(de(?:l|\s+la)?\s+.+)$", "¿Podés dar un ejemplo {0}?"),
    (r"^(?:la\s+)?relaci[oó]n\s+(entre\s+.+)$", "¿Qué relación hay {0}?"),
)

_LOWER_AFTER = ("¿Cómo se comparan ", "¿Cuál es la diferencia entre ")


def expand_elliptical_prompt(elliptical: str) -> str | None:
    """Pregunta completa para una consigna elíptica, o None si no aplica."""
    if len(elliptical) > 120 or DANGLING_QUESTION_END.search(elliptical) or _NARRATIVE_VERB.search(elliptical):
        return None
    prompt = _POLITE_LEAD.sub("", elliptical, count=1)
    for pattern, template in _EXPANSIONS:
        match = re.fullmatch(pattern, prompt, re.I)
        if not match:
            continue
        question = template.format(*match.groups(default=""))
        for prefix in _LOWER_AFTER:
            if question.startswith(prefix) and len(question) > len(prefix):
                rest = question[len(prefix):]
                question = prefix + rest[0].lower() + rest[1:]
                break
        return re.sub(
            r"(?<=las\s)(?:Ventajas|Desventajas)",
            lambda value: value.group(0).lower(),
            question,
        )
    return None
