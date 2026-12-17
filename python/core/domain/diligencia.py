"""Valores puros del informe de diligencia de transcripción (sin I/O)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

CELL_KEYS = ("Tecnología", "Calle", "Número", "Localidad", "Provincia", "Latitud", "Longitud", "Azimuth", "Radio Cobertura")
BASE_KEYS = ("Dirección", "Origen", "Destino", "Inicio", "Fin")

OUTCOMES = {
    "negative": "INTENTO DE COMUNICACIÓN CON RESULTADOS NEGATIVOS. –",
    "irrelevant": "IRRELEVANTE PARA LA PRESENTE CAUSA. –",
    "transcribe": "TRASCRIBIR",
}


@dataclass(frozen=True)
class AudioMetadata:
    path: Path
    fields: dict[str, str]
    cell_present: bool

    @property
    def cell_message(self) -> str:
        return "" if self.cell_present else "NO POSEE DATOS DE CELDA"


@dataclass(frozen=True)
class ReportHeader:
    previous_report: str = ""
    produced_number: str = ""
    subscriber_number: str = ""
    subscriber_cd: str = ""
    date: str = ""
    previous_from: str = ""
    previous_to: str = ""
    previous_last_number: str = ""
    previous_elevated: str = ""


@dataclass
class Turn:
    start: float
    end: float
    speaker: str = "A"
    text: str = ""


@dataclass
class ReportEvent:
    filename: str
    fields: dict[str, str]
    sort_datetime: datetime | None = None
    duration_s: float = 0
    outcome: str = "negative"
    transcript: str = ""
    cell_present: bool = True
    turns: list[Turn] = field(default_factory=list)
    speaker_a: str = ""
    speaker_b: str = ""


@dataclass(frozen=True)
class DiligenceReport:
    header: ReportHeader
    events: list[ReportEvent] = field(default_factory=list)


@dataclass(frozen=True)
class Suggestion:
    outcome: str
    reason: str
    summary: str
    keywords: list[str]
    source: str


def parse_start(fields: dict[str, str]) -> datetime | None:
    try:
        return datetime.strptime(fields.get("Inicio", ""), "%d/%m/%Y %H:%M:%S")
    except ValueError:
        return None


def merge_turns(turns: list[Turn]) -> list[tuple[str, str]]:
    """Une turnos consecutivos del mismo hablante."""
    merged: list[tuple[str, str]] = []
    for turn in turns:
        text = turn.text.strip()
        if merged and merged[-1][0] == turn.speaker:
            merged[-1] = (turn.speaker, f"{merged[-1][1]} {text}".strip())
        else:
            merged.append((turn.speaker, text))
    return merged
