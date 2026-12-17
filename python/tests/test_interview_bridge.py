"""Tests unitarios del puente pywebview de la Entrevista.

Sin red ni claves: se mockean ``Transcriber``, ``CandidateListener``, ``tts``,
``interview_live`` y ``config.repository`` para cubrir el ciclo de sesión del
``InterviewBridge`` (el objeto que pywebview expone como ``js_api``).
"""

from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace
from unittest import mock

import pytest

from presentation.views_web import interview_bridge as ib
from presentation.views_web.interview_bridge import InterviewBridge


@pytest.fixture
def bridge():
    worker = mock.MagicMock()
    worker.current_wav_path = None
    worker.current_transcript_path = None
    worker.duration_seconds = 0
    worker.last_bands = []

    listener = mock.MagicMock()

    repo = mock.MagicMock()
    repo.get_setting.return_value = None

    tts = mock.MagicMock()
    live = mock.MagicMock()
    live.is_configured.return_value = True
    live.resolve_answer_lang.return_value = "en"

    with (
        mock.patch.object(ib, "Transcriber", return_value=worker),
        mock.patch.object(ib, "CandidateListener", return_value=listener),
        mock.patch.object(ib, "tts", tts),
        mock.patch.object(ib, "interview_live", live),
        mock.patch.object(ib.config, "repository", repo),
    ):
        b = InterviewBridge()
        try:
            yield SimpleNamespace(
                bridge=b,
                worker=worker,
                listener=listener,
                repo=repo,
                tts=tts,
                live=live,
            )
        finally:
            b.shutdown()


def test_start_session_rejects_simulation_modes(bridge):
    b = bridge.bridge
    for mode in ("simulacro", "practica_oral"):
        b._error = None
        b.start_session({"modo": mode})
        assert b._error == "Simulacro con IA no disponible en esta versión"
    bridge.live.is_configured.assert_not_called()


def test_start_session_starts_workers(bridge):
    b = bridge.bridge
    b.start_session({"modo": "entrevista", "idioma": "es", "contexto": "CV"})
    assert b._phase == "activo"
    assert b._started is True
    bridge.worker.start.assert_called_once()
    bridge.listener.start.assert_called_once()


def test_poll_drains_queues_and_returns_json(bridge):
    b = bridge.bridge
    # Detener el hilo de drenaje para controlar _drain_once de forma determinista.
    b._stop.set()
    b._drain_thread.join(timeout=2)

    b._phase = "activo"
    b.status_queue.put("Escuchando")
    b.interviewer_queue.put("Hola, contame de vos\n")
    b.candidate_queue.put("Trabajo con Python")
    b.assist_queue.put(
        SimpleNamespace(
            pregunta_es="¿Tu experiencia?",
            respuestas=["Contá esto", "y esto"],
            ideas_clave=["detalle A", "detalle B"],
            frase_puente="puente",
            partial=False,
            provider="Gemini",
        )
    )

    b._drain_once()
    state = b.poll()

    json.dumps(state)  # serializable: no debe lanzar
    assert state["phase"] == "activo"
    assert state["header"]["status"] == "escuchando"
    assert state["pregunta"]["texto"] == "¿Tu experiencia?"
    assert state["respuesta"]["clave"] == "Contá esto"
    assert any(
        t["hablante"] == "entrevistador" and t["texto"] for t in state["transcripcion"]
    )
    assert any(t["hablante"] == "vos" and t["texto"] for t in state["transcripcion"])
    assert state["nivel"] == []


def test_stop_session(bridge):
    b = bridge.bridge
    b._started = True
    b._paused = True
    b.stop_session()
    bridge.worker.stop.assert_called_once()
    bridge.listener.stop.assert_called_once()
    bridge.tts.stop.assert_called_once()
    assert b._started is False
    assert b._paused is False


