"""Google Web Speech and Windows System.Speech live capture adapters."""

import contextlib
import os
import subprocess
import tempfile
import threading

from config import logger
from infrastructure.services.live_capture.constants import (
    GOOGLE_STT_LANG,
    WINDOWS_STT_LANG,
)

# PowerShell script that drives System.Speech recognition.
# Writes "READY:<culture>" to stderr when ready, then recognized phrases to stdout.
# Writes "ERROR_NO_RECOGNIZER" or "ERROR:<msg>" to stderr on failure.
_WINDOWS_STT_PS_SCRIPT = r"""
param([string]$lang = "es-ES", [string]$wav = "")
Add-Type -AssemblyName System.Speech

$installed = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
if ($installed.Count -eq 0) {
    [Console]::Error.WriteLine("ERROR_NO_RECOGNIZER")
    [Console]::Error.Flush()
    exit 1
}

$culture = $null
$prefix = $lang.Split('-')[0]
foreach ($r in $installed) {
    if ($r.Culture.Name -like ($prefix + '*')) { $culture = $r.Culture; break }
}
if (-not $culture) { $culture = $installed[0].Culture }

try {
    $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine($culture)
    $engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    if ($wav) {
        $engine.SetInputToWaveFile($wav)
    } else {
        $engine.SetInputToDefaultAudioDevice()
    }
    [Console]::Error.WriteLine("READY:" + $culture.Name)
    [Console]::Error.Flush()
    while ($true) {
        if ($wav) {
            # No timeout on a file: Recognize() blocks until it produces a
            # result or reaches end of stream. A 2 s timeout would return null
            # on any silence longer than that and cut the file short.
            $result = $engine.Recognize()
        } else {
            $result = $engine.Recognize([TimeSpan]::FromSeconds(2))
        }
        if ($result -and $result.Text.Trim()) {
            [Console]::Out.WriteLine($result.Text)
            [Console]::Out.Flush()
        } elseif ($wav) {
            # End of the wave stream.
            break
        }
    }
} catch {
    [Console]::Error.WriteLine("ERROR:" + $_.Exception.Message)
    [Console]::Error.Flush()
    exit 1
}
"""


@contextlib.contextmanager
def windows_stt_process(lang: str, wav: str | None = None):
    """Run the System.Speech recognizer, from the microphone or from a WAV.

    Shared by the live capture path and the file adapter used by the benchmark
    so both drive the same script and the same handshake. Yields
    ``(proc, first_line)`` where ``first_line`` is the recognizer's handshake on
    stderr: ``READY:<culture>``, ``ERROR_NO_RECOGNIZER`` or ``ERROR:<msg>``.
    Recognised phrases then stream on stdout, one per line.
    """
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".ps1", delete=False, encoding="utf-8"
    ) as f:
        f.write(_WINDOWS_STT_PS_SCRIPT)
        ps_path = f.name

    args = ["powershell", "-ExecutionPolicy", "Bypass", "-File", ps_path, "-lang", lang]
    if wav:
        args += ["-wav", str(wav)]

    proc = None
    try:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        first = proc.stderr.readline().strip()
        yield proc, first
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
        try:
            os.unlink(ps_path)
        except OSError:
            logger.debug("No se pudo borrar script temporal %s", ps_path)


def capture_google_stt(transcriber):
    """Use Google's free Web Speech API (same engine as Google Docs voice typing).

    Runs entirely via speech_recognition + pyaudio. No faster-whisper needed.
    Audio is captured from the default microphone and sent to Google's cloud.
    """
    try:
        import speech_recognition as sr
    except ImportError:
        transcriber._status_queue.put("Falta speech_recognition (pip install SpeechRecognition pyaudio)")
        return

    bcp47 = GOOGLE_STT_LANG.get(transcriber._language, "es-AR")
    transcriber._status_queue.put(f"Google STT activo — idioma: {bcp47}")

    r_engine = sr.Recognizer()
    r_engine.dynamic_energy_threshold = True
    r_engine.pause_threshold = 0.8

    def on_phrase(recognizer, audio):
        try:
            text = recognizer.recognize_google(audio, language=bcp47)
            if text.strip():
                transcriber._emit(text)
        except sr.UnknownValueError:
            logger.debug("Google STT no reconoció voz en el fragmento")
        except sr.RequestError as exc:
            transcriber._status_queue.put(f"Google STT error: {exc}")
            transcriber._stop.set()

    try:
        mic = sr.Microphone()
    except OSError as exc:
        transcriber._status_queue.put(f"No se encontró micrófono: {exc}")
        return

    with mic as source:
        r_engine.adjust_for_ambient_noise(source, duration=0.5)

    stop_bg = r_engine.listen_in_background(mic, on_phrase, phrase_time_limit=20)
    transcriber._status_queue.put(f"Escuchando: Google STT ({bcp47})")
    transcriber._stop.wait()
    stop_bg(wait_for_stop=False)


def capture_windows_stt(transcriber):
    """Use Windows System.Speech (offline) via a PowerShell subprocess.

    Requires a Windows speech recognition language pack installed via
    Settings → Time & Language → Speech → Add a speech language.
    Shows a setup dialog when the language pack is missing.
    """
    lang = WINDOWS_STT_LANG.get(transcriber._language, "es-ES")

    try:
        with windows_stt_process(lang) as (proc, first):
            def _killer():
                transcriber._stop.wait()
                try:
                    proc.terminate()
                except OSError:
                    logger.debug("Proceso Windows STT ya terminado")

            threading.Thread(target=_killer, daemon=True).start()

            if first == "ERROR_NO_RECOGNIZER":
                transcriber._status_queue.put(
                    "WINSTT_SETUP:Windows Speech Recognition no está disponible. "
                    "Para usarlo, instalá un paquete de voz en:\n"
                    "Configuración → Hora e idioma → Voz → Agregar idioma de voz"
                )
                return

            if first.startswith("ERROR:"):
                transcriber._status_queue.put(f"Error Windows STT: {first[6:]}")
                return

            if first.startswith("READY:"):
                active_lang = first[6:]
                transcriber._status_queue.put(f"Escuchando: Windows STT ({active_lang})")

            for line in proc.stdout:
                text = line.strip()
                if text:
                    transcriber._emit(text)

    except FileNotFoundError:
        transcriber._status_queue.put("Error: PowerShell no encontrado en el sistema.")
    except Exception as exc:
        logger.exception("Windows STT failed: %s", exc)
        transcriber._status_queue.put(f"Error Windows STT: {exc}")
