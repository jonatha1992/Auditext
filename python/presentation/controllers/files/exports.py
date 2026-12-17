"""Export helpers for transcripts (TXT/DOCX/SRT/VTT), summaries, and audio files."""

import os
import platform
import re
import shutil
import subprocess
from tkinter import filedialog

from config import logger
from presentation.views.app_dialog import show_error, show_info, show_warning

SUPPORTED_MEDIA_EXTENSIONS = frozenset(
    {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".mp4", ".aac", ".opus"}
)

_SUBTITLE_TIME_RE = re.compile(
    r"^\[((?:\d{1,2}:)?\d{1,2}:\d{2})\s*-\s*((?:\d{1,2}:)?\d{1,2}:\d{2})\]\s*(.*)$"
)


def es_archivo_multimedia_exportable(file_path: str) -> bool:
    """Return whether a history record points to a supported local media file."""
    extension = os.path.splitext((file_path or "").lower())[1]
    return extension in SUPPORTED_MEDIA_EXTENSIONS and os.path.isfile(file_path)


def _abrir_archivo_exportado(file_path: str) -> None:
    try:
        if platform.system() == "Darwin":
            subprocess.call(("open", file_path))
        elif platform.system() == "Windows":
            os.startfile(file_path)
        else:
            subprocess.call(("xdg-open", file_path))
        logger.info(f"Archivo abierto: {file_path}")
    except Exception as exc:
        logger.error(f"Error al abrir el archivo: {exc}")


def _write_docx(output_file: str, heading: str, text: str) -> None:
    import docx

    document = docx.Document()
    document.add_heading(heading, 0)
    for paragraph in text.split("\n"):
        if paragraph.strip():
            document.add_paragraph(paragraph)
    document.save(output_file)


def exportar_resumen(
    resumen: str,
    *,
    parent=None,
    ask_save_fn=None,
    show_info_fn=show_info,
    open_file_fn=_abrir_archivo_exportado,
) -> str | None:
    """Save a non-empty history summary as TXT or DOCX."""
    if not resumen or not resumen.strip():
        show_warning(parent, "Advertencia", "No hay resumen para exportar.")
        return None

    ask_save = ask_save_fn or filedialog.asksaveasfilename
    output_file = ask_save(
        defaultextension=".txt",
        filetypes=[
            ("Archivo de texto", "*.txt"),
            ("Documento de Word", "*.docx"),
        ],
        title="Guardar resumen como",
    )
    if not output_file:
        return None

    _, extension = os.path.splitext(output_file.lower())
    try:
        if extension == ".docx":
            _write_docx(output_file, "Resumen de AudioText", resumen)
        else:
            with open(output_file, "w", encoding="utf-8") as output:
                output.write(resumen)

        show_info_fn(parent, "Información", f"Resumen guardado en {output_file}.")
        logger.info(f"Resumen guardado en {output_file}.")
        open_file_fn(output_file)
        return output_file
    except Exception as exc:
        show_error(parent, "Error de exportación", f"No se pudo exportar el resumen:\n\n{exc}")
        logger.error(f"Error al exportar resumen: {exc}")
        return None


def exportar_audio(
    source_path: str,
    *,
    parent=None,
    ask_save_fn=None,
    show_info_fn=show_info,
    open_file_fn=_abrir_archivo_exportado,
) -> str | None:
    """Copy supported history media without converting or re-encoding it."""
    if not es_archivo_multimedia_exportable(source_path):
        show_warning(parent, "Advertencia", "El archivo de audio ya no está disponible.")
        return None

    source_extension = os.path.splitext(source_path)[1]
    ask_save = ask_save_fn or filedialog.asksaveasfilename
    output_file = ask_save(
        defaultextension=source_extension,
        filetypes=[("Archivo de audio o video", f"*{source_extension}")],
        title="Guardar audio como",
        initialfile=os.path.basename(source_path),
    )
    if not output_file:
        return None

    destination_root, destination_extension = os.path.splitext(output_file)
    if destination_extension.lower() != source_extension.lower():
        output_file = destination_root + source_extension

    try:
        shutil.copy2(source_path, output_file)
        show_info_fn(parent, "Información", f"Audio copiado a {output_file}.")
        logger.info(f"Audio copiado a {output_file}.")
        open_file_fn(output_file)
        return output_file
    except Exception as exc:
        show_error(parent, "Error de exportación", f"No se pudo copiar el audio:\n\n{exc}")
        logger.error(f"Error al copiar audio: {exc}")
        return None


