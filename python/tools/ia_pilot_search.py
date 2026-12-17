from __future__ import annotations

import argparse
import heapq
import json
import re
import sqlite3
import statistics
import sys
import time
from collections import defaultdict
from contextlib import closing

from infrastructure.services.temario_index import select_context, tokenize
from tools.ia_pilot_ingest import CACHE, DB, NOTEBOOK, PROFILE, counts
from infrastructure.services.notebook_lexical import retrieve_lexical

MODEL_DIR = CACHE / 'model'
MODEL_FILE = MODEL_DIR / 'model_qint8_avx512_vnni.onnx'
TOKENIZER = MODEL_DIR / 'tokenizer.json'
MODEL_KEY = 'intfloat/multilingual-e5-small@614241f:qint8:mean-l2:384'
GUIDE = CACHE / 'guide.json'
EVIDENCE = CACHE / 'evidence.json'
BUDGET = 1800
CANDIDATES = 30
DIMENSIONS = 384

# Cada patrón describe una faceta de respuesta, no solo el nombre del tema.
QUESTIONS = {
    'bfs_dfs': ('¿Qué estructura de datos usa cada uno: BFS y DFS?', (
        r'(?:bfs|anchura|amplitud).{0,230}\b(?:cola|fifo)\b|\b(?:cola|fifo)\b.{0,130}(?:bfs|anchura|amplitud)',
        r'(?:dfs|profundidad).{0,230}\b(?:pila|lifo|recursi\w+)\b|\b(?:pila|lifo)\b.{0,130}(?:dfs|profundidad)',
    )),
    'bfs_parafrasis': ('¿Qué método examina primero los vecinos más cercanos y con qué estructura?', (
        r'(?:bfs|anchura|amplitud).{0,230}\b(?:cola|fifo)\b|\b(?:cola|fifo)\b.{0,130}(?:bfs|anchura|amplitud)',
    )),
    'supervisado': ('¿En qué se diferencian el aprendizaje supervisado y el no supervisado?', (
        r'(?<!no )supervisad[oa].{0,180}\b(?:datos|ejemplos)\s+(?:ya\s+)?etiquetad\w*',
        r'no supervisad[oa].{0,220}\b(?:sin etiquetas|no etiquetad\w*|sin etiquetar)\b',
    )),
    'supervisado_en': ('What kind of training examples need known expected outputs?', (
        r'(?<!no )supervisad[oa].{0,180}\b(?:datos|ejemplos)\s+(?:ya\s+)?etiquetad\w*',
    )),
    'astar': ('¿Cómo combina A* el costo recorrido y el estimado hasta la meta?', (
        r'\bf\s*\(\s*n\s*\)\s*=\s*g\s*\(\s*n\s*\)\s*\+\s*h\s*\(\s*n\s*\)',
        r'\bh\s*\(\s*n\s*\).{0,110}\b(?:estimad\w*|estima\w*|heuristic\w*)\b',
    )),
    'sobreajuste': ('¿Qué pasa si el modelo memoriza el entrenamiento pero falla con ejemplos nuevos?', (
        r'\b(?:sobreajuste|overfitting)\b.{0,290}\b(?:generaliz\w*|nuevos datos|datos nuevos|datos no vistos)\b',
    )),
    'refuerzo': ('¿Cómo aprende un agente a tomar decisiones mediante prueba y error?', (
        r'\bagente\b.{0,260}\brecompens\w*\b|\brecompens\w*\b.{0,200}\bagente\b',
    )),
    'clasificacion_regresion': ('¿Qué diferencia hay entre predecir una categoría y un valor numérico continuo?', (
        r'\bclasificacion\b.{0,160}\b(?:categori\w*|clase\w*)\b',
        r'\bregresion\b.{0,170}\b(?:continu[oa]s?|numeric[oa]s?)\b',
    )),
}


