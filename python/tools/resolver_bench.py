from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from contextlib import closing

from infrastructure.services.notebook_lexical import retrieve_lexical
from infrastructure.services.resolver_material import DEFAULT_PROFILE, IA_ID, NUMERICAL_ID, PROJECTS_ID, index_path, open_index
from tools.ia_pilot_search import BUDGET, QUESTIONS, forbid_network, mark_evidence, matching, retrieve_ranked

CASES = {
    IA_ID: QUESTIONS,
    NUMERICAL_ID: {
        'biseccion': ('¿Cómo usa el cambio de signo el método de bisección para hallar una raíz?', (
            r'(?:biseccion|bisecar).{0,420}(?:signos? (?:opuestos|contrarios)|cambio de signo|f\s*\(a\)\s*(?:\*|·|×)?\s*f\s*\(b\)\s*<\s*0)',
        )),
        'newton': ('¿Cómo usa la recta tangente Newton-Raphson para aproximar una raíz?', (
            r'(?:newton.{0,500}(?:recta )?tangente|tangente.{0,500}newton)',
        )),
        'trapecio': ('¿Cómo aproxima una integral la regla del trapecio?', (
            r'(?:trapecio.{0,360}(?:area|integral|segmento|recta)|(?:area|integral).{0,240}trapecio)',
        )),
    },
    PROJECTS_ID: {
        'edt': ('¿En qué consiste la estructura de desglose del trabajo (EDT) y qué descompone?', (
            r'(?:edt|wbs|desglose del trabajo).{0,360}(?:descomposicion|descompone|paquetes de trabajo)',
        )),
        'ruta_critica': ('¿Cómo determina la ruta crítica la duración mínima de un proyecto?', (
            r'(?:ruta|camino) critic[ao].{0,500}(?:duracion (?:minima|total)|(?:camino|trayecto) mas largo|holgura cero)',
        )),
    },
}


def main() -> None:
    parser = argparse.ArgumentParser(description='Medir FTS de Resolver sin red; solo métricas y referencias de evidencia')
    parser.add_argument('notebook', choices=CASES)
    parser.add_argument('engine', choices=('baseline', 'fts'))
    args = parser.parse_args()
    path = index_path(DEFAULT_PROFILE, args.notebook)
    if path is None or not path.is_file():
        parser.error('Índice local inexistente')
    import psutil

    process = psutil.Process()
    sys.addaudithook(forbid_network)
    cases = CASES[args.notebook]
    scores, evidence, times = {}, {}, {}
    first_ms = None
    for key, (query, patterns) in cases.items():
        for iteration in range(11):
            start = time.perf_counter()
            with closing(open_index(path)) as conn, conn:
                conn.execute('BEGIN')
                rows = retrieve_ranked(conn, query, None) if args.engine == 'baseline' else retrieve_lexical(conn, query, BUDGET)
            elapsed_ms = (time.perf_counter() - start) * 1000
            if first_ms is None:
                first_ms = elapsed_ms
            if iteration:
                times.setdefault(key, []).append(elapsed_ms)
        scores[key] = [any(matching(text, patterns)[i] for _, text in rows) for i in range(len(patterns))]
        evidence[key] = [[rowid for rowid, text in rows if matching(text, patterns)[i]] for i in range(len(patterns))]
    rss = process.memory_info()
    with closing(open_index(path)) as conn:
        supported = mark_evidence(conn, cases)
    eligible = {key: scores[key] for key in cases if all(supported[key])}
    if not eligible or (args.notebook != IA_ID and eligible.keys() != cases.keys()):
        parser.exit(1, 'Una o más preguntas nuevas no tienen respaldo en el corpus\n')
    print(json.dumps({
        'notebook': args.notebook, 'engine': args.engine, 'full': sum(map(all, eligible.values())),
        'evaluated': len(eligible), 'excluded': sorted(cases.keys() - eligible.keys()),
        'facets': sum(map(sum, eligible.values())), 'total_facets': sum(map(len, eligible.values())),
        'p50_ms': round(statistics.median(ms for key in eligible for ms in times[key]), 3),
        'first_ms': round(first_ms, 3), 'peak_rss_mib': round(rss.peak_wset / 2**20, 2),
        'db_bytes': path.stat().st_size, 'hits': {key: evidence[key] for key in eligible},
        'references': {key: [refs[:3] for refs in supported[key]] for key in eligible},
    }))


if __name__ == '__main__':
    main()
