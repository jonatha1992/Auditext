"""Adapter for the local Rust+Vosk streaming voice engine with Gemini Live fallback."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import os
import subprocess
import sys
from typing import Callable, Mapping

from config import logger
from infrastructure.services.rust_voice_discovery import (
    SPANISH_VOICE_MODES,
    RustVoiceConfig,
    _BINARY_NAME,
    _DISABLED_VALUES,
    _LIB_NAME,
    _find_binary,
    _find_lib_dir,
    _find_model_dir,
    _is_valid_vosk_model,
    discover_rust_voice_config,
    should_use_rust_voice,
)


class RustVoiceError(RuntimeError):
    """Raised when the Rust+Vosk subprocess fails to start or stream."""


@dataclass(frozen=True)
class RustVoiceEvent:
    event: str
    text: str = ""
    samples: int = 0
    elapsed_ms: float = 0.0
    decode_ms: float = 0.0
    load_ms: float = 0.0


class RustVoiceProcess:
    """Async subprocess client for `auditext-audio-v2 --stream <model>`."""

    def __init__(
        self,
        config: RustVoiceConfig,
        *,
        ready_timeout: float = 10.0,
        env: Mapping[str, str] | None = None,
    ):
        self._config = config
        self._ready_timeout = ready_timeout
        self._base_env = dict(os.environ if env is None else env)
        self._proc: asyncio.subprocess.Process | None = None

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc is not None else None

    def _child_env(self) -> dict[str, str]:
        env = dict(self._base_env)
        if self._config.lib_dir is not None:
            lib_path = str(self._config.lib_dir)
            key = (
                "PATH"
                if sys.platform == "win32"
                else ("DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH")
            )
            current = env.get(key, "")
            env[key] = f"{lib_path}{os.pathsep}{current}" if current else lib_path
        return env

    async def start(self) -> RustVoiceEvent:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        self._proc = await asyncio.create_subprocess_exec(
            str(self._config.binary_path),
            "--stream",
            str(self._config.model_dir),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=self._child_env(),
            creationflags=creationflags,
        )
        try:
            event = await asyncio.wait_for(self.read_event(), timeout=self._ready_timeout)
        except asyncio.TimeoutError as exc:
            await self.close()
            raise RustVoiceError("Timeout esperando ready de Rust+Vosk") from exc
        except Exception:
            await self.close()
            raise
        if event is None or event.event != "ready":
            detail = await self._read_stderr()
            await self.close()
            raise RustVoiceError(
                f"Rust+Vosk no emitió ready ({detail or 'sin detalle'})"
            )
        return event

    async def _read_stderr(self) -> str:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return ""
        try:
            data = await asyncio.wait_for(proc.stderr.read(512), timeout=0.2)
            return data.decode("utf-8", errors="replace").strip()
        except (asyncio.TimeoutError, OSError):
            return ""

    async def send_pcm(self, chunk: bytes) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise RustVoiceError("Subproceso Rust+Vosk no está activo")
        try:
            proc.stdin.write(chunk)
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError, OSError) as exc:
            raise RustVoiceError(f"Error enviando PCM a Rust+Vosk: {exc}") from exc

    async def read_event(self) -> RustVoiceEvent | None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return None
        raw = await proc.stdout.readline()
        if not raw:
            return None
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RustVoiceError(f"Evento NDJSON inválido de Rust+Vosk: {exc}") from exc
        return RustVoiceEvent(
            event=str(payload.get("event", "")),
            text=str(payload.get("text", "")),
            samples=int(payload.get("samples", 0) or 0),
            elapsed_ms=float(payload.get("elapsed_ms", 0.0) or 0.0),
            decode_ms=float(payload.get("decode_ms", 0.0) or 0.0),
            load_ms=float(payload.get("load_ms", 0.0) or 0.0),
        )

    async def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        if proc.stdin is not None and not proc.stdin.is_closing():
            try:
                proc.stdin.close()
            except OSError as exc:
                logger.debug("stdin Rust+Vosk ya cerrado al finalizar: %s", exc)
        if proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                try:
                    proc.terminate()
                except ProcessLookupError as exc:
                    logger.debug("Proceso Rust+Vosk ya terminó antes de terminate: %s", exc)
                try:
                    await asyncio.wait_for(proc.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    try:
                        proc.kill()
                    except ProcessLookupError as exc:
                        logger.debug("Proceso Rust+Vosk ya terminó antes de kill: %s", exc)
                    await proc.wait()


class _RustSessionController:
    """Thread-safe bridge for pause/resume/stop into the active Rust asyncio loop."""

    def __init__(self, session, loop: asyncio.AbstractEventLoop):
        self._session = session
        self._loop = loop
        self.resume_event = asyncio.Event()

    def _wake_queue(self) -> None:
        q = self._session._audio_q
        if q is None:
            return
        try:
            q.put_nowait(None)
        except asyncio.QueueFull:
            try:
                q.get_nowait()
                q.put_nowait(None)
            except (asyncio.QueueEmpty, asyncio.QueueFull) as exc:
                logger.debug("No se pudo encolar señal de cierre en cola Rust+Vosk: %s", exc)

    def request_pause(self) -> None:
        if self._loop.is_running():
            self._loop.call_soon_threadsafe(self._wake_queue)

    def request_resume(self) -> None:
        if self._loop.is_running():
            self._loop.call_soon_threadsafe(self.resume_event.set)

    def request_stop(self) -> None:
        if self._loop.is_running():
            def _stop_now() -> None:
                self.resume_event.set()
                self._wake_queue()
            self._loop.call_soon_threadsafe(_stop_now)


async def _stream_once(session, proc: RustVoiceProcess, loop: asyncio.AbstractEventLoop) -> None:
    assert session._audio_q is not None

    async def _send() -> None:
        while not session._stop.is_set() and not session._paused.is_set():
            chunk = await session._audio_q.get()
            if chunk is None:
                return
            if session._paused.is_set() or session._stop.is_set():
                return
            await proc.send_pcm(chunk)

    async def _recv() -> None:
        while not session._stop.is_set() and not session._paused.is_set():
            ev = await proc.read_event()
            if ev is None:
                if session._stop.is_set() or session._paused.is_set():
                    return
                raise RustVoiceError("Subproceso Rust+Vosk cerrado inesperadamente")
            if session._paused.is_set() or session._stop.is_set():
                return
            text = ev.text.strip()
            if ev.event == "partial" and text:
                now = loop.time()
                if not session._utterance_start_ts:
                    session._utterance_start_ts = now
                session._last_transcript_ts = now
            elif ev.event == "endpoint" and text:
                now = loop.time()
                if not session._utterance_start_ts:
                    session._utterance_start_ts = now
                session._utterance_buf = text
                session._last_transcript_ts = now
                session._on_transcript(text)
                session._flush_utterance()
                session._utterance_start_ts = 0.0

    send_task = asyncio.create_task(_send())
    recv_task = asyncio.create_task(_recv())
    try:
        done, pending = await asyncio.wait(
            {send_task, recv_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        for task in done:
            exc = task.exception() if not task.cancelled() else None
            if exc and not session._stop.is_set() and not session._paused.is_set():
                raise exc
    finally:
        for task in (send_task, recv_task):
            task.cancel()
        await asyncio.gather(send_task, recv_task, return_exceptions=True)


async def run_rust_session(
    session,
    *,
    config: RustVoiceConfig | None = None,
    process_factory: Callable[[RustVoiceConfig], RustVoiceProcess] | None = None,
    status_fn: Callable[[str, str], str] | None = None,
) -> bool:
    """Run session audio through local Rust+Vosk; return False to fall back to Gemini Live."""
    if config is None:
        if not should_use_rust_voice(session._mode, session._answer_lang):
            return False
        config = discover_rust_voice_config()
        if config is None:
            return False

    factory = RustVoiceProcess if process_factory is None else process_factory
    loop = asyncio.get_running_loop()
    controller = _RustSessionController(session, loop)
    session._voice_controller = controller
    try:
        while not session._stop.is_set():
            if session._paused.is_set():
                controller.resume_event.clear()
                if session._paused.is_set() and not session._stop.is_set():
                    await controller.resume_event.wait()
                continue
            proc = factory(config)
            try:
                ready = await proc.start()
            except (RustVoiceError, OSError) as exc:
                logger.warning("Rust+Vosk no disponible; fallback a Gemini Live: %s", exc)
                return False
            logger.info("Rust+Vosk streaming activo (load_ms=%.1f)", ready.load_ms)
            session._audio_q = asyncio.Queue(maxsize=80)
            session._utterance_buf = ""
            status = (
                status_fn(session._mode, "Vosk local")
                if status_fn is not None
                else "Vosk local activo"
            )
            session._on_status(status)
            try:
                await _stream_once(session, proc, loop)
            except (RustVoiceError, OSError) as exc:
                logger.warning("Rust+Vosk falló en ejecución; fallback a Gemini Live: %s", exc)
                return False
            finally:
                await proc.close()
            if session._stop.is_set():
                return True
        return True
    finally:
        session._voice_controller = None