HOLDOUT = {
    'descenso': ('¿Para qué se usa el descenso por gradiente?', (
        r'\bdescenso\b.{0,80}\bgradiente\b.{0,250}\b(?:minimiz\w*|direccion opuesta)\b',
    )),
    'retropropagacion': ('¿Qué calcula la retropropagación para entrenar una red?', (
        r'\bretropropagacion\b.{0,260}\b(?:gradientes?|regla de la cadena|pesos)\b',
    )),
    'neurona': ('¿Cómo combina las entradas una neurona y por qué necesita una función de activación?', (
        r'\bneuron\w*\b.{0,160}\b(?:pesos|ponderad\w*)\b',
        r'\bfuncion de activacion\b.{0,250}\bno lineal\w*\b',
    )),
}


class E5:
    def __init__(self):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.np = np
        self.tokenizer = Tokenizer.from_file(str(TOKENIZER))
        self.tokenizer.enable_padding(pad_id=1, pad_token='<pad>')
        self.tokenizer.enable_truncation(max_length=512)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(MODEL_FILE), sess_options=options, providers=['CPUExecutionProvider'])

    def encode(self, texts: list[str], role: str):
        batch = self.tokenizer.encode_batch([f'{role}: {text}' for text in texts])
        ids = self.np.asarray([item.ids for item in batch], dtype=self.np.int64)
        masks = self.np.asarray([item.attention_mask for item in batch], dtype=self.np.int64)
        hidden, = self.session.run(['last_hidden_state'], {
            'input_ids': ids, 'attention_mask': masks, 'token_type_ids': self.np.zeros_like(ids),
        })
        pooled = self.np.einsum('btd,bt->bd', self.np.asarray(hidden), masks.astype('float32'))
        return (pooled / self.np.linalg.norm(pooled, axis=1, keepdims=True)).astype('<f4')


def index_vectors(conn: sqlite3.Connection, encoder: E5) -> int:
    total = 0
    cursor = 0
    while rows := conn.execute('''SELECT c.id,c.text FROM chunk c LEFT JOIN embedding e ON e.chunk_id=c.id
            WHERE c.id>? AND (e.model IS NULL OR e.model<>?) ORDER BY c.id LIMIT 8''', (cursor, MODEL_KEY)).fetchall():
        ids, texts = zip(*rows)
        vectors = encoder.encode(list(texts), 'passage')
        with conn:
            conn.executemany('INSERT OR REPLACE INTO embedding VALUES (?,?,?)',
                             ((key, MODEL_KEY, vector.tobytes()) for key, vector in zip(ids, vectors, strict=True)))
        cursor = ids[-1]
        total += len(ids)
    return total


def lexical(conn: sqlite3.Connection, query: str) -> list[int]:
    terms = list(dict.fromkeys(tokenize(query[:BUDGET])))[:32]
    if not terms:
        return []
    match = ' OR '.join(f'"{term}"' for term in terms)
    return [row[0] for row in conn.execute('''SELECT rowid FROM chunk_fts WHERE chunk_fts MATCH ?
            ORDER BY rank,rowid LIMIT ?''', (match, CANDIDATES))]


def dense(conn: sqlite3.Connection, encoder: E5, query: str) -> list[int]:
    vector = encoder.encode([query[:BUDGET]], 'query')[0]
    rows = conn.execute('SELECT chunk_id,vector FROM embedding WHERE model=? ORDER BY chunk_id', (MODEL_KEY,))

    def scored():
        while batch := rows.fetchmany(256):
            ids, blobs = zip(*batch)
            matrix = encoder.np.frombuffer(b''.join(blobs), dtype='<f4').reshape(-1, DIMENSIONS)
            similarities = encoder.np.einsum('ij,j->i', matrix, vector)
            yield from zip(similarities, ids, strict=True)

    return [key for _, key in heapq.nsmallest(CANDIDATES, scored(), key=lambda item: (-item[0], item[1]))]


