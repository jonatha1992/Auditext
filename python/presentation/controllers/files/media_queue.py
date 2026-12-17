"""Audio conversion, duration probing, file-queue actions, and text counters."""

import contextlib
import os
import platform
import shlex
import subprocess
import tkinter as tk
import wave
from tkinter import filedialog

from mutagen import File, MutagenError

from config import ffmpeg_path, logger
from presentation.views.app_dialog import show_warning


def convertir_a_wav(audio_path):
    """Convert an audio file to WAV with the bundled ffmpeg (local, offline).

    Used only as a playback fallback when pygame cannot decode a format
    directly. Transcription does not need this: faster-whisper decodes files
    on its own.
    """
    try:
        logger.info(f"Intentando convertir: {audio_path}")
        base, _ = os.path.splitext(audio_path)
        output_path = base + ".wav"

        if os.path.exists(output_path):
            logger.info(f"El archivo WAV ya existe: {output_path}")
            return output_path

        command = [ffmpeg_path, "-i", audio_path, output_path]

        startupinfo = subprocess.STARTUPINFO()
        if platform.system() == "Windows":
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE

        subprocess.run(
            command,
            startupinfo=startupinfo,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        logger.info(f"Archivo convertido a WAV: {output_path}")
        return output_path
    except Exception as e:
        logger.error(f"Error al convertir archivo a WAV: {str(e)}")
        raise


def obtener_duracion_audio(ruta_archivo):
    try:
        audio = File(ruta_archivo)
        if audio is not None:
            return int(audio.info.length)
    except (MutagenError, OSError):
        logger.debug("Mutagen no pudo leer duración de %s", ruta_archivo)

    if ruta_archivo.lower().endswith(".wav"):
        try:
            with contextlib.closing(wave.open(ruta_archivo, "r")) as f:
                frames = f.getnframes()
                rate = f.getframerate()
                return int(frames / float(rate))
        except (wave.Error, OSError, EOFError, ZeroDivisionError):
            logger.debug("wave.open no pudo leer duración de %s", ruta_archivo)

    return 0


def format_duration(seconds: float) -> str:
    """Format seconds as MM:SS or H:MM:SS for durations >= 1 hour."""
    total = int(seconds)
    hours = total // 3600
    minutes = (total % 3600) // 60
    secs = total % 60
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


format_time = format_duration


def seleccionar_archivos(lista_archivos, lista_archivos_paths):
    if getattr(seleccionar_archivos, "_lock", False):
        logger.warning("seleccionar_archivos está bloqueado para evitar apertura doble.")
        return
    setattr(seleccionar_archivos, "_lock", True)

    try:
        file_paths = filedialog.askopenfilenames(
            filetypes=[
                ("Archivos de Audio", "*.mp3 *.wav *.flac *.ogg *.m4a *.mp4 *.aac *.opus")
            ],
            title="Seleccionar archivos de audio",
        )
        logger.info(f"Archivos seleccionados por el diálogo: {file_paths} (tipo: {type(file_paths)})")

        if not file_paths:
            return

        if isinstance(file_paths, str):
            try:
                file_paths = shlex.split(file_paths)
            except Exception:
                file_paths = [file_paths]

        archivos_no_agregados = []
        for file_path in file_paths:
            file_path = file_path.strip("{}").strip()
            if not file_path:
                continue

            file_name = os.path.basename(file_path)
            duracion = obtener_duracion_audio(file_path)
            duracion_str = format_duration(duracion)
            item = f"{file_name} ({duracion_str})"

            logger.info("Procesando archivo para lista: path=%s, name=%s, duration=%s", file_path, file_name, duracion_str)

            if item not in lista_archivos.get(0, tk.END):
                lista_archivos.insert(tk.END, item)
                lista_archivos_paths[file_path] = item
            else:
                archivos_no_agregados.append(file_name)

        if archivos_no_agregados:
            show_warning(
                lista_archivos.winfo_toplevel(),
                "Archivos Duplicados",
                "Los siguientes archivos ya estaban en la lista y no se añadieron nuevamente:\n"
                f"{', '.join(archivos_no_agregados)}",
            )
    finally:
        lista_archivos.after(300, lambda: setattr(seleccionar_archivos, "_lock", False))


def limpiar(text_area):
    text_area.delete("1.0", tk.END)


def contar_palabras_y_inaudibles(texto):
    palabras = texto.split()
    inaudibles = palabras.count("[inaudible]")
    palabras_sin_inaudibles = len(palabras) - inaudibles
    return palabras_sin_inaudibles, inaudibles


def borrar_archivo(lista_archivos, lista_archivos_paths):
    seleccion = lista_archivos.curselection()
    if seleccion:
        indice = seleccion[0]
        archivo = lista_archivos.get(indice)
        lista_archivos.delete(indice)
        lista_archivos_paths.pop(
            next(
                key for key, value in lista_archivos_paths.items() if value == archivo
            ),
            None,
        )
        return True
    return False
