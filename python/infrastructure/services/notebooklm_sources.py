"""Consulta de catálogo y contenido de fuentes vía CLI de NotebookLM."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from uuid import UUID

from infrastructure.services.notebooklm_service import NotebookLMError, _nlm_executable


class SourceError(RuntimeError):
    def __init__(self, reason: str, retryable: bool = False):
        super().__init__(reason)
        self.retryable = retryable


def nlm_json(action: str, identifier: str, *, notebook: str, profile: str, executable: str | Path | None = None) -> object:
    if action not in ('list', 'content') or str(UUID(identifier)) != identifier:
        raise ValueError('Operación o ID de NotebookLM inválido')
    if action == 'list' and identifier != notebook:
        raise ValueError('Cuaderno fuera del piloto')
    try:
        command = [str(executable or _nlm_executable()), 'source', action, identifier, '--json', '--profile', profile]
        result = subprocess.run(
            command, capture_output=True, encoding='utf-8', timeout=35,
            env={**os.environ, 'PYTHONUTF8': '1', 'NLM_PROFILE': profile},
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise SourceError('timeout 35 s', retryable=True) from exc
    except (NotebookLMError, OSError, UnicodeError) as exc:
        raise SourceError(type(exc).__name__) from exc
    if result.returncode:
        diagnostic = (result.stderr or result.stdout).lower()
        transient = re.search(r'\b(?:429|500|502|503|504|timeout|timed out|rate limit)\b', diagnostic)
        auth = re.search(r'\b(?:401|403|auth|login|unauthenticated)\b', diagnostic)
        reason = auth.group() if auth else transient.group() if transient else 'CLI error'
        raise SourceError(f'exit {result.returncode}: {reason}', bool(transient and not auth))
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise SourceError('JSON inválido') from exc
