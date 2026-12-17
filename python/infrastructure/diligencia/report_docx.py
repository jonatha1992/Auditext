"""Exportación del informe de diligencia a Word (A4, Arial 12)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

from core.domain.diligencia import BASE_KEYS, CELL_KEYS, OUTCOMES, DiligenceReport, ReportEvent, merge_turns, parse_start


def _format_document(document) -> None:
    for section in document.sections:
        section.page_width = Cm(21)
        section.page_height = Cm(29.7)
        section.top_margin = Cm(2.5)
        section.bottom_margin = Cm(2.5)
        section.left_margin = Cm(3)
        section.right_margin = Cm(3)
    normal = document.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(12)


def _line(document, text: str = "", bold: bool = False, center: bool = False) -> None:
    paragraph = document.add_paragraph()
    if center:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run(text)
    run.bold = bold
    run.font.name = "Arial"
    run.font.size = Pt(12)


def _event(document, event: ReportEvent) -> None:
    _line(document, f"EVENTO DE AUDIO: {event.filename}", bold=True)
    for key in BASE_KEYS:
        _line(document, f"{key}: {event.fields.get(key, '')}")
    _line(document, "DATOS DE LA CELDA:")
    if not event.cell_present:
        _line(document, "NO POSEE DATOS DE CELDA")
    else:
        for key in CELL_KEYS:
            _line(document, f"{key}: {event.fields.get(key, '')}")
    if event.outcome not in OUTCOMES:
        raise ValueError(f"Clasificación de evento inválida: {event.outcome}")
    _line(document, OUTCOMES[event.outcome], bold=True)
    if event.outcome != "transcribe":
        return
    if event.speaker_a:
        _line(document, f"A: {event.speaker_a}")
    if event.speaker_b:
        _line(document, f"B: {event.speaker_b}")
    if event.turns:
        for speaker, text in merge_turns(event.turns):
            _line(document, f"{speaker}: {text}")
    elif event.transcript.strip():
        for item in event.transcript.splitlines():
            _line(document, item)


def export_report(report: DiligenceReport, destination: str | Path) -> Path:
    document = Document()
    _format_document(document)
    _line(document, "DILIGENCIA DE TRANSCRIPCIÓN", center=True)
    header = report.header
    if all((header.previous_from, header.previous_to, header.previous_last_number, header.previous_elevated)):
        _line(document, f"Informe anterior del {header.previous_from} al {header.previous_to}, siendo el último producido el N° {header.previous_last_number}. El informe fue elevado el {header.previous_elevated}.")
    elif header.previous_report:
        _line(document, header.previous_report)
    _line(document)
    _line(document, f"PRODUCIDO N° {header.produced_number}", bold=True)
    _line(document, f"N° ABONADO: {header.subscriber_number}", bold=True)
    _line(document)
    _line(document, f"CD ABONADO: {header.subscriber_cd}", bold=True)
    _line(document, f"FECHA: {header.date}", bold=True)
    for event in sorted(report.events, key=lambda item: (item.sort_datetime or parse_start(item.fields) or datetime.min, item.filename.casefold())):
        _event(document, event)
        _line(document)
    _line(document, "FIN DE LOS PRODUCIDOS", bold=True)
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    document.save(target)
    return target
