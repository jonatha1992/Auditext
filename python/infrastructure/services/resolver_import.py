"""Importación de cuadernos de NotebookLM al índice local SQLite de Resolver."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from functools import partial
from pathlib import Path

from infrastructure.services.notebook_ingest import IngestResult, ingest
from infrastructure.services.notebooklm_service import NotebookRef
from infrastructure.services.notebooklm_sources import nlm_json
from infrastructure.services.resolver_material import index_path, register_local_subject


def import_notebook(
    profile: str, notebook_id: str, title: str, *,
    catalog_profile: str, catalog: Sequence[NotebookRef], refresh: bool = False,
    root: Path | None = None, fetch: Callable[..., object] = nlm_json,
) -> IngestResult:
    """Import a selection from the caller's catalog snapshot for this profile."""
    path = index_path(profile, notebook_id, root=root)
    if (
        path is None or profile != profile.strip() or profile != catalog_profile
        or not title.strip() or not any(ref.id == notebook_id and ref.title == title for ref in catalog)
    ):
        raise ValueError('Seleccioná un cuaderno válido del catálogo del perfil activo.')

    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        result = ingest(conn, partial(fetch, notebook=notebook_id, profile=profile),
                        notebook=notebook_id, refresh=refresh, prune_missing=False)
    if result['chunks']:
        register_local_subject(path.parent, NotebookRef(notebook_id, title))
    return result
