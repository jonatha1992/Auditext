"""System loopback, microphone, sounddevice fallback, and per-app audio capture."""

import sys
import warnings

import numpy as np
import soundcard as sc

from config import logger
from infrastructure.services.live_capture.constants import (
    CAPTURE_BLOCK_SECONDS,
    SAMPLE_RATE,
    to_mono,
)

warnings.filterwarnings(
    "once",
    message="data discontinuity in recording",
    category=getattr(sc, "SoundcardRuntimeWarning", Warning),
)


def run_producer(transcriber):
    com_initialized = False
    if sys.platform == "win32":
        import ctypes
        try:
            # Inicializar COM como COINIT_MULTITHREADED (0x0)
            hr = ctypes.windll.ole32.CoInitializeEx(None, 0)
            if hr >= 0:
                com_initialized = True
        except Exception as exc:
            logger.exception("CoInitializeEx falló: %s", exc)

    try:
        block = int(SAMPLE_RATE * CAPTURE_BLOCK_SECONDS)
        if transcriber._source_type == "google_stt":
            transcriber._capture_google_stt()
            return
        if transcriber._source_type == "windows_stt":
            transcriber._capture_windows_stt()
            return
        if transcriber._source_type == "app":
            try:
                transcriber._capture_process(block)
                return
            except Exception as exc:
                logger.exception("Process loopback failed: %s", exc)
                transcriber._status_queue.put(
                    "Error al capturar la app; usando micrófono."
                )
                transcriber._source_type = "mic"
                transcriber._source_val = None

        if transcriber._source_type == "mic":
            transcriber._capture_mic(block)
        else:
            transcriber._capture_system(block)
    finally:
        if com_initialized:
            import ctypes
            try:
                ctypes.windll.ole32.CoUninitialize()
            except OSError:
                logger.debug("CoUninitialize falló al cerrar hilo de captura")


def update_equalizer(transcriber, chunk):
    if len(chunk) == 0:
        return
    try:
        peak = float(np.max(np.abs(chunk)))
        transcriber.peak_accumulator.append(peak)
        # Cada 3 bloques (150 ms) procesamos y desplazamos el playhead
        if len(transcriber.peak_accumulator) >= 3:
            max_peak = max(transcriber.peak_accumulator)
            transcriber.peak_accumulator = []
            val = 0.0 if max_peak < 0.001 else min(1.0, max_peak * 4.5)
            num_bars = getattr(transcriber, "num_bars", 60)
            if len(transcriber.last_bands) != num_bars:
                if len(transcriber.last_bands) < num_bars:
                    transcriber.last_bands += [0.0] * (num_bars - len(transcriber.last_bands))
                else:
                    transcriber.last_bands = transcriber.last_bands[:num_bars]
            idx = transcriber.update_count
            if idx < num_bars:
                transcriber.last_bands[idx] = val
                transcriber.playhead_index = idx
                transcriber.update_count += 1
            else:
                transcriber.last_bands = transcriber.last_bands[1:] + [val]
                transcriber.playhead_index = num_bars - 1
    except Exception:
        logger.debug("Fallo al calcular las barras de audio", exc_info=True)


def _record_soundcard_stream(transcriber, device, sub_block):
    accumulated = []
    with device.recorder(samplerate=SAMPLE_RATE) as rec:
        while not transcriber._stop.is_set():
            chunk_data = rec.record(numframes=sub_block)
            mono_chunk = to_mono(chunk_data)
            transcriber._update_equalizer(mono_chunk)
            accumulated.append(mono_chunk)
            if len(accumulated) >= 10:
                transcriber._push(np.concatenate(accumulated))
                accumulated = []


def capture_system(transcriber, block):
    sub_block = int(SAMPLE_RATE * 0.05)
    try:
        speaker = sc.default_speaker()
        if transcriber._source_val and transcriber._source_type == "loopback":
            speaker = next(
                (s for s in sc.all_speakers() if s.name == transcriber._source_val),
                speaker,
            )
        loopback = sc.get_microphone(id=str(speaker.name), include_loopback=True)
        transcriber._status_queue.put(f"Escuchando: Sistema ({speaker.name[:18]}...)")
        _record_soundcard_stream(transcriber, loopback, sub_block)
    except Exception as exc:
        logger.exception("System loopback capture failed: %s", exc)
        transcriber._status_queue.put(f"Error sistema: {exc}")


