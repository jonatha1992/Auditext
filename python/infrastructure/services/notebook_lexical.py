"""Búsqueda léxica y armado de fragmentos sobre el índice FTS5 de materias."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import defaultdict
from collections.abc import Sequence

from infrastructure.services.temario_index import tokenize


CANDIDATES = 30
_NEGATIONS = {'no', 'not', 'non'}
_FLEXION = re.compile(r'(?:[oa]s?|es|s)$')
_MAX_SLOTS = 3
_MIN_SLOT = 240


def ranked_ids(conn: sqlite3.Connection, match: str, limit: int = CANDIDATES) -> list[int]:
    return [key for key, in conn.execute('''SELECT rowid FROM chunk_fts WHERE chunk_fts MATCH ?
        ORDER BY rank,rowid LIMIT ?''', (match, limit))]


def _doc_freq(conn: sqlite3.Connection, term: str) -> int:
    row = conn.execute('SELECT count(*) FROM chunk_fts WHERE chunk_fts MATCH ?', (f'"{term}"',)).fetchone()
    return int(row[0]) if row else 0


def _rare_conjunction(conn: sqlite3.Connection, terms: list[str]) -> list[int]:
    present = [(df, term) for term in terms if (df := _doc_freq(conn, term)) > 0]
    if len(present) < 2:
        return []
    present.sort(key=lambda item: (item[0], -len(item[1])))
    rarest = [term for _, term in present[:4]]
    for index, left in enumerate(rarest):
        for right in rarest[index + 1:]:
            hits = ranked_ids(conn, f'"{left}" AND "{right}"', 6)
            if hits:
                return hits
    return []


def _contrast_pairs(conn: sqlite3.Connection, query: str) -> list[int]:
    words = re.findall(r'[^\W_]+', query)
    normalized = [(tokenize(word) or [''])[0] for word in words]
    keys: list[int] = []
    # Una comparación puede omitir el sustantivo en «X Y y el no Y»; las stopwords eliminan el negador.
    for index, term in enumerate(normalized[1:], 1):
        modifier = words[index - 1].lower()
        if modifier not in _NEGATIONS or not term:
            continue
        positive = next((i for i, token in enumerate(normalized) if token == term
                         and (i == 0 or words[i - 1].lower() not in _NEGATIONS)), None)
        if positive is None:
            continue
        negated = f'"{modifier} {term}"'
        pos_hits = ranked_ids(conn, f'"{term}" NOT {negated}', 3)
        head = normalized[positive - 1] if positive else ''
        contextual = ranked_ids(conn, f'"{head} {modifier} {term}"', 3) if head else []
        neg_hits = contextual or ranked_ids(conn, negated, 3)
        for pair in zip(pos_hits, neg_hits):
            keys.extend(pair)
        keys.extend(pos_hits[len(neg_hits):])
        keys.extend(neg_hits[len(pos_hits):])
        break
    return keys


def _diversify_by_source(keys: list[int], rows: dict[int, tuple[str, str]]) -> list[int]:
    buckets: dict[str, list[int]] = defaultdict(list)
    order: list[str] = []
    for key in keys:
        source = rows[key][0]
        if source not in buckets:
            order.append(source)
        buckets[source].append(key)
    diversified: list[int] = []
    level = 0
    while len(diversified) < len(keys):
        for source in order:
            items = buckets[source]
            if level < len(items):
                diversified.append(items[level])
        level += 1
    return diversified


def _excerpt(text: str, terms: Sequence[str], limit: int) -> str:
    if len(text) <= limit:
        return text
    # Conserva exactamente la longitud del texto para que los desplazamientos coincidan 1:1.
    folded = ''.join(unicodedata.normalize('NFD', ch)[0] for ch in text.lower())
    positions = [pos for term in terms if (pos := folded.find(term)) >= 0]
    if not positions:
        return text[:limit]
    center = (min(positions) + max(positions)) // 2
    start = max(0, min(center - limit // 2, len(text) - limit))
    return text[start:start + limit]


def pack_context(
    conn: sqlite3.Connection, keys: list[int], budget: int, terms: Sequence[str] = ()
) -> list[tuple[int, str]]:
    if not keys or budget <= 0:
        return []
    marks = ','.join('?' for _ in keys)
    rows = {key: (source, text) for key, source, text in conn.execute(
        f'SELECT id,source_id,text FROM chunk WHERE id IN ({marks})', keys
    )}
    ordered = _diversify_by_source([key for key in keys if key in rows], rows)
    slot_limit = (budget - 2 * (_MAX_SLOTS - 1)) // _MAX_SLOTS if budget >= _MIN_SLOT * _MAX_SLOTS else budget
    selected: list[tuple[int, str]] = []
    seen_texts: set[str] = set()
    remaining = budget
    for key in ordered:
        _, text = rows[key]
        if text in seen_texts:
            continue
        seen_texts.add(text)
        piece = _excerpt(text, terms, min(remaining, slot_limit))
        selected.append((key, piece))
        remaining -= len(piece) + 2
        if remaining <= 0:
            break
    return selected


def retrieve_lexical(conn: sqlite3.Connection, query: str, budget: int) -> list[tuple[int, str]]:
    if budget <= 0:
        return []
    query = query[:budget]
    terms = list(dict.fromkeys(tokenize(query)))[:32]
    if not terms:
        return []
    keys = [
        *_contrast_pairs(conn, query),
        *_rare_conjunction(conn, terms),
        *ranked_ids(conn, ' OR '.join(f'"{term}"' for term in terms)),
    ]
    if not keys:
        # El prefijo morfológico es último recurso para no degradar coincidencias exactas.
        prefixes = dict.fromkeys(_FLEXION.sub('', term) for term in terms if len(term) >= 5)
        clauses = [f'"{prefix}"*' for prefix in prefixes if len(prefix) >= 4]
        if clauses:
            keys = ranked_ids(conn, ' OR '.join(clauses))
    return pack_context(conn, list(dict.fromkeys(keys))[:CANDIDATES], budget, terms)
