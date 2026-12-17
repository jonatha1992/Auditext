"""Lectura de los TXT acompañantes (sidecars) de los audios B-*."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from core.domain.diligencia import BASE_KEYS, CELL_KEYS, AudioMetadata, parse_start


def parse_sidecar(content: bytes | str, audio_path: str | Path) -> AudioMetadata:
    if isinstance(content, bytes):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1252")
    else:
        text = content
    values = {key: "" for key in (*BASE_KEYS, *CELL_KEYS)}
    cell_present = False
    in_cell = False
    for line in text.splitlines():
        line = line.strip()
        if line.rstrip(":").strip().casefold() == "datos de la celda":
            in_cell = True
            cell_present = True
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        if key in values and (key in CELL_KEYS) == in_cell:
            values[key] = value.strip()
    return AudioMetadata(Path(audio_path), values, cell_present)


_FILENAME_TIME = re.compile(r"^B-.+-(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})(\d{2})-[^.]+$", re.IGNORECASE)


def parse_filename_datetime(filename: str | Path) -> datetime | None:
    match = _FILENAME_TIME.match(Path(filename).stem)
    if match is None:
        return None
    year, month, day, hour, minute, second = map(int, match.groups())
    return datetime(year, month, day, hour, minute, second)


def load_audio_metadata(audio_path: str | Path) -> AudioMetadata:
    audio = Path(audio_path)
    sidecar = audio.with_suffix(".txt")
    return parse_sidecar(sidecar.read_bytes() if sidecar.is_file() else b"", audio)


def scan_audio_folder(folder: str | Path) -> list[AudioMetadata]:
    root = Path(folder)
    audio_files = [*root.glob("B-*.wav"), *root.glob("B-*.mp3")]
    return sorted(
        (load_audio_metadata(path) for path in audio_files),
        key=lambda item: (parse_start(item.fields) or parse_filename_datetime(item.path) or datetime.min, item.path.name.casefold()),
    )
