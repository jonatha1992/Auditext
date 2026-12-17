from __future__ import annotations

import argparse
import json
import sqlite3
import time
from contextlib import closing
from functools import partial

from infrastructure.services.resolver_material import DEFAULT_PROFILE, IA_ID, index_path
from tools.ia_pilot_ingest import DB, SCHEMA, SourceError, counts, ingest, nlm_json


def import_pilot(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.execute('ATTACH DATABASE ? AS pilot', (DB.resolve().as_uri() + '?mode=ro',))
    with conn:
        if conn.execute('SELECT 1 FROM source LIMIT 1').fetchone():
            raise SourceError('El índice de destino ya tiene datos; usá la sincronización incremental')
        conn.execute('''INSERT INTO source(id,metadata,state,attempts,error,chars)
                        SELECT id,metadata,state,attempts,error,chars FROM pilot.source''')
        conn.execute('''INSERT INTO chunk(id,source_id,ordinal,text)
                        SELECT id,source_id,ordinal,text FROM pilot.chunk''')


def main() -> None:
    parser = argparse.ArgumentParser(description='Preparar un índice FTS5 privado para Resolver')
    parser.add_argument('notebook', help='UUID exacto del cuaderno')
    parser.add_argument('--profile', default=DEFAULT_PROFILE)
    strategy = parser.add_mutually_exclusive_group()
    strategy.add_argument('--import-pilot', action='store_true', help='Sembrar IA desde el piloto sin red ni vectores')
    strategy.add_argument('--refresh', action='store_true', help='Volver a leer incluso si los metadatos no cambiaron')
    args = parser.parse_args()
    path = index_path(args.profile, args.notebook)
    if path is None:
        parser.error('Perfil o identificador inválido')
    if args.import_pilot and (args.profile, args.notebook) != (DEFAULT_PROFILE, IA_ID):
        parser.error('El piloto solo pertenece a Inteligencia Artificial del perfil default')
    path.parent.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=rwc', uri=True)) as conn:
            if args.import_pilot:
                import_pilot(conn)
                result = counts(conn)
            else:
                fetch = partial(nlm_json, notebook=args.notebook, profile=args.profile)
                result = ingest(conn, fetch, refresh=args.refresh, notebook=args.notebook)
    except (SourceError, sqlite3.Error) as exc:
        parser.exit(1, f'No se pudo preparar el índice: {type(exc).__name__}\n')
    print(json.dumps({**result, 'seconds': round(time.perf_counter() - start, 3)}))


if __name__ == '__main__':
    main()
