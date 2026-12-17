"""Ingesta e indexación incremental en SQLite FTS5 de fuentes de NotebookLM."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable, Iterator
from itertools import zip_longest
from typing import TypedDict
from uuid import UUID

from infrastructure.services.notebooklm_sources import SourceError


class IndexCounts(TypedDict):
    sources: int
    available: int
    source_chars: int
    chunks: int
    embeddings: int
    errors: dict[str, int]


class IngestResult(IndexCounts):
    fetched: int
    reused: int
    failed: int
    retained: int


SCHEMA = '''
CREATE TABLE IF NOT EXISTS source(
    id TEXT PRIMARY KEY, metadata TEXT NOT NULL, state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, error TEXT, chars INTEGER
);
CREATE TABLE IF NOT EXISTS chunk(
    id INTEGER PRIMARY KEY AUTOINCREMENT, source_id TEXT NOT NULL REFERENCES source(id),
    ordinal INTEGER NOT NULL, text TEXT NOT NULL, UNIQUE(source_id, ordinal)
);
CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(
    text, content='chunk', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS chunk_insert AFTER INSERT ON chunk BEGIN
    INSERT INTO chunk_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunk_delete AFTER DELETE ON chunk BEGIN
    INSERT INTO chunk_fts(chunk_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TABLE IF NOT EXISTS embedding(
    chunk_id INTEGER PRIMARY KEY REFERENCES chunk(id) ON DELETE CASCADE,
    model TEXT NOT NULL, vector BLOB NOT NULL
);
'''


def passages(text: str, size: int = 900, overlap: int = 160) -> Iterator[str]:
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = max(text.rfind(sep, end - 100, end) for sep in ('\n', ' ', '\t'))
            if boundary > start:
                end = boundary
        fragment = text[start:end].strip()
        if fragment:
            yield fragment
        if end == len(text):
            break
        start = end - overlap
        while start < end and not text[start].isspace():
            start += 1


def ingest(
    conn: sqlite3.Connection, fetch: Callable[[str, str], object],
    pause: Callable[[float], None] = time.sleep, *, notebook: str,
    refresh: bool = False, prune_missing: bool = True,
) -> IngestResult:
    conn.execute('PRAGMA foreign_keys=ON')
    conn.executescript(SCHEMA)
    rows = fetch('list', notebook)
    if not isinstance(rows, list) or not rows:
        raise SourceError('Catálogo de fuentes vacío o inválido')
    try:
        ids = {row['id'] for row in rows}
        if len(ids) != len(rows) or any(str(UUID(key)) != key for key in ids):
            raise ValueError('ID inválido o repetido')
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise SourceError('Catálogo de fuentes inválido') from exc
    if prune_missing:
        with conn:
            for (old,) in conn.execute('SELECT id FROM source'):
                if old not in ids:
                    conn.execute('DELETE FROM chunk WHERE source_id=?', (old,))
                    conn.execute('DELETE FROM source WHERE id=?', (old,))
    activity = dict(fetched=0, reused=0, failed=0, retained=0)
    for row in rows:
        key = row['id']
        metadata = json.dumps(row, ensure_ascii=False, sort_keys=True)
        previous = conn.execute('SELECT metadata,state FROM source WHERE id=?', (key,)).fetchone()
        if not refresh and previous == (metadata, 'ok'):
            activity['reused'] += 1
            continue
        for attempt, delay in enumerate((0.0, 1.5, 4.0), 1):
            pause(delay)
            try:
                data = fetch('content', key)
                text = data.get('content') if isinstance(data, dict) else None
                del data
                if not isinstance(text, str) or not text.strip():
                    del text
                    raise SourceError('contenido vacío o inválido')
            except SourceError as exc:
                if exc.retryable and attempt < 3:
                    continue
                with conn:
                    conn.execute('''INSERT INTO source(id,metadata,state,attempts,error) VALUES (?,?,'failed',?,?)
                        ON CONFLICT(id) DO UPDATE SET metadata=excluded.metadata,state='failed',
                        attempts=source.attempts+excluded.attempts,error=excluded.error''',
                        (key, metadata, attempt, str(exc)))
                activity['failed'] += 1
                activity['retained'] += conn.execute('SELECT chars IS NOT NULL FROM source WHERE id=?', (key,)).fetchone()[0]
                break
            with conn:
                conn.execute('''INSERT INTO source VALUES (?,?,'ok',?,NULL,?) ON CONFLICT(id) DO UPDATE SET
                    metadata=excluded.metadata,state='ok',attempts=source.attempts+excluded.attempts,
                    error=NULL,chars=excluded.chars''', (key, metadata, attempt, len(text)))
                stored = conn.execute('SELECT text FROM chunk WHERE source_id=? ORDER BY ordinal', (key,))
                unchanged = all(old == (part,) for old, part in zip_longest(stored, passages(text)))
                stored.close()
                if not unchanged:
                    conn.execute('DELETE FROM chunk WHERE source_id=?', (key,))
                    conn.executemany('INSERT INTO chunk(source_id,ordinal,text) VALUES (?,?,?)',
                                     ((key, idx, part) for idx, part in enumerate(passages(text))))
            del text
            activity['fetched'] += 1
            break
    return {**activity, **counts(conn)}


def counts(conn: sqlite3.Connection) -> IndexCounts:
    sources = conn.execute('SELECT COUNT(*),COUNT(chars),COALESCE(SUM(chars),0) FROM source').fetchone()
    return dict(sources=sources[0], available=sources[1], source_chars=sources[2],
                chunks=conn.execute('SELECT COUNT(*) FROM chunk').fetchone()[0],
                embeddings=conn.execute('SELECT COUNT(*) FROM embedding').fetchone()[0],
                errors=dict(conn.execute('SELECT error,COUNT(*) FROM source WHERE error IS NOT NULL GROUP BY error')))