def test_toggle_pause(bridge):
    b = bridge.bridge
    b._phase = "activo"
    bridge.worker.is_running.return_value = True

    b.toggle_pause()
    assert b._paused is True
    assert b._status == "En pausa"
    bridge.worker.pause.assert_called_once()
    bridge.listener.pause.assert_called_once()

    b.toggle_pause()
    assert b._paused is False
    assert b._status == "Grabando audio"
    bridge.worker.resume.assert_called_once()
    bridge.listener.resume.assert_called_once()


def test_toggle_pause_ignored_when_not_active(bridge):
    b = bridge.bridge
    b._phase = "preparacion"
    b.toggle_pause()
    bridge.worker.pause.assert_not_called()
    bridge.worker.resume.assert_not_called()


def test_finish_session(bridge, monkeypatch):
    fake_timer = mock.MagicMock()
    monkeypatch.setattr(threading, "Timer", fake_timer)

    b = bridge.bridge
    b._phase = "activo"
    b._started = True
    b.finish_session()

    assert b._phase == "cerrando"
    assert b._status == "Finalizada"
    bridge.worker.stop.assert_called_once()
    fake_timer.assert_called_once()
    assert fake_timer.call_args.args[0] == 1.5
    assert fake_timer.call_args.args[1] == b._register_in_history


def test_reset_session(bridge):
    b = bridge.bridge
    b._phase = "activo"
    b._status = "Grabando audio"
    b._error = "algo"
    b._transcript.append(
        {"hora": "10:00", "hablante": "vos", "texto": "hola", "en_curso": False}
    )

    b.reset_session()

    assert b._phase == "preparacion"
    assert b._status == "Preparación"
    assert b._error is None
    assert b._transcript == []
    bridge.worker.stop.assert_called_once()
    bridge.tts.stop.assert_called()


def test_discard_session_deletes_temp_and_resets(bridge, tmp_path):
    b = bridge.bridge
    temp = tmp_path / "entrevista_temp.txt"
    temp.write_text("borrador", encoding="utf-8")
    bridge.worker.current_transcript_path = str(temp)

    b.discard_session()

    assert not temp.exists()
    assert b._phase == "preparacion"
    assert b._status == "Preparación"


def test_discard_session_without_temp_does_not_crash(bridge):
    b = bridge.bridge
    bridge.worker.current_transcript_path = None
    b.discard_session()
    assert b._phase == "preparacion"


def test_another_version_calls_coach_assist(bridge):
    b = bridge.bridge
    b._phase = "activo"
    b._last_question = "¿Tu stack?"
    b._context = "CV"
    b._mode = "entrevista"
    b._lang = "es"

    assist = SimpleNamespace(respuestas=["R1", "R2"])
    bridge.live.coach_assist.return_value = assist

    b.another_version()

    deadline = time.time() + 5
    while bridge.live.coach_assist.call_count == 0 and time.time() < deadline:
        time.sleep(0.01)

    bridge.live.coach_assist.assert_called_once()
    assert bridge.live.coach_assist.call_args.args == ("CV", "¿Tu stack?")
    assert bridge.live.coach_assist.call_args.kwargs["mode"] == "entrevista"

    deadline = time.time() + 5
    while b._assist is None and time.time() < deadline:
        time.sleep(0.01)
    assert b._assist is assist


def test_save_session_persists(bridge, tmp_path):
    b = bridge.bridge
    wav = tmp_path / "audio.wav"
    wav.write_bytes(b"RIFF" + b"\x00" * 60)
    bridge.worker.current_wav_path = str(wav)
    bridge.worker.duration_seconds = 12
    b._transcript.append(
        {"hora": "10:00", "hablante": "entrevistador", "texto": "Hola", "en_curso": False}
    )

    b.save_session("Mi entrevista")

    bridge.repo.save.assert_called_once()
    record = bridge.repo.save.call_args.args[0]
    assert record.file_name == "Mi entrevista"
    assert "Hola" in record.transcription
    assert record.duration == "00:12"
    assert b._saved is True


def test_save_session_without_conversation_sets_status(bridge):
    b = bridge.bridge
    b.save_session()
    assert b._status == "No hay conversación para guardar"
    bridge.repo.save.assert_not_called()
