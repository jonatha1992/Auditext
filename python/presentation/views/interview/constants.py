"""Constantes de configuración y dependencias inyectadas de InterviewFrame."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from infrastructure.services import resolver_material

NO_IDEAS = "Enfocate en una experiencia concreta y su resultado."

# Cuánto se espera con la devolución en pantalla antes de pasar sola a la
# próxima pregunta del práctico oral académico. En None el avance queda
# 100% manual: el estudiante decide cuándo apretar "Siguiente pregunta".
NEXT_QUESTION_GRACE_MS: int | None = 4000

CONTEXT_SETTING_KEY = "interview_context"
MODE_SETTING_KEY = "interview_assist_mode"
RESOLVER_MODE_SETTING_KEY = "resolver_assist_mode"
NOTEBOOK_ID_SETTING_KEY = "notebooklm_selected_id"
NOTEBOOK_TITLE_SETTING_KEY = "notebooklm_selected_title"
RESOLVER_SUBJECT_SETTING_KEY = f"resolver_selected_id_{resolver_material.DEFAULT_PROFILE}"
NOTEBOOK_PLACEHOLDER = "Seleccioná una materia…"
NOTEBOOK_PROFILE_SETTING_KEY = "notebooklm_profile"
PROFILE_PLACEHOLDER = "Conectá una cuenta…"


def notebook_id_setting_key(profile: str | None) -> str:
    """Clave de la materia elegida, separada por cuenta.

    Cada cuenta ve su propio catálogo, así que una sola clave global hacía que
    al cambiar de cuenta se restaurara una materia que esa cuenta no tiene.
    """
    return f"{NOTEBOOK_ID_SETTING_KEY}_{profile}" if profile else NOTEBOOK_ID_SETTING_KEY


@dataclass(frozen=True)
class FrameDeps:
    """Límites externos inyectados desde la fachada para testeo y mocks."""

    show_error: Callable[..., Any]
    show_info: Callable[..., Any]
    show_warning: Callable[..., Any]
    ask_input: Callable[..., Any]
    tts_provider: Callable[[], Any]
    grace_ms_provider: Callable[[], int | None]
