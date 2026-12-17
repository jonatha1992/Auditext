"""Captura y transcripción local de la voz del candidato.

Extraído de ``presentation/views/interview_frame.py`` para poder reutilizarlo
desde la vista web (pywebview) sin arrastrar la dependencia de CustomTkinter.
La lógica no cambió: captura por micrófono (soundcard con fallbacks a
sounddevice y PyAudio) y transcripción offline por ventanas con solapamiento.
"""

from __future__ import annotations

import ctypes
import queue
import sys
import threading
import time

import numpy as np
import soundcard as sc

import config
from config import logger
from infrastructure.services.candidate_capture import (
    _candidate_sample_rates,
    _resample_mono,
    capture_with_pyaudio,
    capture_with_sounddevice,
)


def _new_transcript_suffix(previous: str, current: str) -> str:
    """Remove words repeated by overlapping audio windows."""
    previous_words = previous.split()
    current_words = current.split()
    limit = min(len(previous_words), len(current_words), 12)
    for size in range(limit, 0, -1):
        left = [word.casefold().strip(".,;:¿?¡!") for word in previous_words[-size:]]
        right = [word.casefold().strip(".,;:¿?¡!") for word in current_words[:size]]
        if left == right:
            return " ".join(current_words[size:])
    return current.strip()


