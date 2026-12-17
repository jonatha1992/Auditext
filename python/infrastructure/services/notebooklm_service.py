"""Small subprocess adapter for the unofficial NotebookLM CLI.

NotebookLM does not currently expose a public application API. Keeping the
community CLI behind this module prevents presentation code from depending on
its command syntax and makes failures recoverable.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


def study_context_key(profile: str, notebook_id: str) -> str:
    return f"notebooklm_context_{profile.encode('utf-8').hex()}:{notebook_id}"


def cached_study_context(
    get_setting: Callable[[str], str | None], profile: str | None, notebook_id: str,
) -> str:
    value = (get_setting(study_context_key(profile, notebook_id)) or "").strip() if profile else ""
    if value.startswith("[NotebookLM · ") and value.endswith("]") and "\n" not in value:
        return ""
    return value


class NotebookLMError(RuntimeError):
    """NotebookLM is unavailable, unauthenticated, or returned invalid data."""


@dataclass(frozen=True)
class NotebookRef:
    id: str
    title: str
    source_count: int = 0

    @property
    def label(self) -> str:
        suffix = f" · {self.source_count} fuentes" if self.source_count else ""
        return f"{self.title}{suffix}"


@dataclass(frozen=True)
class ProfileRef:
    """One authenticated NotebookLM account known to the CLI."""

    name: str
    email: str = ""

    @property
    def label(self) -> str:
        return f"{self.email} ({self.name})" if self.email else self.name


def _nlm_executable() -> str:
    local_name = "nlm.exe" if os.name == "nt" else "nlm"
    local = Path(sys.executable).resolve().parent / local_name
    if local.exists():
        return str(local)
    found = shutil.which("nlm")
    if found:
        return found
    raise NotebookLMError(
        "Falta el cliente NotebookLM. Instalá notebooklm-mcp-cli en el entorno."
    )


def _profile_env(profile: str | None) -> dict[str, str] | None:
    """Environment that pins one account for a single CLI call.

    Segundo cinturón detrás de ``--profile``. ``NLM_PROFILE`` funciona en la
    0.9.4 — ``load_config()`` lo vuelca sobre ``auth.default_profile``, que es
    exactamente el fallback de ``get_client(None)`` — pero el CLI no lo
    documenta en ningún lado (no aparece en ``nlm --ai``), así que no es
    comportamiento contractual: si lo renombran, la app vuelve a leer la cuenta
    equivocada y en silencio. El flag es el que manda; esto solo cubre algún
    subcomando futuro que no lo exponga.

    Lo que NO se hace acá, ni se debe: ``nlm login switch``. Ese comando
    reescribe el default de toda la máquina, y ese mismo CLI lo usan otras
    herramientas (el MCP de NotebookLM, por ejemplo): elegir una materia acá
    les cambiaría la cuenta por la espalda. Todo va por proceso.
    """
    if not profile:
        return None
    env = dict(os.environ)
    env["NLM_PROFILE"] = profile
    return env


def _run_json(args: list[str], timeout: int = 120, profile: str | None = None):
    command = [_nlm_executable(), *args, "--json"]
    if profile:
        # Mecanismo documentado y verificado en ``nlm notebook list --help`` y
        # ``nlm query notebook --help`` (0.9.4), que son los dos únicos
        # comandos que pasan por acá.
        command += ["--profile", profile]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_profile_env(profile),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise NotebookLMError("NotebookLM tardó demasiado en responder.") from exc
    if completed.returncode:
        detail = (completed.stderr or completed.stdout or "").strip()
        if "auth" in detail.lower() or "login" in detail.lower():
            raise NotebookLMError(
                "NotebookLM no está conectado. Tocá «Conectar» e iniciá sesión."
            )
        raise NotebookLMError(detail or "NotebookLM no pudo completar la operación.")
    raw = completed.stdout.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise NotebookLMError("NotebookLM devolvió una respuesta inválida.") from exc


def _items(payload) -> list[dict]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("notebooks", "items", "data", "results"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            nested = _items(value)
            if nested:
                return nested
    return []


def list_notebooks(profile: str | None = None) -> list[NotebookRef]:
    payload = _run_json(["notebook", "list"], timeout=45, profile=profile)
    notebooks: list[NotebookRef] = []
    for item in _items(payload):
        notebook_id = str(item.get("id") or item.get("notebook_id") or "").strip()
        title = str(item.get("title") or item.get("name") or "").strip()
        if not (notebook_id and title):
            continue
        count = item.get("source_count") or item.get("sources_count") or 0
        try:
            source_count = int(count)
        except (TypeError, ValueError):
            source_count = 0
        notebooks.append(NotebookRef(notebook_id, title, source_count))
    return sorted(notebooks, key=lambda notebook: notebook.title.casefold())


_SYNC_QUESTION = """Prepará una guía de consulta para responder un examen oral.
Incluí definiciones, relaciones, procedimientos, fórmulas o ejemplos importantes
de las fuentes. Organizala por temas y usá información concreta. Máximo 2200
caracteres. Respondé solo con la guía en español, sin introducción."""

# Una materia con decenas de fuentes tarda varios minutos en armar la síntesis:
# 120 s se quedaba corto y el sync fallaba dejando el botón de inicio bloqueado.
SYNC_TIMEOUT_S = 300
SYNC_CLI_TIMEOUT_S = 270


def sync_study_context(notebook_id: str, profile: str | None = None) -> str:
    payload = _run_json(
        [
            "query",
            "notebook",
            notebook_id,
            _SYNC_QUESTION,
            "--timeout",
            str(SYNC_CLI_TIMEOUT_S),
        ],
        timeout=SYNC_TIMEOUT_S,
        profile=profile,
    )
    if isinstance(payload, str):
        answer = payload
    elif isinstance(payload, dict):
        answer = str(
            payload.get("answer")
            or payload.get("response")
            or payload.get("text")
            or ""
        )
    else:
        answer = ""
    answer = answer.strip()
    if not answer:
        raise NotebookLMError("NotebookLM no devolvió material para esta materia.")
    return answer[:2500]


def launch_login(profile: str | None = None) -> None:
    creationflags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    args = [_nlm_executable(), "login"]
    if profile:
        args += ["--profile", profile]
    subprocess.Popen(args, creationflags=creationflags)


# ``  <nombre>: <email>`` en la salida de ``nlm login profile list``. Ese
# comando no acepta ``--json`` (verificado en la 0.9.4), así que la lista se lee
# del texto plano; sin TTY el CLI no emite códigos de color.
_PROFILE_LINE = re.compile(r"^\s{2}(\S+):\s*(.*)$")


def list_profiles() -> list[ProfileRef]:
    """Accounts the CLI has credentials for, in the order it reports them."""
    command = [_nlm_executable(), "login", "profile", "list"]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise NotebookLMError("NotebookLM tardó demasiado en responder.") from exc
    if completed.returncode:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise NotebookLMError(detail or "No se pudieron leer las cuentas de NotebookLM.")
    profiles: list[ProfileRef] = []
    for line in (completed.stdout or "").splitlines():
        match = _PROFILE_LINE.match(line.rstrip())
        if not match:
            continue
        name, email = match.group(1), match.group(2).strip()
        # Una cuenta sin credenciales válidas se lista como "(invalid)": no
        # sirve para consultar, y ofrecerla solo produce un error más tarde.
        if not email or email.startswith("("):
            continue
        profiles.append(ProfileRef(name, email))
    return profiles
