from datetime import datetime
from pathlib import Path

import pytest
from docx import Document

from core.domain.diligencia import DiligenceReport, ReportEvent, ReportHeader, Turn
from infrastructure.diligencia.parser import parse_filename_datetime, parse_sidecar, scan_audio_folder
from infrastructure.diligencia.report_docx import export_report


def _text(path):
    return "\n".join(p.text for p in Document(path).paragraphs)


def test_parser_reads_utf8_cp1252_and_missing_cell():
    utf8 = "Dirección: Entrante\nOrigen: 111\nInicio: 18/7/2026 17:48:50\nFin: 18/7/2026 17:49:20\nDATOS DE LA CELDA:\nCalle: José de San Martín\nNúmero: 4\n"
    result = parse_sidecar(utf8.encode("utf-8"), "B-11029-2026-07-18-174919-0256387.wav")
    assert result.fields["Calle"] == "José de San Martín"
    assert result.fields["Origen"] == "111"
    assert result.fields["Tecnología"] == ""
    assert result.cell_present
    legacy = "Dirección: Saliente\r\nOrigen: 222\r\nInicio: 18/7/2026 17:51:25\r\nFin: 18/7/2026 17:51:42\r\n"
    missing = parse_sidecar(legacy.encode("cp1252"), "B-11029-2026-07-18-175142-0256396.wav")
    assert missing.fields["Dirección"] == "Saliente"
    assert not missing.cell_present
    assert missing.cell_message == "NO POSEE DATOS DE CELDA"


def test_filename_datetime_uses_embedded_local_timestamp():
    assert parse_filename_datetime("B-11029-2026-07-18-174919-0256387.wav") == datetime(2026, 7, 18, 17, 49, 19)


def test_scan_audio_folder_orders_by_start_and_tolerates_missing_sidecar(tmp_path: Path):
    (tmp_path / "B-1-2026-07-18-180000-1.wav").touch()
    (tmp_path / "B-2-2026-07-18-170000-2.mp3").touch()
    (tmp_path / "otro.wav").touch()
    names = [item.path.name for item in scan_audio_folder(tmp_path)]
    assert names == ["B-2-2026-07-18-170000-2.mp3", "B-1-2026-07-18-180000-1.wav"]


def test_report_formats_all_event_outcomes_and_paper_settings(tmp_path: Path):
    fields = {key: "valor" for key in ("Dirección", "Origen", "Destino", "Inicio", "Fin", "Tecnología", "Calle", "Número", "Localidad", "Provincia", "Latitud", "Longitud", "Azimuth", "Radio Cobertura")}
    events = [
        ReportEvent("B-1", fields, datetime(2026, 7, 18, 17, 0), 15, "negative"),
        ReportEvent("B-2", fields, datetime(2026, 7, 18, 17, 1), 25, "irrelevant"),
        ReportEvent("B-3", fields, datetime(2026, 7, 18, 17, 2), 25, "transcribe", transcript="A: Hola\nB: Adiós"),
    ]
    path = tmp_path / "report.docx"
    export_report(DiligenceReport(ReportHeader("01-06 al 15-06", "19", "123", "456", "20-06-2026"), events), path)
    document = Document(path)
    texts = [p.text for p in document.paragraphs]
    assert texts[0] == "DILIGENCIA DE TRANSCRIPCIÓN"
    assert "INTENTO DE COMUNICACIÓN CON RESULTADOS NEGATIVOS. –" in texts
    assert "IRRELEVANTE PARA LA PRESENTE CAUSA. –" in texts
    assert texts.index("TRASCRIBIR") < texts.index("A: Hola") < texts.index("B: Adiós")
    assert texts[-1] == "FIN DE LOS PRODUCIDOS"
    assert document.sections[0].page_width.cm == pytest.approx(21, abs=0.01)
    assert document.sections[0].page_height.cm == pytest.approx(29.7, abs=0.01)
    assert document.sections[0].top_margin.cm == pytest.approx(2.5, abs=0.01)
    assert all(run.font.name == "Arial" and run.font.size.pt == 12 for para in document.paragraphs for run in para.runs if run.text)


def test_invalid_outcome_is_rejected(tmp_path: Path):
    with pytest.raises(ValueError):
        export_report(DiligenceReport(ReportHeader(), [ReportEvent("B-1", {}, outcome="review")]), tmp_path / "x.docx")


def test_docx_merges_consecutive_turns_and_writes_speaker_names(tmp_path):
    target = export_report(DiligenceReport(ReportHeader(), [ReportEvent(
        "sample", {}, outcome="transcribe", speaker_a="Ana", speaker_b="Luis",
        turns=[Turn(0, 1, "A", "Hola"), Turn(1, 2, "A", "¿qué tal?"), Turn(2, 3, "B", "Bien")],
    )]), tmp_path / "out.docx")
    text = _text(target)
    assert "A: Ana" in text and "B: Luis" in text
    assert "A: Hola ¿qué tal?" in text and "B: Bien" in text
    assert text.count("A: Hola") == 1


def test_header_full_previous_report_only_and_empty(tmp_path):
    full = ReportHeader(previous_from="1", previous_to="2", previous_last_number="3", previous_elevated="4")
    cases = ((full, "Informe anterior del 1 al 2"), (ReportHeader(previous_report="Texto previo"), "Texto previo"), (ReportHeader(), None))
    for i, (header, expected) in enumerate(cases):
        text = _text(export_report(DiligenceReport(header), tmp_path / f"{i}.docx"))
        assert (expected in text) if expected else "Informe anterior" not in text


def test_transcript_without_turns_remains_compatible(tmp_path):
    event = ReportEvent("sample", {}, outcome="transcribe", transcript="A: legado")
    assert "A: legado" in _text(export_report(DiligenceReport(ReportHeader(), [event]), tmp_path / "legacy.docx"))