def fuse(*rankings: list[int]) -> list[int]:
    scores = defaultdict(float)
    for ranking in rankings:
        for rank, key in enumerate(ranking, 1):
            scores[key] += 1 / (60 + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))


def retrieve_ranked(conn: sqlite3.Connection, query: str, encoder: E5 | None) -> list[tuple[int, str]]:
    keys = lexical(conn, query)
    if encoder is not None:
        keys = fuse(keys, dense(conn, encoder, query))
    if not keys:
        return []
    marks = ','.join('?' for _ in keys)
    texts = dict(conn.execute(f'SELECT id,text FROM chunk WHERE id IN ({marks})', keys))
    selected = []
    remaining = BUDGET
    for key in keys:
        text = texts[key]
        selected.append((key, text[:remaining]))
        remaining -= len(text) + 2
        if remaining <= 0:
            break
    return selected


def retrieve(conn: sqlite3.Connection, query: str, encoder: E5 | None) -> list[tuple[int, str]]:
    if encoder is None:
        return retrieve_lexical(conn, query, BUDGET)
    return retrieve_ranked(conn, query, encoder)


def matching(text: str, patterns: tuple[str, ...]) -> list[bool]:
    from unicodedata import category, normalize

    normalized = ''.join(c for c in normalize('NFD', text.casefold()) if category(c) != 'Mn')
    normalized = ' '.join(normalized.split())
    return [bool(re.search(pattern, normalized)) for pattern in patterns]


def mark_evidence(conn: sqlite3.Connection, questions: dict) -> dict:
    evidence = {key: [[] for _ in patterns] for key, (_, patterns) in questions.items()}
    for chunk_id, source_id, text in conn.execute('SELECT id,source_id,text FROM chunk ORDER BY id'):
        for key, (_, patterns) in questions.items():
            for index, hit in enumerate(matching(text, patterns)):
                if hit:
                    evidence[key][index].append([source_id, chunk_id])
    return evidence


def benchmark(conn: sqlite3.Connection, engine: str, repeats: int, holdout: bool) -> dict:
    import psutil

    process = psutil.Process()
    rss_before = process.memory_info().rss
    start = time.perf_counter()
    guide = json.loads(GUIDE.read_text(encoding='utf-8')) if engine == 'guide' else None
    encoder = E5() if engine == 'hybrid' else None
    startup_ms = 1000 * (time.perf_counter() - start)
    questions = HOLDOUT if holdout else QUESTIONS
    retriever = retrieve_ranked if engine == 'fts-baseline' else retrieve
    measured, times = {}, []
    first_ms = None
    for key, (query, patterns) in questions.items():
        for run in range(repeats + 1):
            start = time.perf_counter()
            context = [select_context(guide['text'], query, BUDGET)[:BUDGET]] if guide else [
                text for _, text in retriever(conn, query, encoder)
            ]
            duration = 1000 * (time.perf_counter() - start)
            if first_ms is None:
                first_ms = duration
            if run:
                times.append((key, duration))
        measured[key] = context
    memory = process.memory_info()
    evidence = mark_evidence(conn, questions)
    target = CACHE / 'fts-holdout.json' if holdout else EVIDENCE
    target.write_text(json.dumps(evidence), encoding='utf-8')
    scores = {}
    for key, (_, patterns) in questions.items():
        if all(evidence[key]):
            flags = [matching(text, patterns) for text in measured[key]]
            scores[key] = [any(passage[index] for passage in flags) for index in range(len(patterns))]
    if not scores:
        raise SystemExit('No hay preguntas con evidencia completa')
    if holdout and len(scores) != len(questions):
        raise SystemExit('El corpus no respalda todas las preguntas nuevas')
    eligible_times = [duration for key, duration in times if key in scores]
    return {
        'engine': engine, 'suite': 'holdout' if holdout else 'original',
        'evaluated': len(scores), 'excluded': sorted(set(questions) - scores.keys()),
        'full': sum(all(flags) for flags in scores.values()), 'facets': sum(sum(flags) for flags in scores.values()),
        'total_facets': sum(map(len, scores.values())), 'p50_ms': round(statistics.median(eligible_times), 3),
        'samples': len(eligible_times), 'startup_ms': round(startup_ms, 2), 'first_ms': round(first_ms or 0.0, 3),
        'rss_start_mib': round(rss_before / 2**20, 2), 'rss_end_mib': round(memory.rss / 2**20, 2),
        'peak_rss_mib': round(memory.peak_wset / 2**20, 2),
        'db_bytes': DB.stat().st_size, 'model_bytes': sum(p.stat().st_size for p in (MODEL_FILE, TOKENIZER)) if encoder else 0,
        'guide_sync_seconds': guide['sync_seconds'] if guide else None, 'guide_chars': len(guide['text']) if guide else None,
        'scores': scores,
    }


