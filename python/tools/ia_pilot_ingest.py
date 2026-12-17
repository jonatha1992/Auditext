from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

from infrastructure.services.notebook_ingest import SCHEMA as SCHEMA, counts as counts, passages as passages
from infrastructure.services.notebook_ingest import ingest as ingest_sources
from infrastructure.services.notebooklm_sources import SourceError, nlm_json as fetch_json, subprocess as subprocess

from core.paths import data_root

ROOT = data_root()
CACHE = ROOT / '.cache' / 'ia-pilot'
DB = CACHE / 'pilot.sqlite3'
NOTEBOOK = '03801fa9-e1e9-4d82-9737-8bf7f6f4f23f'
PROFILE = 'default'
NLM = ROOT / '.venv' / 'Scripts' / 'nlm.exe'


def nlm_json(action: str, identifier: str, *, notebook=NOTEBOOK, profile=PROFILE) -> object:
    return fetch_json(action, identifier, notebook=notebook, profile=profile, executable=NLM)


def ingest(conn: sqlite3.Connection, fetch=nlm_json, pause=time.sleep, *, refresh=False,
           notebook=NOTEBOOK):
    return ingest_sources(conn, fetch, pause, refresh=refresh, notebook=notebook)


def main() -> None:
    parser = argparse.ArgumentParser(description='Ingesta local: piloto Inteligencia Artificial')
    parser.add_argument('--refresh', action='store_true', help='Descargar de nuevo aun si coinciden los metadatos')
    args = parser.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    with closing(sqlite3.connect(DB)) as conn:
        conn.execute('PRAGMA foreign_keys=ON')
        try:
            result = ingest(conn, refresh=args.refresh)
        except SourceError as exc:
            sys.exit(f'NotebookLM: {exc}')
    print(json.dumps({**result, 'seconds': round(time.perf_counter() - started, 3)}))


if __name__ == '__main__':
    main()
