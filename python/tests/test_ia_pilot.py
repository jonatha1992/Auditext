import sqlite3
from contextlib import closing
from types import SimpleNamespace

import numpy as np
import pytest

from tools import ia_pilot_ingest as ingest
from tools import ia_pilot_search as search

A = '00000000-0000-0000-0000-000000000001'
B = '00000000-0000-0000-0000-000000000002'


def test_ingest_reuses_chunks_and_removes_stale_fts_and_vectors():
    catalog = [{'id': A}, {'id': B}]
    texts = {A: 'Búsqueda en anchura con una cola', B: 'Apuntes de geometría'}
    calls = []

    def fetch(action, key):
        if action == 'list':
            assert key == ingest.NOTEBOOK
            return catalog
        calls.append(key)
        return {'content': texts[key]}

    with closing(sqlite3.connect(':memory:')) as db:
        assert ingest.ingest(db, fetch, lambda _: None)['fetched'] == 2
        first_id, = search.lexical(db, 'búsqueda OR "anchura"')
        with db:
            db.execute('INSERT INTO embedding VALUES (?,?,?)', (first_id, search.MODEL_KEY, b'test'))
        calls.clear()
        assert ingest.ingest(db, fetch)['reused'] == 2
        assert calls == []
        assert ingest.ingest(db, fetch, lambda _: None, refresh=True)['embeddings'] == 1
        assert search.lexical(db, 'anchura') == [first_id]
        catalog[:] = [{'id': A, 'status': 'updated'}]
        texts[A] = 'Recorrido en profundidad con pila'
        result = ingest.ingest(db, fetch, lambda _: None)
        assert (result['sources'], result['chunks'], result['embeddings']) == (1, 1, 0)
        assert search.lexical(db, 'geometria anchura') == []
        new_id, = search.lexical(db, 'profundidad')
        assert new_id != first_id


def test_ingest_retries_transient_failure_and_retains_previous_content():
    outcome = iter([
        ingest.SourceError('exit 1: 503', retryable=True), {'content': 'datos etiquetados'},
        ingest.SourceError('exit 1: 403'),
    ])
    pauses = []

    def fetch(action, key):
        if action == 'list':
            return [{'id': A}]
        value = next(outcome)
        if isinstance(value, Exception):
            raise value
        return value

    with closing(sqlite3.connect(':memory:')) as db:
        assert ingest.ingest(db, fetch, pauses.append)['available'] == 1
        result = ingest.ingest(db, fetch, pauses.append, refresh=True)
        assert pauses == [0.0, 1.5, 0.0]
        assert (result['failed'], result['retained'], result['errors']) == (1, 1, {'exit 1: 403': 1})
        assert db.execute('SELECT attempts FROM source').fetchone() == (3,)
        assert len(search.lexical(db, 'etiquetados')) == 1


def test_nlm_sends_pinned_profile_and_rejects_unscoped_catalog(monkeypatch):
    def run(command, **kwargs):
        assert command == [str(ingest.NLM), 'source', 'list', ingest.NOTEBOOK, '--json', '--profile', 'default']
        assert kwargs['env']['NLM_PROFILE'] == 'default'
        return SimpleNamespace(returncode=0, stdout='[]')

    monkeypatch.setattr(ingest.subprocess, 'run', run)
    assert ingest.nlm_json('list', ingest.NOTEBOOK) == []
    with pytest.raises(ValueError, match='fuera del piloto'):
        ingest.nlm_json('list', A)


def test_long_source_chunking_keeps_order_and_tail():
    words = [f'dato{i:04d}' for i in range(420)]
    chunks = list(ingest.passages(' '.join(words)))
    assert all(0 < len(chunk) <= 900 for chunk in chunks)
    assert list(dict.fromkeys(' '.join(chunks).split())) == words
    assert len(' '.join(chunks).split()) > len(words)
    assert ''.join(ingest.passages('x' * 2200)) == 'x' * 2200


def test_hybrid_ranks_semantic_hits_and_respects_context_budget():
    class FixedEncoder(search.E5):
        def __init__(self):
            self.np = np

        def encode(self, texts, role):
            assert texts == ['conjunto desconocido'] and role == 'query'
            return np.eye(1, search.DIMENSIONS, dtype='<f4')

    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript(ingest.SCHEMA)
        db.execute("INSERT INTO source VALUES (?, '{}', 'ok', 1, NULL, 2700)", (A,))
        for idx, similarity in enumerate((0.2, 0.7, 0.4), 1):
            db.execute('INSERT INTO chunk VALUES (?,?,?,?)', (idx, A, idx, 'x' * 900))
            vector = np.zeros(search.DIMENSIONS, dtype='<f4')
            vector[0] = similarity
            db.execute('INSERT INTO embedding VALUES (?,?,?)', (idx, search.MODEL_KEY, vector.tobytes()))
        assert search.retrieve(db, 'conjunto desconocido', None) == []
        results = search.retrieve(db, 'conjunto desconocido', FixedEncoder())
        assert [chunk for chunk, _ in results] == [2, 3]
        assert len('\n\n'.join(text for _, text in results)) == search.BUDGET
        assert search.fuse([3, 1], [2, 1]) == [1, 2, 3]


def test_evidence_does_not_count_a_bare_topic_mention():
    _, patterns = search.QUESTIONS['bfs_dfs']
    assert search.matching('BFS y DFS', patterns) == [False, False]
    assert search.matching('BFS usa una cola. DFS usa una pila.', patterns) == [True, True]
    with pytest.raises(RuntimeError, match='socket.connect'):
        search.forbid_network('socket.connect', ())


def test_lexical_conjunction_contrast_diversity_and_budget():
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript(ingest.SCHEMA)
        for source_id in (A, B, '33333333-3333-3333-3333-333333333333'):
            db.execute("INSERT INTO source VALUES (?, '{}', 'ok', 1, NULL, 1000)", (source_id,))
        rows = [
            (1, A, 1, 'alfa ' * 10 + 'texto generico de relleno'),
            (2, A, 2, 'alfa y beta combinados en el mismo pasaje'),
            (3, A, 3, 'aprendizaje supervisado usa etiquetas conocidas'),
            (4, A, 4, 'aprendizaje supervisado repite la misma fuente'),
            (5, B, 1, 'aprendizaje no supervisado agrupa datos sin etiquetas'),
            (6, '33333333-3333-3333-3333-333333333333', 1, 'x' * 500 + ' clasificación y regresión ' + 'y' * 500),
        ]
        db.executemany('INSERT INTO chunk VALUES (?,?,?,?)', rows)

        conj = search.retrieve(db, 'comparar alfa y beta', None)
        assert conj[0][0] == 2

        contrast = search.retrieve(db, 'diferencia entre aprendizaje supervisado y no supervisado', None)
        contrast_ids = [key for key, _ in contrast[:2]]
        assert contrast_ids == [3, 5]

        windowed = search.retrieve(db, 'clasificacion regresion', None)
        assert len(windowed) == 1 and 'clasificación' in windowed[0][1]
        assert len('\n\n'.join(text for _, text in windowed)) <= search.BUDGET

        prefix_fallback = search.retrieve(db, 'agrupamientos', None)
        assert prefix_fallback == []
        inflected = search.retrieve(db, 'etiqueta', None)
        assert any(key in (3, 5) for key, _ in inflected)
