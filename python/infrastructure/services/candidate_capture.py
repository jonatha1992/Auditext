"""Alternative microphone capture backends (sounddevice and PyAudio) and resampling."""

from __future__ import annotations

import re
import threading
import time
import unicodedata

import numpy as np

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


def capture_with_sounddevice(
    stop_event: threading.Event,
    on_status,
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
                    on_status(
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
                    while not stop_event.is_set():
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
                            stop_event.wait(expected - elapsed)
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


def capture_with_pyaudio(
    stop_event: threading.Event,
    on_status,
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
                    on_status(
                        f"Micrófono activo: {str(device.get('name', ''))[:32]}"
                    )
                    logger.info(
                        "Candidate PyAudio device=%s index=%s capture_rate=%s",
                        device.get("name"), device_index, capture_rate,
                    )
                    while not stop_event.is_set():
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
