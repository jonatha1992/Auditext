"""Modos de sesión, idiomas y textos de contexto de Entrevista/Resolver."""
from design.tokens import OSCURO

P = OSCURO

MODE_LABELS = {
    "Entrevista laboral": "entrevista",
    "Práctica de idioma": "practica",
    "Conversación general": "general",
    "Simulacro con IA": "simulacro",
    "Examen oral (respuestas completas)": "examen_oral",
    "Práctica oral con profesor IA": "practica_oral",
    "Resolver preguntas": "resolver",
}

INTERVIEW_MODES = ("entrevista", "practica", "general", "simulacro")
RESOLVER_MODES = ("resolver", "examen_oral", "practica_oral")
SIMULATION_MODES = frozenset({"simulacro", "practica_oral"})

LANG_SETTING_KEY = "interview_answer_lang"
LANG_LABELS = {
    "Español": "es",
    "Inglés": "en",
    "El del examinador (automático)": "auto",
}

# Cada modo pide un contexto distinto. El CV solo tiene sentido en una entrevista
# laboral; en los demás modos pedimos el tema/situación en lugar del CV.
# 'default_lang' es solo el valor inicial: el usuario puede cambiarlo y su
# elección queda guardada por modo.
MODE_CONTEXT = {
    "entrevista": {
        "label": "CV / CONTEXTO",
        "color": P.warn,
        "placeholder": "Pegá tu CV o el contexto de la sesión (puesto, empresa, tema a practicar...).",
        "show_cv": True,
        "default_lang": "en",
    },
    "practica": {
        "label": "TEMA A PRACTICAR",
        "color": P.accent,
        "placeholder": "¿Qué querés practicar? (tema, situación, nivel de inglés, palabras que te cuestan...).",
        "show_cv": False,
        "default_lang": "en",
    },
    "general": {
        "label": "TEMA DE CONVERSACIÓN",
        "color": P.accent,
        "placeholder": "¿De qué querés hablar? (tema, contexto de la charla...).",
        "show_cv": False,
        "default_lang": "en",
    },
    "simulacro": {
        "label": "PUESTO / CV / CONTEXTO",
        "color": P.accent,
        "placeholder": "Describí el puesto, la empresa, tu experiencia y qué querés practicar.",
        "show_cv": True,
        "default_lang": "es",
    },
    "examen_oral": {
        "label": "PROGRAMA / TEMARIO / CRONOGRAMA",
        "color": P.warn,
        "placeholder": "Pegá el programa, temario o cronograma de la materia (unidades, temas, objetivos, bibliografía...).",
        "show_cv": True,
        "file_button": "Cargar programa…",
        "file_title": "programa, temario o cronograma",
        "default_lang": "es",
    },
    "practica_oral": {
        "label": "TEMARIO PARA EL PROFESOR IA",
        "color": P.accent,
        "placeholder": "Pegá el temario, apuntes o conceptos que querés practicar oralmente.",
        "show_cv": True,
        "file_button": "Cargar material…",
        "file_title": "material para la práctica oral",
        "default_lang": "es",
    },
    "resolver": {
        "label": "TEMA / PROGRAMA / APUNTES",
        "color": P.accent,
        "placeholder": "Pegá el tema, programa de la materia, cronograma, apuntes o material para responder...",
        "show_cv": True,
        "file_button": "Cargar material o programa…",
        "file_title": "material o programa de estudio",
        "default_lang": "es",
    },
}

CONTEXT_PLACEHOLDER = (
    "Pegá tu CV o el contexto de la sesión (puesto, empresa, tema a practicar...)."
)
# Cualquiera de estos textos cuenta como "vacío" al iniciar la sesión.
ALL_PLACEHOLDERS = {CONTEXT_PLACEHOLDER} | {c["placeholder"] for c in MODE_CONTEXT.values()}


def mode_ui_copy(current_mode: str | None, fixed_mode: str | None) -> dict:
    """Textos visibles por modo para la pestaña unificada Resolver/Práctica y Entrevista."""
    practice = current_mode == "practica_oral" or (current_mode is None and fixed_mode == "practica_oral")
    resolver = fixed_mode == "resolver"
    return {
        "header_title": "Práctica oral" if practice else "Resolver preguntas" if resolver else "Entrevista",
        "header_subtitle": (
            "El profesor IA pregunta; vos respondés por micrófono y recibís una devolución." if practice
            else "" if resolver
            else "Escuchá al entrevistador, seguí el hilo y respondé con mayor fluidez. El audio se guarda para reproducirlo en Historial."
        ),
        "prep_subtitle": (
            "Conectá NotebookLM, elegí la materia y el profesor IA preguntará desde ese material." if practice
            else "Pegá el material, elegí el audio de la llamada y el micrófono con el que vas a responder." if resolver
            else "Elegí el modo, pegá tu CV y listo. Al terminar, la entrevista queda en Historial con audio para escuchar."
        ),
        "start_text": (
            "Iniciar práctica oral" if current_mode == "practica_oral"
            else "Iniciar simulacro" if current_mode == "simulacro"
            else "Empezar a resolver" if resolver
            else "Iniciar entrevista"
        ),
        "question_title": "PREGUNTA DEL PROFESOR IA" if practice else "PREGUNTA DETECTADA" if resolver else "PREGUNTA EN ESPAÑOL",
        "question_idle": "Preparando la pregunta del profesor..." if practice else "Esperando una pregunta..." if resolver else "Esperando al entrevistador...",
        "reply_titles": ("DEVOLUCIÓN DEL PROFESOR", "PARA MEJORAR") if practice else ("PARA DECIR", "DETALLES Y EJEMPLOS"),
        "reply_idle": (
            "Aparecerá después de responder. Tu voz se muestra arriba en TU RESPUESTA." if practice
            else "Aparecerá cuando detectemos una pregunta"
        ),
    }