class CandidateListener:

    def __init__(self, on_text, on_status, on_audio=None):
        self._on_text = on_text
        self._on_status = on_status
        self._on_audio = on_audio
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._thread: threading.Thread | None = None
        self._transcribe_thread: threading.Thread | None = None
        self._audio_queue: queue.Queue[tuple[int, np.ndarray]] = queue.Queue(maxsize=12)
        self._transcribing = threading.Event()
        self._capture_lock = threading.Lock()
        self._capture_chunks: list[np.ndarray] = []
        self._language: str | None = None
        self._generation = 0

    def start(
        self, microphone_name: str | None, language: str | None = None
    ) -> None:
        if self.is_running():
            return
        self._stop.clear()
        self._paused.clear()
        self._language = language
        self._capture_chunks = []
        while not self._audio_queue.empty():
            try:
                self._audio_queue.get_nowait()
                self._audio_queue.task_done()
            except queue.Empty:
                break
        self._transcribe_thread = threading.Thread(
            target=self._transcribe_loop,
            daemon=True,
        )
        self._transcribe_thread.start()
        self._thread = threading.Thread(
            target=self._run,
            args=(microphone_name, language),
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._queue_pending_audio()
        self._stop.set()
        self._paused.clear()

    def pause(self) -> None:
        if self.is_running():
            self._paused.set()
            self._queue_pending_audio()

    def resume(self) -> None:
        self._generation += 1
        self._paused.clear()

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _queue_audio(self, audio: np.ndarray) -> None:
        if not audio.size or float(np.abs(audio).mean()) < 0.001:
            return
        try:
            self._audio_queue.put_nowait((self._generation, audio.copy()))
        except queue.Full:
            logger.warning("Candidate transcription queue full; preserving newest audio")
            try:
                self._audio_queue.get_nowait()
                self._audio_queue.task_done()
                self._audio_queue.put_nowait((self._generation, audio.copy()))
            except queue.Empty:
                # Otro consumidor drenó la cola entre Full y get_nowait.
                logger.debug("Candidate audio queue drained concurrently")

    def _queue_pending_audio(self) -> None:
        with self._capture_lock:
            if not self._capture_chunks:
                return
            audio = np.concatenate(self._capture_chunks)
            self._capture_chunks = []
        self._queue_audio(audio)

    def wait_until_idle(self, timeout: float = 10.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._audio_queue.unfinished_tasks == 0 and not self._transcribing.is_set():
                return True
            time.sleep(0.03)
        return False

    def _transcribe_loop(self) -> None:
        previous = ""
        try:
            service = config.transcription_service
            if service is None:
                raise RuntimeError("El servicio de transcripción local no está disponible.")
            self._on_status("Preparando reconocimiento de tu voz...")
            service.get_model()
            while not self._stop.is_set() or not self._audio_queue.empty():
                try:
                    generation, audio = self._audio_queue.get(timeout=0.2)
                except queue.Empty:
                    continue
                self._transcribing.set()
                try:
                    texts, _ = service.transcribe_array(
                        audio, language=self._language, translate=False
                    )
                    clean = " ".join(
                        str(text).strip() for text in texts if str(text).strip()
                    )
                    suffix = _new_transcript_suffix(previous, clean)
                    if suffix and generation == self._generation:
                        self._on_text(suffix)
                    previous = clean if generation == self._generation else ""
                finally:
                    self._transcribing.clear()
                    self._audio_queue.task_done()
        except Exception as exc:
            logger.exception("Candidate transcription worker failed: %s", exc)
            self._on_status(f"Error de reconocimiento: {exc}")

    def _run(
        self, microphone_name: str | None, language: str | None
    ) -> None:
        com_initialized = False
        if sys.platform == "win32":
            try:
                # Inicializar COM como COINIT_MULTITHREADED (0x0): soundcard usa
                # objetos COM que requieren inicialización por-hilo, y este hilo
                # es distinto al que ya inicializó COM al importar el módulo.
                hr = ctypes.windll.ole32.CoInitializeEx(None, 0)
                if hr >= 0:
                    com_initialized = True
            except Exception as exc:
                logger.exception("CoInitializeEx falló: %s", exc)
        try:
            mic = sc.default_microphone()
            if microphone_name:
                mic = next(
                    (m for m in sc.all_microphones() if m.name == microphone_name),
                    mic,
                )
            sample_rate = config.SAMPLE_RATE
            block = int(sample_rate * 0.5)
            last_silence_log = 0.0

            def consume(mono: np.ndarray) -> None:
                nonlocal last_silence_log
                if self._paused.is_set():
                    return
                if self._on_audio is not None:
                    self._on_audio(mono)
                with self._capture_lock:
                    self._capture_chunks.append(mono)
                    if len(self._capture_chunks) < 3:
                        return
                    audio = np.concatenate(self._capture_chunks)
                    self._capture_chunks = self._capture_chunks[-1:]
                level = float(np.abs(audio).mean())
                if level < 0.001:
                    now = time.monotonic()
                    if now - last_silence_log >= 10.0:
                        logger.info(
                            "Candidate mic level too low to transcribe: %.6f",
                            level,
                        )
                        last_silence_log = now
                    return
                self._queue_audio(audio)

            self._on_status(f"Micrófono activo: {mic.name[:32]}")
            try:
                with mic.recorder(samplerate=sample_rate) as recorder:
                    while not self._stop.is_set():
                        data = recorder.record(numframes=block)
                        consume(data.mean(axis=1).astype(np.float32))
            except AssertionError:
                logger.warning(
                    "Soundcard rejected microphone format; using "
                    "sounddevice fallback for %s",
                    mic.name,
                )
                try:
                    self._capture_with_sounddevice(
                        mic.name, sample_rate, block, consume
                    )
                except RuntimeError as exc:
                    logger.warning(
                        "sounddevice could not capture %s; using PyAudio: %s",
                        mic.name,
                        exc,
                    )
                    self._capture_with_pyaudio(
                        mic.name, sample_rate, block, consume
                    )
        except Exception as exc:
            logger.exception("Candidate microphone transcription failed: %s", exc)
            self._on_status(f"Error de micrófono: {exc}")
        finally:
            self._queue_pending_audio()
            self._stop.set()
            if com_initialized:
                try:
                    ctypes.windll.ole32.CoUninitialize()
                except OSError as exc:
                    logger.debug("CoUninitialize falló: %s", exc)

    def _capture_with_sounddevice(
        self,
        microphone_name: str,
        sample_rate: int,
        block: int,
        consume,
    ) -> None:
        capture_with_sounddevice(
            self._stop,
            self._on_status,
            microphone_name,
            sample_rate,
            block,
            consume,
        )

    def _capture_with_pyaudio(
        self,
        microphone_name: str,
        sample_rate: int,
        block: int,
        consume,
    ) -> None:
        capture_with_pyaudio(
            self._stop,
            self._on_status,
            microphone_name,
            sample_rate,
            block,
            consume,
        )
