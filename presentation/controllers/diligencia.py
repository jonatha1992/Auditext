"""Orquestación sin widgets del modo Diligencia: transcripción por lote, turnos y exportación."""

from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path
from typing import Callable, Protocol

from core.domain.diligencia import DiligenceReport, ReportEvent, ReportHeader, Turn, merge_turns
from infrastructure.diligencia.parser import load_audio_metadata
from infrastructure.diligencia.report_docx import export_report

SegmentTranscriber = Callable[..., list[tuple[float, float, str]]]


class SegmentService(Protocol):
    def transcribe_file_segments(self, file_path: str, language: str | None, translate: bool,
                                 progress_cb: Callable[[float], None] | None = None,
                                 should_continue: Callable[[], bool] | None = None) -> list[tuple[float, float, str]]: ...


def clean_telephone_audio(path: str | Path) -> Path:
    """Decodifica, aplica la limpieza telefónica y deja un WAV temporal (el llamador lo borra)."""
    import numpy as np
    from faster_whisper import decode_audio

    from infrastructure.audio.segment_playback import write_wav
    from infrastructure.audio.telephone_preprocess import preprocess_telephone

    samples = decode_audio(str(path), sampling_rate=16000)
    cleaned = preprocess_telephone(np.asarray(samples, dtype=np.float32), sr=16000)
    handle, name = tempfile.mkstemp(prefix="auditext-clean-", suffix=".wav")
    os.close(handle)
    write_wav(name, cleaned)
    return Path(name)


class DiligenciaController:
    def __init__(self, service_for_model: Callable[[str], SegmentService],
                 audio_cleaner: Callable[[str | Path], Path] | None = clean_telephone_audio) -> None:
        self._service_for_model = service_for_model
        self._audio_cleaner = audio_cleaner

    def transcribe_report_events(self, audio_paths: list[str | Path], language: str, model: str,
                                 on_progress: Callable[[int, int, float], None] | None = None,
                                 cancel_event: threading.Event | None = None,
                                 models_by_path: dict[str, str] | None = None,
                                 clean_audio: bool = True) -> list[ReportEvent]:
        events: list[ReportEvent] = []
        total = len(audio_paths)
        cancelled = (lambda: cancel_event is not None and cancel_event.is_set())
        for index, path in enumerate(audio_paths, start=1):
            if cancelled():
                break
            metadata = load_audio_metadata(path)
            service = self._service_for_model((models_by_path or {}).get(str(path), model))
            source, temp = Path(path), None
            if clean_audio and self._audio_cleaner is not None:
                temp = source = self._audio_cleaner(path)
            try:
                segments = service.transcribe_file_segments(
                    str(source), None if language == "auto" else language, False,
                    progress_cb=(lambda value, current=index: on_progress(current, total, value)) if on_progress else None,
                    should_continue=lambda: not cancelled())
            finally:
                if temp is not None:
                    temp.unlink(missing_ok=True)
            turns = [Turn(start, end, "A", text.strip()) for start, end, text in segments]
            transcript = "\n".join(f"A: {turn.text}" for turn in turns if turn.text)
            duration = max((end for _, end, _ in segments), default=0.0)
            events.append(ReportEvent(metadata.path.stem, metadata.fields, duration_s=duration,
                                      outcome="transcribe", transcript=transcript, turns=turns,
                                      cell_present=metadata.cell_present))
        return events

    @staticmethod
    def toggle_speaker(event: ReportEvent, index: int) -> None:
        turn = event.turns[index]
        if turn.speaker not in {"A", "B"}:
            raise ValueError(f"Hablante inválido: {turn.speaker}")
        turn.speaker = "B" if turn.speaker == "A" else "A"

    @staticmethod
    def set_speaker_names(event: ReportEvent, a: str, b: str) -> None:
        event.speaker_a = a
        event.speaker_b = b

    @staticmethod
    def merged_dialogue(event: ReportEvent) -> list[tuple[str, str]]:
        return merge_turns(event.turns)

    @staticmethod
    def export_diligence(header: ReportHeader, events: list[ReportEvent], destination: str | Path) -> Path:
        return export_report(DiligenceReport(header, events), destination)


class ModelServiceCache:
    """Un servicio de transcripción por modelo, creado recién al primer uso (carga perezosa)."""

    def __init__(self, factory: Callable[[str], SegmentService], seed: dict[str, SegmentService] | None = None) -> None:
        self._factory = factory
        self._services = dict(seed or {})
        self._lock = threading.Lock()

    def __call__(self, model: str) -> SegmentService:
        with self._lock:
            if model not in self._services:
                self._services[model] = self._factory(model)
            return self._services[model]
