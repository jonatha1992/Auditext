"""Captura y transcripción local de la voz del candidato.

Extraído de ``presentation/views/interview_frame.py`` para poder reutilizarlo
desde la vista web (pywebview) sin arrastrar la dependencia de CustomTkinter.
La lógica no cambió: captura por micrófono (soundcard con fallbacks a
sounddevice y PyAudio) y transcripción offline por ventanas con solapamiento.
"""

from __future__ import annotations

import ctypes
import queue
import re
import sys
import threading
import time
import unicodedata

import numpy as np
import soundcard as sc

import config
from config import logger


def _candidate_sample_rates(device: dict, target_rate: int) -> list[int]:
    """Prefer the hardware rate, then fall back to the STT target rate."""
    try:
        default_rate = int(float(device.get("default_samplerate", 0)))
    except (TypeError, ValueError):
        default_rate = 0
    return list(dict.fromkeys(rate for rate in (default_rate, target_rate) if rate > 0))


def _resample_mono(audio: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    mono = np.asarray(audio, dtype=np.float32)
    if not mono.size or source_rate == target_rate:
        return mono
    output_size = max(1, round(len(mono) * target_rate / source_rate))
    source_points = np.linspace(0.0, 1.0, len(mono), endpoint=False)
    target_points = np.linspace(0.0, 1.0, output_size, endpoint=False)
    return np.interp(target_points, source_points, mono).astype(np.float32)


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
        try:
            import sounddevice as sd
        except ImportError as exc:
            raise RuntimeError(
                "El micrófono requiere sounddevice como motor alternativo."
            ) from exc

        input_devices = [
            (index, device)
            for index, device in enumerate(sd.query_devices())
            if int(device.get("max_input_channels", 0)) > 0
        ]
        exact = [
            item
            for item in input_devices
            if item[1].get("name") == microphone_name
        ]
        prefix = microphone_name[:28].casefold()
        similar = [
            item
            for item in input_devices
            if prefix in str(item[1].get("name", "")).casefold()
            and item not in exact
        ]
        # Soundcard and sounddevice name the same Windows endpoint differently
        # (for example "PD200X Podcast Microphone" vs
        # "Micrófono (PD200X Podcast Microphone)"). Match distinctive tokens
        # so we do not silently fall back to the first virtual mapper.
        def normalized_tokens(value: str) -> set[str]:
            value = unicodedata.normalize("NFKD", value.casefold())
            plain = "".join(ch for ch in value if not unicodedata.combining(ch))
            return {
                token for token in re.findall(r"[a-z0-9]+", plain)
                if len(token) >= 4 and token not in {"microfono", "microphone"}
            }

        wanted = normalized_tokens(microphone_name)
        token_matches = [
            item for item in input_devices
            if wanted & normalized_tokens(str(item[1].get("name", "")))
            and item not in exact
            and item not in similar
        ]
        candidates = exact + token_matches + similar
        default_input = getattr(sd.default, "device", (-1, -1))[0]
        if not candidates:
            candidates = sorted(
                input_devices, key=lambda item: item[0] != default_input
            )
        else:
            # Windows publica el mismo micrófono mediante varios host APIs.
            # El endpoint predeterminado suele ser el único con señal válida;
            # conservar el orden anterior hacía que DirectSound/WASAPI con
            # audio vacío ganaran solo por tener el nombre completo.
            candidates.sort(key=lambda item: item[0] != default_input)
        last_exc: Exception | None = None

        for device_index, device in candidates:
            for capture_rate in _candidate_sample_rates(device, sample_rate):
              try:
                capture_block = max(1, round(capture_rate * block / sample_rate))
                with sd.InputStream(
                    samplerate=capture_rate,
                    blocksize=capture_block,
                    device=device_index,
                    channels=1,
                    dtype="float32",
                ) as stream:
                    self._on_status(
                        "Micrófono activo (alternativo): "
                        f"{str(device['name'])[:28]}"
                    )
                    logger.info(
                        "Candidate microphone fallback device=%s index=%s capture_rate=%s target_rate=%s",
                        device["name"],
                        device_index,
                        capture_rate,
                        sample_rate,
                    )
                    exact_zero_blocks = 0
                    while not self._stop.is_set():
                        started = time.monotonic()
                        data, overflowed = stream.read(capture_block)
                        if overflowed:
                            logger.warning(
                                "Candidate microphone input overflow"
                            )
                        mono = data[:, 0].astype(np.float32)
                        if mono.size and not np.any(mono):
                            exact_zero_blocks += 1
                            if exact_zero_blocks >= 6:
                                raise RuntimeError(
                                    "el dispositivo devuelve audio vacío"
                                )
                        else:
                            exact_zero_blocks = 0
                        consume(_resample_mono(mono, capture_rate, sample_rate))
                        # Some Windows host/device combinations return an empty
                        # block immediately instead of blocking for its audio
                        # duration. Pace that broken path so it cannot spin at
                        # hundreds of iterations per second and starve the Live
                        # session after the first question.
                        elapsed = time.monotonic() - started
                        expected = capture_block / float(capture_rate)
                        if elapsed < expected:
                            self._stop.wait(expected - elapsed)
                return
              except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Alternative microphone device %s at %s Hz failed: %s",
                    device.get("name"),
                    capture_rate,
                    exc,
                )
        raise RuntimeError(
            "No se pudo abrir el micrófono con el motor alternativo: "
            f"{last_exc or 'sin dispositivos disponibles'}"
        )

    def _capture_with_pyaudio(
        self,
        microphone_name: str,
        sample_rate: int,
        block: int,
        consume,
    ) -> None:
        """Last-resort Windows capture for endpoints returning zeroed WASAPI audio."""
        try:
            import pyaudio
        except ImportError as exc:
            raise RuntimeError("Falta PyAudio para capturar este micrófono.") from exc

        engine = pyaudio.PyAudio()
        stream = None
        try:
            devices = []
            wanted = microphone_name.casefold()
            wanted_tokens = {
                token for token in re.findall(r"[a-z0-9]+", wanted)
                if len(token) >= 4 and token not in {"microfono", "microphone"}
            }
            for index in range(engine.get_device_count()):
                device = engine.get_device_info_by_index(index)
                if int(device.get("maxInputChannels", 0)) <= 0:
                    continue
                name = str(device.get("name", ""))
                score = len(wanted_tokens & set(re.findall(r"[a-z0-9]+", name.casefold())))
                devices.append((score, index, device))
            if not devices:
                raise RuntimeError("PyAudio no encontró dispositivos de entrada.")
            devices.sort(key=lambda item: item[0], reverse=True)
            last_exc = None
            for _score, device_index, device in devices:
                for capture_rate in _candidate_sample_rates(
                    {"default_samplerate": device.get("defaultSampleRate")},
                    sample_rate,
                ):
                    try:
                        capture_block = max(1, round(capture_rate * block / sample_rate))
                        stream = engine.open(
                            format=pyaudio.paInt16,
                            channels=1,
                            rate=capture_rate,
                            input=True,
                            input_device_index=device_index,
                            frames_per_buffer=capture_block,
                        )
                        self._on_status(
                            f"Micrófono activo: {str(device.get('name', ''))[:32]}"
                        )
                        logger.info(
                            "Candidate PyAudio device=%s index=%s capture_rate=%s",
                            device.get("name"), device_index, capture_rate,
                        )
                        while not self._stop.is_set():
                            raw = stream.read(capture_block, exception_on_overflow=False)
                            mono = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                            consume(_resample_mono(mono, capture_rate, sample_rate))
                        return
                    except Exception as exc:
                        last_exc = exc
                        if stream is not None:
                            stream.close()
                            stream = None
            raise RuntimeError(f"PyAudio no pudo abrir el micrófono: {last_exc}")
        finally:
            if stream is not None:
                stream.close()
            engine.terminate()
