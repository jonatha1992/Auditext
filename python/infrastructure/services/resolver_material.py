"""Carga y consulta local de material de estudio indexado (SQLite FTS5) para Resolver."""

from __future__ import annotations

import logging
import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

os.environ.setdefault('DISABLE_SQLALCHEMY_CEXT_RUNTIME', '1')
from sqlalchemy import Column, Text, create_engine, select  # noqa: E402
from sqlalchemy.dialects.sqlite import insert  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402
from sqlalchemy.orm import DeclarativeBase, Session  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from core.paths import data_root  # noqa: E402

from infrastructure.services.notebook_lexical import retrieve_lexical  # noqa: E402
from infrastructure.services.notebooklm_service import NotebookRef  # noqa: E402
from infrastructure.services.temario_index import select_context  # noqa: E402

DEFAULT_PROFILE = 'default'
IA_ID = '03801fa9-e1e9-4d82-9737-8bf7f6f4f23f'
NUMERICAL_ID = '6a89256e-fdcb-4ad9-ab73-bc68787434f8'
PROJECTS_ID = '02e4c21b-b324-4b5d-8f33-04fc9f6a74a2'
_LOCAL_SUBJECTS = (
    NotebookRef(IA_ID, 'Inteligencia Artificial'),
    NotebookRef(NUMERICAL_ID, 'Modelización Numérica'),
    NotebookRef(PROJECTS_ID, 'ADMINISTRACION DE PROYECTOS'),
)


def _default_index_root() -> Path:
    return data_root() / '.cache' / 'resolver-fts'


def index_path(profile: str | None, notebook_id: str, *, root: Path | None = None) -> Path | None:
    if not profile:
        return None
    try:
        if str(UUID(notebook_id)) != notebook_id:
            return None
    except ValueError:
        return None
    if root is None:
        override = os.environ.get('AUDITEXT_RESOLVER_INDEX_DIR')
        root = Path(override) if override else _default_index_root()
    # Windows no distingue mayúsculas en rutas; no colapsar perfiles distintos.
    namespace = DEFAULT_PROFILE if profile == DEFAULT_PROFILE else 'p-' + profile.encode('utf-8').hex()
    return root / namespace / f'{notebook_id}.sqlite3'


class _CatalogBase(DeclarativeBase):
    pass


class _CatalogNotebook(_CatalogBase):
    """Materia importada en el catálogo local de un perfil (catalog.sqlite3)."""
    __tablename__ = 'notebook'
    id = Column(Text, primary_key=True)
    title = Column(Text, nullable=False)


def _catalog_engine(path: Path, *, read_only: bool):
    connect = (lambda: open_index(path)) if read_only else (lambda: sqlite3.connect(path))
    return create_engine('sqlite://', creator=connect, poolclass=NullPool)


def register_local_subject(directory: Path, ref: NotebookRef) -> None:
    engine = _catalog_engine(directory / 'catalog.sqlite3', read_only=False)
    try:
        _CatalogBase.metadata.create_all(engine)
        stmt = insert(_CatalogNotebook).values(id=ref.id, title=ref.title)
        stmt = stmt.on_conflict_do_update(index_elements=[_CatalogNotebook.id], set_={'title': stmt.excluded.title},
                                          where=_CatalogNotebook.title != stmt.excluded.title)
        with Session(engine) as session, session.begin():
            session.execute(stmt)
    finally:
        engine.dispose()


def _registered_subjects(catalog: Path) -> dict[str, NotebookRef]:
    engine = _catalog_engine(catalog, read_only=True)
    try:
        with Session(engine) as session:
            rows = session.execute(select(_CatalogNotebook.id, _CatalogNotebook.title))
            return {key: NotebookRef(key, title) for key, title in rows}
    finally:
        engine.dispose()


def local_subjects(profile: str | None) -> list[NotebookRef]:
    anchor = index_path(profile, IA_ID)
    if anchor is None:
        return []
    catalog = anchor.with_name('catalog.sqlite3')
    registered: dict[str, NotebookRef] = {}
    if catalog.is_file():
        try:
            registered = _registered_subjects(catalog)
        except (sqlite3.Error, SQLAlchemyError) as exc:
            logging.getLogger(__name__).info('Catálogo local de Resolver no disponible (%s)', type(exc).__name__)
    subjects = []
    if profile == DEFAULT_PROFILE:
        for ref in _LOCAL_SUBJECTS:
            if ref.id in registered:
                subjects.append(registered.pop(ref.id))
            elif anchor.with_name(f'{ref.id}.sqlite3').is_file():
                subjects.append(ref)
    subjects.extend(sorted(registered.values(), key=lambda ref: (ref.title.casefold(), ref.id)))
    return subjects


def local_profiles() -> list[str]:
    anchor = index_path(DEFAULT_PROFILE, IA_ID)
    assert anchor is not None
    root = anchor.parents[1]
    profiles = [DEFAULT_PROFILE]
    for catalog in sorted(root.glob('p-*/catalog.sqlite3')):
        namespace = catalog.parent.name
        try:
            profile = bytes.fromhex(namespace[2:]).decode('utf-8')
        except ValueError:
            continue
        if profile and namespace == 'p-' + profile.encode('utf-8').hex():
            profiles.append(profile)
    return profiles


def open_index(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=0.05)


@dataclass(frozen=True)
class ResolverMaterial:
    index: Path
    fallback: str
    written: str = ''
    guide: str = ''
    title: str = ''

    def retrieve(self, question: str, budget: int) -> str:
        passage_budget = budget // 2 if self.written else budget
        result = select_context(self.guide.strip(), question, passage_budget)
        if not result:
            try:
                with closing(open_index(self.index)) as conn, conn:
                    conn.execute('BEGIN')
                    passages = retrieve_lexical(conn, question, passage_budget)
            except sqlite3.Error as exc:
                logging.getLogger(__name__).info('Índice de Resolver no disponible (%s)', type(exc).__name__)
                return ''
            if not passages:
                return ''
            result = '\n\n'.join(text for _, text in passages)
        if self.written:
            remaining = budget - len(result) - 2
            result += '\n\n' + select_context(self.written, question, remaining)[:remaining]
        return result
