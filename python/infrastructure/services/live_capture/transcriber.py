"""Live transcription coordinator, equalizer state, WAV/log writer, and consumer loop."""

import datetime as dt
import queue
import threading
import time
import wave
from pathlib import Path

import numpy as np

import config
from config import logger
from infrastructure.services import interview_live, latency_log
from infrastructure.services.live_capture import audio_capture, speech_engines
from infrastructure.services.live_capture.constants import (
    CHUNK_SECONDS,
    DEFAULT_DIR,
    SAMPLE_RATE,
    is_silent,
    mix_mono_tracks,
)


class Transcriber:
    def __init__(self, text_queue, status_queue):
        self._text_queue = text_queue
        self._status_queue = status_queue
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._thread = None
        self._log_file = None
        self._wav_file = None
        self._language = None
        self._locked_language = None
        self._out_dir = DEFAULT_DIR
        self._source_type = "loopback"
        self._source_val = None
        self._translate = False
        self._save_audio = True
        self._interview_mode = False
        self._interview_context = ""
        self._interview_assist_mode = interview_live.DEFAULT_ASSIST_MODE
        self._interview_answer_lang = interview_live.DEFAULT_ANSWER_LANG
        self._live_session: interview_live.InterviewLiveSession | None = None
        self._assist_queue: "queue.Queue | None" = None
        self._audio_q: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=200)
        self.num_bars = 60
        self.last_bands = [0.0] * 60
        self.playhead_index = 0
        self.update_count = 0
        self.peak_accumulator = []
        self.start_time = None
        self.duration_seconds = 0
        self.current_transcript_path = None
        self.current_wav_path = None
        self._mix_lock = threading.Lock()
        self._mic_mix_buf = np.zeros(0, dtype=np.float32)

    def start(
        self,
        language=None,
        out_dir: Path = DEFAULT_DIR,
        source_type="loopback",
        source_val=None,
        translate=False,
        save_audio=True,
        interview_mode=False,
        interview_context="",
        interview_assist_mode=interview_live.DEFAULT_ASSIST_MODE,
        interview_answer_lang=interview_live.DEFAULT_ANSWER_LANG,
        assist_queue=None,
    ):
        if self._thread and self._thread.is_alive():
            return
        self._language = language
        self._locked_language = None
        self._out_dir = out_dir
        self._source_type = source_type
        self._source_val = source_val
        self._translate = translate
        self._save_audio = save_audio
        self._interview_mode = bool(interview_mode)
        self._interview_context = interview_context or ""
        self._interview_assist_mode = interview_assist_mode
        self._interview_answer_lang = interview_answer_lang
        self._assist_queue = assist_queue
        self._live_session = None
        self._stop.clear()
        self._paused.clear()
        self.start_time = time.time()
        self.duration_seconds = 0
        self.current_transcript_path = None
        self.current_wav_path = None
        self.last_bands = [0.0] * getattr(self, "num_bars", 60)
        self.playhead_index = 0
        self.update_count = 0
        self.peak_accumulator = []
        with self._mix_lock:
            self._mic_mix_buf = np.zeros(0, dtype=np.float32)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._paused.clear()
        live = self._live_session
        if live is not None:
            try:
                live.stop()
            except Exception:
                logger.exception("Failed stopping interview Live session")
        if self.start_time is not None:
            self.duration_seconds = time.time() - self.start_time

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def pause(self) -> None:
        """Temporarily discard captured audio without closing the live session."""
        if self.is_running():
            self._paused.set()
            if self._live_session is not None:
                self._live_session.pause()

    def resume(self) -> None:
        self._paused.clear()
        if self._live_session is not None:
            self._live_session.resume()

    def add_candidate_turn(self, text: str) -> None:
        live = self._live_session
        if live is not None:
            live.add_candidate_turn(text)

    def push_candidate_audio(self, mono: np.ndarray) -> None:
        """Append candidate microphone samples for WAV mixing (not sent to Gemini)."""
        if self._paused.is_set() or not (self._save_audio and self._interview_mode):
            return
        chunk = mono.astype(np.float32).flatten()
        if chunk.size == 0:
            return
        max_samples = SAMPLE_RATE * 30
        with self._mix_lock:
            if self._mic_mix_buf.size == 0:
                self._mic_mix_buf = chunk
            else:
                self._mic_mix_buf = np.concatenate([self._mic_mix_buf, chunk])
            if self._mic_mix_buf.size > max_samples:
                self._mic_mix_buf = self._mic_mix_buf[-max_samples:]

    def _take_mic_for_mix(self, n: int) -> np.ndarray:
        with self._mix_lock:
            if self._mic_mix_buf.size >= n:
                out = self._mic_mix_buf[:n].copy()
                self._mic_mix_buf = self._mic_mix_buf[n:]
            elif self._mic_mix_buf.size > 0:
                out = np.zeros(n, dtype=np.float32)
                out[: self._mic_mix_buf.size] = self._mic_mix_buf
                self._mic_mix_buf = np.zeros(0, dtype=np.float32)
            else:
                out = np.zeros(n, dtype=np.float32)
        return out

    def _open_log(self):
        self._out_dir.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.current_transcript_path = self._out_dir / f"transcript_{stamp}.txt"
        self._log_file = open(
            self.current_transcript_path, "a", encoding="utf-8"
        )
        if self._save_audio:
            self.current_wav_path = self._out_dir / f"audio_{stamp}.wav"
            self._wav_file = wave.open(
                str(self.current_wav_path), "wb"
            )
            self._wav_file.setnchannels(1)
            self._wav_file.setsampwidth(2)
            self._wav_file.setframerate(SAMPLE_RATE)
        else:
            self.current_wav_path = None

    def _emit(self, text: str):
        self._text_queue.put(text)
        if self._log_file:
            self._log_file.write(text + "\n")
            self._log_file.flush()

    def _producer(self):
        audio_capture.run_producer(self)

    def _capture_google_stt(self):
        speech_engines.capture_google_stt(self)

    def _capture_windows_stt(self):
        speech_engines.capture_windows_stt(self)

    def _capture_system(self, block):
        audio_capture.capture_system(self, block)

    def _capture_mic(self, block):
        audio_capture.capture_mic(self, block)

    def _capture_mic_sounddevice(self, microphone_name, block):
        audio_capture.capture_mic_sounddevice(self, microphone_name, block)

    def _capture_process(self, block):
        audio_capture.capture_process(self, block)

    def _push(self, mono):
        if self._paused.is_set():
            return
        try:
            if self._interview_mode and self._live_session is not None:
                pcm = interview_live.float32_to_pcm16(mono)
                self._live_session.send_audio(pcm)
                if self._wav_file:
                    mic_part = self._take_mic_for_mix(len(mono))
                    mixed = mix_mono_tracks(mono, mic_part)
                    self._wav_file.writeframes(interview_live.float32_to_pcm16(mixed))
            else:
                self._audio_q.put_nowait(mono)
                if self._wav_file:
                    pcm_data = (mono * 32767).clip(-32768, 32767).astype(np.int16)
                    self._wav_file.writeframes(pcm_data.tobytes())
        except queue.Full:
            logger.debug("Cola de audio llena; bloque descartado")

    def _update_equalizer(self, chunk):
        audio_capture.update_equalizer(self, chunk)

    def _consumer(self):
        target = int(SAMPLE_RATE * CHUNK_SECONDS)
        buf: list = []
        have = 0
        fill_start = 0.0
        while not self._stop.is_set():
            try:
                chunk = self._audio_q.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                if not buf:
                    fill_start = time.perf_counter()
                buf.append(chunk)
                have += len(chunk)
                if have < target:
                    continue

                audio = np.concatenate(buf)
                audio_ms = len(audio) / SAMPLE_RATE * 1000.0
                buf, have = [], 0
                # Nothing is transcribed until CHUNK_SECONDS of audio exists, so
                # this wait is a floor under live latency regardless of model speed.
                latency_log.log_stage(
                    "live_local",
                    "buffer_fill",
                    (time.perf_counter() - fill_start) * 1000.0,
                    audio_ms=f"{audio_ms:.0f}",
                )
                if is_silent(audio):
                    continue

                lang = self._language if self._language is not None else self._locked_language
                if config.transcription_service is not None:
                    _t0 = time.perf_counter()
                    texts, detected = config.transcription_service.transcribe_array(
                        audio, language=lang, translate=self._translate
                    )
                    _elapsed = (time.perf_counter() - _t0) * 1000.0
                    latency_log.log_stage(
                        "live_local",
                        "transcribe_chunk",
                        _elapsed,
                        audio_ms=f"{audio_ms:.0f}",
                        rtf=latency_log.rtf(_elapsed, audio_ms),
                        segments=len(texts),
                    )
                else:
                    raise RuntimeError("El servicio de transcripción no está inicializado en config.")
                if self._language is None and self._locked_language is None and detected:
                    self._locked_language = detected
                    self._status_queue.put(f"Idioma detectado: {detected}")
                for text in texts:
                    self._emit(text)
            except Exception as exc:
                logger.exception("Consumer loop error: %s", exc)
                self._status_queue.put(f"Error transcripción: {exc}")
                buf, have = [], 0

    def _run(self):
        _cloud_modes = {"google_stt", "windows_stt"}
        try:
            if self._interview_mode:
                if self._source_type in _cloud_modes:
                    self._status_queue.put(
                        "Modo entrevista usa audio del sistema; cambiá la fuente."
                    )
                    return
                self._open_log()
                self._start_live_session()
                producer = threading.Thread(target=self._producer, daemon=True)
                producer.start()
                producer.join()
                if self._live_session is not None:
                    self._live_session.stop()
                    self._live_session = None
                self._status_queue.put("Inactivo")
                return

            if self._source_type in _cloud_modes:
                mode_label = "Google STT" if self._source_type == "google_stt" else "Windows STT"
                self._status_queue.put(f"Conectando con {mode_label}...")
            else:
                self._status_queue.put("Cargando modelo...")
                if config.transcription_service is not None:
                    config.transcription_service.get_model()
                else:
                    raise RuntimeError("El servicio de transcripción no está inicializado en config.")
            self._open_log()

            producer = threading.Thread(target=self._producer, daemon=True)
            producer.start()

            if self._source_type not in _cloud_modes:
                consumer = threading.Thread(target=self._consumer, daemon=True)
                consumer.start()
                producer.join()
                consumer.join()
            else:
                producer.join()

            self._status_queue.put("Inactivo")
        except Exception as exc:
            logger.exception("Fallo la transcripcion en vivo: %s", exc)
            self._status_queue.put(f"Error: {exc}")
        finally:
            if self._live_session is not None:
                try:
                    self._live_session.stop()
                except Exception:
                    logger.warning("Fallo al detener la sesión en vivo", exc_info=True)
                self._live_session = None
            if self._log_file:
                self._log_file.close()
                self._log_file = None
            if self._wav_file:
                try:
                    self._wav_file.close()
                except (OSError, wave.Error):
                    logger.debug("Error al cerrar archivo WAV", exc_info=True)
                self._wav_file = None

    def _start_live_session(self):
        def on_transcript(text: str):
            self._emit(text)

        def on_assist(assist: interview_live.InterviewAssist):
            if self._assist_queue is not None:
                self._assist_queue.put(assist)

        def on_status(msg: str):
            self._status_queue.put(msg)

        session = interview_live.InterviewLiveSession(
            context=self._interview_context,
            on_transcript=on_transcript,
            on_assist=on_assist,
            on_status=on_status,
            mode=self._interview_assist_mode,
            answer_lang=self._interview_answer_lang,
        )
        self._live_session = session
        session.start()
        # Brief wait so asyncio loop is up before producer floods PCM
        for _ in range(50):
            if self._stop.is_set():
                return
            if session._loop is not None and session._audio_q is not None:
                break
            time.sleep(0.05)