def _parse_subtitle_time(time_str: str, ms_sep: str) -> str:
    parts = time_str.split(":")
    if len(parts) == 3:
        hours, mins, secs = int(parts[0]), int(parts[1]), int(parts[2])
    else:
        hours = 0
        mins, secs = int(parts[0]), int(parts[1])
    return f"{hours:02d}:{mins:02d}:{secs:02d}{ms_sep}000"


def parse_time_to_srt(time_str: str) -> str:
    return _parse_subtitle_time(time_str, ",")


def parse_time_to_vtt(time_str: str) -> str:
    return _parse_subtitle_time(time_str, ".")


def _iter_subtitle_cues(text: str):
    for line in text.strip().split("\n"):
        match = _SUBTITLE_TIME_RE.match(line.strip())
        if match:
            yield match.groups()


def text_to_srt(text: str) -> str:
    srt_parts = []
    index = 1
    for start_str, end_str, content in _iter_subtitle_cues(text):
        try:
            start_srt = parse_time_to_srt(start_str)
            end_srt = parse_time_to_srt(end_str)
            srt_parts.append(f"{index}\n{start_srt} --> {end_srt}\n{content}\n")
            index += 1
        except ValueError:
            logger.debug("Línea de tiempo inválida para SRT: %r", start_str)
    return "\n".join(srt_parts)


def text_to_vtt(text: str) -> str:
    vtt_parts = ["WEBVTT\n"]
    for start_str, end_str, content in _iter_subtitle_cues(text):
        try:
            start_vtt = parse_time_to_vtt(start_str)
            end_vtt = parse_time_to_vtt(end_str)
            vtt_parts.append(f"\n{start_vtt} --> {end_vtt}\n{content}\n")
        except ValueError:
            logger.debug("Línea de tiempo inválida para VTT: %r", start_str)
    return "\n".join(vtt_parts)


def exportar_transcripcion(transcripcion_resultado):
    if not transcripcion_resultado or not transcripcion_resultado.strip():
        show_warning(None, "Advertencia", "No hay transcripción para exportar.")
        return

    output_file = filedialog.asksaveasfilename(
        defaultextension=".txt",
        filetypes=[
            ("Archivo de texto", "*.txt"),
            ("Documento de Word", "*.docx"),
            ("Subtítulos SRT", "*.srt"),
            ("Subtítulos VTT", "*.vtt"),
        ],
        title="Guardar transcripción como",
    )
    if not output_file:
        return

    _, ext = os.path.splitext(output_file.lower())
    try:
        if ext == ".docx":
            _write_docx(output_file, "Transcripción de AudioText", transcripcion_resultado)
        elif ext == ".srt":
            srt_content = text_to_srt(transcripcion_resultado)
            if not srt_content.strip():
                show_warning(
                    None,
                    "Advertencia",
                    "No se detectaron marcas de tiempo [MM:SS - MM:SS] en el texto.\n\n"
                    "Se guardará como archivo de texto plano pero con extensión .srt.",
                )
                srt_content = transcripcion_resultado
            with open(output_file, "w", encoding="utf-8") as f:
                f.write(srt_content)
        elif ext == ".vtt":
            vtt_content = text_to_vtt(transcripcion_resultado)
            if len(vtt_content.strip()) <= 7:
                show_warning(
                    None,
                    "Advertencia",
                    "No se detectaron marcas de tiempo [MM:SS - MM:SS] en el texto.\n\n"
                    "Se guardará como archivo de texto plano pero con extensión .vtt.",
                )
                vtt_content = "WEBVTT\n\n" + transcripcion_resultado
            with open(output_file, "w", encoding="utf-8") as f:
                f.write(vtt_content)
        else:
            with open(output_file, "w", encoding="utf-8") as f:
                f.write(transcripcion_resultado)

        show_info(None, "Información", f"Transcripción guardada en {output_file}.")
        logger.info(f"Transcripción guardada en {output_file}.")
        _abrir_archivo_exportado(output_file)
    except Exception as e:
        show_error(None, "Error de exportación", f"No se pudo exportar el archivo:\n\n{e}")
        logger.error(f"Error al exportar archivo: {e}")