def capture_mic(transcriber, block):
    sub_block = int(SAMPLE_RATE * 0.05)
    try:
        mic = sc.default_microphone()
        if transcriber._source_val and transcriber._source_type == "mic":
            mic = next(
                (m for m in sc.all_microphones() if m.name == transcriber._source_val),
                mic,
            )
        transcriber._status_queue.put(f"Escuchando: Micrófono ({mic.name[:18]}...)")
        _record_soundcard_stream(transcriber, mic, sub_block)
    except Exception as exc:
        logger.warning(
            "Soundcard microphone capture failed; using sounddevice: %s", exc
        )
        try:
            transcriber._capture_mic_sounddevice(
                getattr(mic, "name", transcriber._source_val), block
            )
        except Exception as fallback_exc:
            logger.exception(
                "Alternative microphone capture failed: %s", fallback_exc
            )
            transcriber._status_queue.put(f"Error micrófono: {fallback_exc}")


def capture_mic_sounddevice(transcriber, microphone_name, block):
    """Capture when SoundCard rejects a Windows microphone format."""
    import sounddevice as sd

    devices = [
        (index, device)
        for index, device in enumerate(sd.query_devices())
        if int(device.get("max_input_channels", 0)) > 0
    ]
    wanted = str(microphone_name or "").casefold()
    tokens = [
        token
        for token in wanted.replace("(", " ").replace(")", " ").split()
        if len(token) >= 4 and "micr" not in token
    ]
    matches = [
        item
        for item in devices
        if wanted == str(item[1].get("name", "")).casefold()
        or any(
            token in str(item[1].get("name", "")).casefold()
            for token in tokens
        )
    ]
    candidates = matches or devices
    default_input = getattr(sd.default, "device", (-1, -1))[0]
    candidates.sort(key=lambda item: item[0] != default_input)
    last_exc = None

    for device_index, device in candidates:
        rates = list(dict.fromkeys(
            rate for rate in (
                int(float(device.get("default_samplerate", 0) or 0)),
                SAMPLE_RATE,
            ) if rate > 0
        ))
        for capture_rate in rates:
            try:
                frames = max(1, round(block * capture_rate / SAMPLE_RATE))
                with sd.InputStream(
                    samplerate=capture_rate,
                    blocksize=frames,
                    device=device_index,
                    channels=1,
                    dtype="float32",
                ) as stream:
                    transcriber._status_queue.put(
                        "Escuchando: Micrófono alternativo "
                        f"({str(device['name'])[:18]}...)"
                    )
                    logger.info(
                        "Live microphone fallback device=%s index=%s rate=%s",
                        device["name"], device_index, capture_rate,
                    )
                    while not transcriber._stop.is_set():
                        data, overflowed = stream.read(frames)
                        if overflowed:
                            logger.warning("Live microphone input overflow")
                        mono = data[:, 0].astype(np.float32)
                        if capture_rate != SAMPLE_RATE and mono.size:
                            output_size = max(
                                1, round(len(mono) * SAMPLE_RATE / capture_rate)
                            )
                            mono = np.interp(
                                np.linspace(0.0, 1.0, output_size, endpoint=False),
                                np.linspace(0.0, 1.0, len(mono), endpoint=False),
                                mono,
                            ).astype(np.float32)
                        transcriber._update_equalizer(mono)
                        transcriber._push(mono)
                return
            except Exception as candidate_exc:
                last_exc = candidate_exc
                logger.warning(
                    "Live microphone fallback %s at %s Hz failed: %s",
                    device.get("name"), capture_rate, candidate_exc,
                )
    raise RuntimeError(
        "No se pudo abrir el micrófono con el motor alternativo: "
        f"{last_exc or 'sin dispositivos disponibles'}"
    )


def capture_process(transcriber, block):
    from infrastructure.audio import process_loopback

    transcriber._status_queue.put(f"Escuchando App (PID {transcriber._source_val})")
    sub_block = int(SAMPLE_RATE * 0.05)
    accumulated = []
    with process_loopback.ProcessLoopbackRecorder(
        transcriber._source_val, samplerate=SAMPLE_RATE
    ) as rec:
        while not transcriber._stop.is_set():
            audio_data = rec.record(sub_block, stop_event=transcriber._stop)
            if len(audio_data) > 0:
                mono_chunk = to_mono(audio_data)
                transcriber._update_equalizer(mono_chunk)
                accumulated.append(mono_chunk)
                if len(accumulated) >= 10:
                    transcriber._push(np.concatenate(accumulated))
                    accumulated = []