def forbid_network(event: str, _args: tuple) -> None:
    if (event.startswith('socket.') and event != 'socket.gethostname') or event in {'subprocess.Popen', 'os.system'}:
        raise RuntimeError(f'E/S de red o proceso externo prohibida: {event}')


def main() -> None:
    parser = argparse.ArgumentParser(description='Búsqueda local: piloto Inteligencia Artificial')
    subcommands = parser.add_subparsers(dest='command', required=True)
    subcommands.add_parser('guide', help='Sincronizar la guía usando el servicio de Auditext')
    subcommands.add_parser('index', help='Calcular vectores pendientes con ONNX local')
    bench = subcommands.add_parser('bench', help='Evaluar un motor sin acceso Python a red')
    bench.add_argument('engine', choices=('guide', 'fts-baseline', 'fts', 'hybrid'))
    bench.add_argument('--holdout', action='store_true', help='Evaluar solo las preguntas nuevas')
    bench.add_argument('--repeats', type=int, default=10)
    search = subcommands.add_parser('search', help='Mostrar solo IDs de los pasajes encontrados')
    search.add_argument('engine', choices=('fts', 'hybrid'))
    search.add_argument('question')
    args = parser.parse_args()
    started = time.perf_counter()
    if args.command == 'guide':
        from infrastructure.services.notebooklm_service import sync_study_context

        CACHE.mkdir(parents=True, exist_ok=True)
        text = sync_study_context(NOTEBOOK, profile=PROFILE)
        duration = round(time.perf_counter() - started, 3)
        GUIDE.write_text(json.dumps(dict(text=text, sync_seconds=duration)), encoding='utf-8')
        print(json.dumps(dict(chars=len(text), sync_seconds=duration)))
        return
    # ONNX consulta platform.system(); CPython 3.11 ejecuta «ver» una vez en Windows.
    import platform

    platform.system()
    sys.addaudithook(forbid_network)
    mode = 'rw' if args.command == 'index' else 'ro'
    with closing(sqlite3.connect(f'{DB.as_uri()}?mode={mode}', uri=True)) as conn:
        if getattr(args, 'engine', None) == 'hybrid' and conn.execute('''
            SELECT 1 FROM chunk c LEFT JOIN embedding e ON e.chunk_id=c.id
            WHERE e.model IS NULL OR e.model<>? LIMIT 1
        ''', (MODEL_KEY,)).fetchone():
            raise SystemExit('Índice vectorial incompleto: ejecutar index primero')
        if args.command == 'index':
            written = index_vectors(conn, E5())
            output = {**counts(conn), 'written': written, 'seconds': round(time.perf_counter() - started, 3)}
        elif args.command == 'bench':
            if args.repeats < 1:
                parser.error('--repeats debe ser mayor que cero')
            output = benchmark(conn, args.engine, args.repeats, args.holdout)
        else:
            encoder = E5() if args.engine == 'hybrid' else None
            output = {'chunk_ids': [key for key, _ in retrieve(conn, args.question, encoder)]}
    print(json.dumps(output))


if __name__ == '__main__':
    main()
