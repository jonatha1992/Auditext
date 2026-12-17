"""Unit and real integration tests for the Rust+Vosk streaming voice engine."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from typing import Sequence
import unittest
from unittest import mock

import pytest

from infrastructure.services import interview_live, rust_voice_engine
from infrastructure.services.interview_live import InterviewAssist, InterviewLiveSession
from infrastructure.services.rust_voice_engine import (
    RustVoiceConfig,
    RustVoiceError,
    RustVoiceEvent,
    RustVoiceProcess,
    discover_rust_voice_config,
    should_use_rust_voice,
)

from core.paths import REPO_ROOT
_EXE_NAME = "auditext-audio-v2.exe" if sys.platform == "win32" else "auditext-audio-v2"
_LIB_NAME = "libvosk.dll" if sys.platform == "win32" else "libvosk.so"


def _host_real_assets() -> tuple[RustVoiceConfig, Path, Path] | None:
    """Locate already-present binary, Spanish Vosk model, libvosk, and PCM fixtures."""
    binary = REPO_ROOT / "rust" / "experiments" / "audio-v2-rust" / "target" / "release" / _EXE_NAME
    if not binary.is_file():
        return None
    local_app_data = Path(os.environ.get("LOCALAPPDATA", "")) if os.environ.get("LOCALAPPDATA") else None
    scratch_root = (
        local_app_data / "hermes" / "cache" / "scratch"
        if local_app_data is not None
        else None
    )
    model_candidates = [
        Path(os.environ["AUDITEXT_VOSK_MODEL_DIR"]) if os.environ.get("AUDITEXT_VOSK_MODEL_DIR") else None,
        REPO_ROOT / ".cache" / "vosk" / "vosk-model-small-es-0.42",
        scratch_root / "auditext-40997" / "vosk-model-small-es-0.42" if scratch_root else None,
    ]
    model_dir = next(
        (p for p in model_candidates if p is not None and (p / "conf" / "model.conf").is_file()),
        None,
    )
    if model_dir is None:
        return None
    lib_candidates = [
        Path(os.environ["AUDITEXT_VOSK_LIB_DIR"]) if os.environ.get("AUDITEXT_VOSK_LIB_DIR") else None,
        binary.parent,
        REPO_ROOT / ".cache" / "vosk" / "lib",
        scratch_root / "auditext-40997" / "vosk-deps" / "vosk" if scratch_root else None,
    ]
    lib_dir = next(
        (p for p in lib_candidates if p is not None and (p / _LIB_NAME).is_file()),
        None,
    )
    pcm_dir = scratch_root / "auditext-41012" if scratch_root else None
    if pcm_dir is None:
        return None
    fluida = pcm_dir / "fluida.pcm"
    compuesta = pcm_dir / "compuesta.pcm"
    if not (fluida.is_file() and compuesta.is_file()):
        return None
    return RustVoiceConfig(binary_path=binary, model_dir=model_dir, lib_dir=lib_dir), fluida, compuesta


class _FakeLiveConnect:
    def __init__(self, calls: list[str]):
        self._calls = calls

    def __call__(self, *, model, config):
        self._calls.append(model)
        return self

    async def __aenter__(self):
        return mock.Mock()

    async def __aexit__(self, *_exc_info):
        return False


class _FakeRustProcess:
    def __init__(self, events: Sequence[RustVoiceEvent | None], *, fail_start: bool = False):
        self._events = list(events)
        self._fail_start = fail_start
        self.started = False
        self.closed = False
        self.sent_chunks: list[bytes] = []
        self._event_ready = asyncio.Event()
        if self._events:
            self._event_ready.set()

    async def start(self) -> RustVoiceEvent:
        if self._fail_start:
            raise RustVoiceError("fallo simulado al iniciar")
        self.started = True
        return RustVoiceEvent(event="ready", load_ms=12.5)

    async def send_pcm(self, chunk: bytes) -> None:
        self.sent_chunks.append(chunk)

    async def read_event(self) -> RustVoiceEvent | None:
        await self._event_ready.wait()
        if not self._events:
            await asyncio.sleep(3600)
            return None
        item = self._events.pop(0)
        if not self._events:
            self._event_ready.clear()
        return item

    async def close(self) -> None:
        self.closed = True


_GRADIENT = "qué es el descenso del gradiente y cual es su objetivo durante el entrenamiento de una red neuronal"
_TAXI = ("con un taxi basado en objetivos quiere llegar al le sino basado en utilidad "
         "elige la mejor forma de llegar tipo considerando tiempo nafta seguridad")
_TAXI_REQUEST = "ahora explica melo con tus palabras simple"
_TAXI_VOSK_REQUEST = "ahora explícamelo con tus palabras simple"


@pytest.mark.parametrize("engine", ["vosk", "gemini"])
@pytest.mark.parametrize(
    ("turns", "question"),
    [
        ((f"ah vale entonces {_GRADIENT}",), _GRADIENT),
        ((f"ah vale entonces {_GRADIENT.replace('qué', 'que', 1)}",), _GRADIENT.replace("qué", "que", 1)),
        ((f"Estamos repasando redes neuronales. Ah, vale, entonces {_GRADIENT}",), _GRADIENT),
        (("Estamos repasando redes neuronales", f"ah vale entonces {_GRADIENT}"), _GRADIENT),
        (("ah vale entonces qué es el descenso del gradiente y", "cual es su objetivo durante el entrenamiento de una red neuronal"), _GRADIENT),
        (("ah vale entonces el descenso del gradiente ajusta los pesos", "¿Vale?"), ""),
        (("¿Qué es el F1 score?",), "Qué es el F1 score"),
        (("qué es el f uno score",), "qué es el f uno score"),
        ((f"mira {_TAXI} {_TAXI_REQUEST}",), f"{_TAXI} {_TAXI_REQUEST}"),
        ((f"mira {_TAXI}", _TAXI_REQUEST), f"{_TAXI} {_TAXI_REQUEST}"),
        ((f"mira {_TAXI} {_TAXI_VOSK_REQUEST}",), f"{_TAXI} {_TAXI_VOSK_REQUEST}"),
        ((f"mira {_TAXI}", _TAXI_VOSK_REQUEST), f"{_TAXI} {_TAXI_VOSK_REQUEST}"),
        ((f"Mirá {_TAXI}.", "Ahora explicámelo con tus palabras."), f"{_TAXI}. Ahora explicámelo con tus palabras"),
        (("Ahora explicámelo con tus palabras",), "explicámelo con tus palabras"),
        (("La primera ruta es más rápida y la segunda más segura, ahora comparámelas en una frase",),
         "La primera ruta es más rápida y la segunda más segura, ahora comparámelas en una frase"),
        (("dale, te escucho",), ""),
        ((f"mira {_TAXI}", "dale, te escucho"), ""),
        ((f"mira {_TAXI} ahora el taxista explica las opciones",), ""),
        ((f"mira {_TAXI} ahora explica la profesora",), ""),
        (('La profesora dijo «ahora explícamelo con tus palabras»',), ""),
    ],
    ids=[
        "exacta", "sin-tildes", "introduccion", "introduccion-aparte", "turno-partido",
        "afirmacion-y-confirmacion", "f1", "f-uno-stt", "taxi-ocr", "taxi-ocr-partido",
        "taxi-vosk", "taxi-vosk-partido", "taxi-puntuado", "consigna-sola", "comparacion",
        "acuse-solo", "acuse-con-contexto", "afirmacion", "verbo-ambiguo", "cita",
    ],
)
def test_resolver_transcribes_before_sending_complete_question_once(engine, turns, question):
    transcripts, assists = [], []
    session = InterviewLiveSession(
        "Redes neuronales", transcripts.append, assists.append, lambda _s: None,
        mode="resolver", answer_lang="es",
    )
    session._api_key = "fixture"

    async def replay():
        task = None
        try:
            if engine == "vosk":
                events = [RustVoiceEvent(event="endpoint", text=text) for text in turns]
                task = asyncio.create_task(rust_voice_engine.run_rust_session(
                    session, config=RustVoiceConfig(Path("bin"), Path("model")),
                    process_factory=mock.Mock(return_value=_FakeRustProcess(events)),
                ))
                async with asyncio.timeout(2):
                    while transcripts.count("\n") < len(turns):
                        await asyncio.sleep(0.001)
            else:
                for text in turns:
                    split = len(text) // 2
                    for delta in (text[:split], text[split:]):
                        await session._handle_message(SimpleNamespace(server_content=SimpleNamespace(
                            input_transcription=SimpleNamespace(text=delta),
                        )))
                    session._flush_utterance()
            if session._coach_task is not None:
                await session._coach_task
        finally:
            if task is not None:
                session.stop()
                await task

    with mock.patch.object(interview_live, "coach_assist", return_value=InterviewAssist(
        pregunta_es="Pregunta del fixture", respuestas=["Respuesta del fixture"],
    )) as coach:
        asyncio.run(replay())

    assert "".join(transcripts).splitlines() == list(turns)
    if question:
        expected = f"¿{question}?"
        joined_turns = len(turns) > 1 and question not in turns[-1]
        label = "Pregunta interpretada" if joined_turns else "Pregunta detectada"
        assert [event.pregunta_es for event in assists if event.partial] == [f"{label}: {expected}"]
        coach.assert_called_once()
        assert coach.call_args.args[1] == expected
        assert [event.respuestas for event in assists if not event.partial] == [["Respuesta del fixture"]]
    else:
        assert not assists
        coach.assert_not_called()


class EligibilityAndDiscoveryTests(unittest.TestCase):
    def test_eligibility_matches_spanish_modes_only(self):
        self.assertTrue(should_use_rust_voice("resolver", "es", env={}))
        self.assertTrue(should_use_rust_voice("entrevista", "es", env={}))
        self.assertTrue(should_use_rust_voice("examen_oral", "es", env={}))
        self.assertFalse(should_use_rust_voice("entrevista", "en", env={}))
        self.assertFalse(should_use_rust_voice("entrevista", "auto", env={}))
        self.assertFalse(should_use_rust_voice("practica", "es", env={}))
        self.assertFalse(should_use_rust_voice("resolver", "es", env={"AUDITEXT_VOICE_ENGINE": "gemini"}))

    def test_discover_finds_repo_assets_and_respects_env_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_path = root / "rust" / "experiments" / "audio-v2-rust" / "target" / "release" / _EXE_NAME
            bin_path.parent.mkdir(parents=True, exist_ok=True)
            bin_path.write_bytes(b"bin")
            model_dir = root / ".cache" / "vosk" / "vosk-model-small-es-0.42"
            (model_dir / "conf").mkdir(parents=True, exist_ok=True)
            (model_dir / "conf" / "model.conf").write_text("ok", encoding="utf-8")
            lib_dir = root / ".cache" / "vosk" / "lib"
            lib_dir.mkdir(parents=True, exist_ok=True)
            (lib_dir / _LIB_NAME).write_bytes(b"dll")

            found = discover_rust_voice_config(repo_root=root, env={})
            self.assertEqual(
                found,
                RustVoiceConfig(binary_path=bin_path, model_dir=model_dir, lib_dir=lib_dir),
            )

            missing = discover_rust_voice_config(
                repo_root=root,
                env={"AUDITEXT_VOSK_MODEL_DIR": str(root / "inexistente")},
            )
            self.assertIsNone(missing)

    def test_discover_uses_meipass_when_frozen_and_preserves_env_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            empty_repo = base / "repo"
            empty_repo.mkdir()
            meipass = base / "_internal"
            frozen_bin = meipass / "vosk" / "bin" / _EXE_NAME
            frozen_bin.parent.mkdir(parents=True, exist_ok=True)
            frozen_bin.write_bytes(b"bin")
            (frozen_bin.parent / _LIB_NAME).write_bytes(b"dll")
            frozen_model = meipass / "models" / "vosk" / "vosk-model-small-es-0.42"
            (frozen_model / "conf").mkdir(parents=True, exist_ok=True)
            (frozen_model / "conf" / "model.conf").write_text("ok", encoding="utf-8")

            override_bin = base / "custom" / _EXE_NAME
            override_bin.parent.mkdir(parents=True, exist_ok=True)
            override_bin.write_bytes(b"override")

            with (
                mock.patch.object(rust_voice_engine.sys, "frozen", True, create=True),
                mock.patch.object(rust_voice_engine.sys, "_MEIPASS", str(meipass), create=True),
            ):
                found = discover_rust_voice_config(repo_root=empty_repo, env={})
                self.assertEqual(
                    found,
                    RustVoiceConfig(
                        binary_path=frozen_bin,
                        model_dir=frozen_model,
                        lib_dir=frozen_bin.parent,
                    ),
                )

                overridden = discover_rust_voice_config(
                    repo_root=empty_repo,
                    env={"AUDITEXT_RUST_VOICE_BIN": str(override_bin)},
                )
                self.assertEqual(
                    overridden,
                    RustVoiceConfig(
                        binary_path=override_bin,
                        model_dir=frozen_model,
                        lib_dir=frozen_bin.parent,
                    ),
                )

            # Fallback to dev paths when frozen bundle lacks assets.
            dev_bin = empty_repo / "rust" / "experiments" / "audio-v2-rust" / "target" / "release" / _EXE_NAME
            dev_bin.parent.mkdir(parents=True, exist_ok=True)
            dev_bin.write_bytes(b"dev-bin")
            dev_model = empty_repo / ".cache" / "vosk" / "vosk-model-small-es-0.42"
            (dev_model / "conf").mkdir(parents=True, exist_ok=True)
            (dev_model / "conf" / "model.conf").write_text("ok", encoding="utf-8")
            dev_lib = empty_repo / ".cache" / "vosk" / "lib"
            dev_lib.mkdir(parents=True, exist_ok=True)
            (dev_lib / _LIB_NAME).write_bytes(b"dev-dll")
            empty_meipass = base / "empty_internal"
            empty_meipass.mkdir()
            with (
                mock.patch.object(rust_voice_engine.sys, "frozen", True, create=True),
                mock.patch.object(rust_voice_engine.sys, "_MEIPASS", str(empty_meipass), create=True),
            ):
                fallback = discover_rust_voice_config(repo_root=empty_repo, env={})
                self.assertEqual(
                    fallback,
                    RustVoiceConfig(
                        binary_path=dev_bin,
                        model_dir=dev_model,
                        lib_dir=dev_lib,
                    ),
                )


class FallbackAndLifecycleTests(unittest.TestCase):
    def _run_session_with_gemini_spy(self, *, mode: str, answer_lang: str, rust_factory, config):
        transcripts: list[str] = []
        statuses: list[str] = []
        gemini_calls: list[str] = []
        session = InterviewLiveSession(
            context="temario",
            on_transcript=transcripts.append,
            on_assist=lambda _a: None,
            on_status=statuses.append,
            mode=mode,
            answer_lang=answer_lang,
        )
        client = mock.MagicMock()
        client.aio.live.connect = _FakeLiveConnect(gemini_calls)
        pool = mock.Mock()
        pool.available.return_value = ["key-1"]
        pool.current_label.return_value = "API 1"
        pool.is_quota_error.return_value = False

        async def fake_gemini_loop(_s, _t):
            session._stop.set()

        with (
            mock.patch.dict(os.environ, {"AUDITEXT_VOICE_ENGINE": "auto"}),
            mock.patch.object(rust_voice_engine, "discover_rust_voice_config", return_value=config),
            mock.patch.object(rust_voice_engine, "RustVoiceProcess", side_effect=rust_factory),
            mock.patch.object(interview_live.gemini_keys, "pool", pool),
            mock.patch.object(interview_live.nvidia_provider, "pool", mock.Mock()),
            mock.patch.object(interview_live, "_fallback_providers", return_value=[]),
            mock.patch("google.genai.Client", return_value=client),
            mock.patch.object(session, "_session_loop", fake_gemini_loop),
        ):
            asyncio.run(session._run())
        return gemini_calls, transcripts, statuses, session

    def test_falls_back_to_gemini_when_binary_or_model_missing(self):
        gemini_calls, _tx, _st, _s = self._run_session_with_gemini_spy(
            mode="resolver",
            answer_lang="es",
            rust_factory=lambda _cfg: _FakeRustProcess([]),
            config=None,
        )
        self.assertEqual(len(gemini_calls), 1)

    def test_falls_back_to_gemini_when_language_is_not_spanish(self):
        cfg = RustVoiceConfig(Path("bin"), Path("model"))
        gemini_calls, _tx, _st, _s = self._run_session_with_gemini_spy(
            mode="entrevista",
            answer_lang="en",
            rust_factory=lambda _cfg: self.fail("no debe iniciar Rust en inglés"),
            config=cfg,
        )
        self.assertEqual(len(gemini_calls), 1)

    def test_falls_back_to_gemini_when_rust_start_fails(self):
        cfg = RustVoiceConfig(Path("bin"), Path("model"))
        gemini_calls, _tx, _st, _s = self._run_session_with_gemini_spy(
            mode="resolver",
            answer_lang="es",
            rust_factory=lambda _cfg: _FakeRustProcess([], fail_start=True),
            config=cfg,
        )
        self.assertEqual(len(gemini_calls), 1)

    def test_falls_back_to_gemini_when_rust_process_dies_mid_session(self):
        cfg = RustVoiceConfig(Path("bin"), Path("model"))
        created: list[_FakeRustProcess] = []

        def factory(_cfg):
            proc = _FakeRustProcess([None])
            created.append(proc)
            return proc

        gemini_calls, _tx, _st, _s = self._run_session_with_gemini_spy(
            mode="resolver",
            answer_lang="es",
            rust_factory=factory,
            config=cfg,
        )
        self.assertEqual(len(created), 1)
        self.assertTrue(created[0].closed)
        self.assertEqual(len(gemini_calls), 1)

    def test_rust_active_skips_gemini_and_closes_cleanly_on_pause_and_stop(self):
        cfg = RustVoiceConfig(Path("bin"), Path("model"))
        created: list[_FakeRustProcess] = []
        transcripts: list[str] = []
        gemini_calls: list[str] = []

        def factory(_cfg):
            idx = len(created)
            events = (
                [RustVoiceEvent(event="endpoint", text="cómo funciona el ciclo del agua")]
                if idx == 0
                else []
            )
            proc = _FakeRustProcess(events)
            created.append(proc)
            return proc

        session = InterviewLiveSession(
            context="temario",
            on_transcript=transcripts.append,
            on_assist=lambda _a: None,
            on_status=lambda _s: None,
            mode="resolver",
            answer_lang="es",
        )
        client = mock.MagicMock()
        client.aio.live.connect = _FakeLiveConnect(gemini_calls)
        pool = mock.Mock()
        pool.available.return_value = ["key-1"]
        pool.current_label.return_value = "API 1"

        async def drive():
            task = asyncio.create_task(session._run())
            for _ in range(100):
                if transcripts:
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(transcripts, ["cómo funciona el ciclo del agua", "\n"])
            session.pause()
            for _ in range(100):
                if created[0].closed:
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(created[0].closed)
            session.resume()
            for _ in range(100):
                if len(created) >= 2 and created[1].started:
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(len(created), 2)
            session.stop()
            await task
            self.assertTrue(created[1].closed)

        with (
            mock.patch.dict(os.environ, {"AUDITEXT_VOICE_ENGINE": "auto"}),
            mock.patch.object(rust_voice_engine, "discover_rust_voice_config", return_value=cfg),
            mock.patch.object(rust_voice_engine, "RustVoiceProcess", side_effect=factory),
            mock.patch.object(interview_live.gemini_keys, "pool", pool),
            mock.patch.object(interview_live.nvidia_provider, "pool", mock.Mock()),
            mock.patch.object(interview_live, "_fallback_providers", return_value=[]),
            mock.patch.object(interview_live, "coach_assist", return_value=None),
            mock.patch("google.genai.Client", return_value=client),
        ):
            asyncio.run(drive())

        self.assertEqual(gemini_calls, [])


class RealRustBinaryIntegrationTests(unittest.TestCase):
    def test_real_multiturn_streaming_against_compiled_binary(self):
        assets = _host_real_assets()
        if assets is None:
            pytest.skip("Binario Rust, modelo Vosk o fixtures PCM no disponibles en el host")
        config, fluida, compuesta = assets
        wire = fluida.read_bytes() + compuesta.read_bytes()

        async def run_stream():
            proc = RustVoiceProcess(config, ready_timeout=10.0)
            ready = await proc.start()
            self.assertEqual(ready.event, "ready")
            self.assertGreater(ready.load_ms, 0.0)
            endpoints: list[str] = []
            partials: list[str] = []

            async def feed():
                for offset in range(0, len(wire), 16000):
                    await proc.send_pcm(wire[offset : offset + 16000])
                if proc._proc and proc._proc.stdin:
                    proc._proc.stdin.close()

            feeder = asyncio.create_task(feed())
            try:
                while True:
                    ev = await asyncio.wait_for(proc.read_event(), timeout=15.0)
                    if ev is None:
                        break
                    if ev.event == "partial" and ev.text.strip():
                        partials.append(ev.text.strip())
                    elif ev.event == "endpoint" and ev.text.strip():
                        endpoints.append(ev.text.strip())
            finally:
                await feeder
                await proc.close()
            return partials, endpoints

        partials, endpoints = asyncio.run(run_stream())
        self.assertGreater(len(partials), 0)
        self.assertGreaterEqual(len(endpoints), 2)
        joined = " | ".join(endpoints).lower()
        self.assertIn("ciclo del agua", joined)
        self.assertIn("evaporaci", joined)

    def test_real_interview_live_session_uses_rust_without_gemini_and_stops_cleanly(self):
        assets = _host_real_assets()
        if assets is None:
            pytest.skip("Binario Rust, modelo Vosk o fixtures PCM no disponibles en el host")
        config, fluida, _compuesta = assets
        wire = fluida.read_bytes()

        transcripts: list[str] = []
        assists: list[InterviewAssist] = []
        statuses: list[str] = []
        done = threading.Event()

        def on_assist(assist: InterviewAssist):
            assists.append(assist)
            if not assist.partial:
                done.set()

        def stub_coach(*args, **kwargs):
            return InterviewAssist(
                pregunta_es=args[1],
                respuestas=["El agua se evapora, condensa y precipita."],
                partial=False,
                provider="StubCoach",
            )

        env_overrides = {
            "AUDITEXT_VOICE_ENGINE": "auto",
            "AUDITEXT_RUST_VOICE_BIN": str(config.binary_path),
            "AUDITEXT_VOSK_MODEL_DIR": str(config.model_dir),
        }
        if config.lib_dir is not None:
            env_overrides["AUDITEXT_VOSK_LIB_DIR"] = str(config.lib_dir)

        pool = mock.Mock()
        pool.available.return_value = ["key-1"]
        pool.current_label.return_value = "API 1"

        session = InterviewLiveSession(
            context="Ciclo del agua",
            on_transcript=lambda t: transcripts.append(t) if t.strip() else None,
            on_assist=on_assist,
            on_status=statuses.append,
            mode="resolver",
            answer_lang="es",
        )

        with (
            mock.patch.dict(os.environ, env_overrides),
            mock.patch.object(interview_live, "is_configured", return_value=True),
            mock.patch.object(interview_live.gemini_keys, "pool", pool),
            mock.patch.object(interview_live.nvidia_provider, "pool", mock.Mock()),
            mock.patch.object(interview_live, "_fallback_providers", return_value=[]),
            mock.patch.object(interview_live.coach_runtime, "warmup_gemini", lambda: None),
            mock.patch.object(interview_live, "coach_assist", side_effect=stub_coach),
            mock.patch("google.genai.Client", side_effect=AssertionError("No debe llamar a Gemini Live")),
        ):
            session.start()
            try:
                deadline = time.perf_counter() + 10.0
                while session._audio_q is None and time.perf_counter() < deadline:
                    time.sleep(0.01)
                self.assertIsNotNone(session._audio_q)
                for offset in range(0, len(wire), 16000):
                    session.send_audio(wire[offset : offset + 16000])
                    time.sleep(0.02)
                self.assertTrue(done.wait(10.0), f"Sin respuesta; statuses={statuses}")
                session.pause()
                time.sleep(0.15)
            finally:
                session.stop()

        self.assertFalse(session.is_running())
        self.assertTrue(any("ciclo del agua" in t.lower() for t in transcripts))
        self.assertTrue(any(not a.partial for a in assists))
