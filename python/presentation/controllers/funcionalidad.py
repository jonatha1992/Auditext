"""File transcription controller facade: queue, exports, and background runner."""

from tkinter import filedialog

from presentation.controllers.files import exports as _exports
from presentation.controllers.files.exports import (
    SUPPORTED_MEDIA_EXTENSIONS,
    _abrir_archivo_exportado,
    es_archivo_multimedia_exportable,
    exportar_transcripcion,
    parse_time_to_srt,
    parse_time_to_vtt,
    text_to_srt,
    text_to_vtt,
)
from presentation.controllers.files.media_queue import (
    borrar_archivo,
    contar_palabras_y_inaudibles,
    convertir_a_wav,
    format_duration,
    format_time,
    limpiar,
    obtener_duracion_audio,
    seleccionar_archivos,
)
from presentation.controllers.files.transcription_runner import (
    _ask_on_main_thread,
    _show_error_on_main_thread,
    _show_info_on_main_thread,
    iniciar_transcripcion,
    iniciar_transcripcion_thread,
    procesar_audio,
)
from presentation.views.app_dialog import (
    ask_yes_no_cancel,
    show_error,
    show_info,
    show_warning,
)


def exportar_resumen(resumen: str, *, parent=None) -> str | None:
    return _exports.exportar_resumen(
        resumen,
        parent=parent,
        ask_save_fn=filedialog.asksaveasfilename,
        show_info_fn=show_info,
        open_file_fn=_abrir_archivo_exportado,
    )


def exportar_audio(source_path: str, *, parent=None) -> str | None:
    return _exports.exportar_audio(
        source_path,
        parent=parent,
        ask_save_fn=filedialog.asksaveasfilename,
        show_info_fn=show_info,
        open_file_fn=_abrir_archivo_exportado,
    )


__all__ = [
    "SUPPORTED_MEDIA_EXTENSIONS",
    "_abrir_archivo_exportado",
    "_ask_on_main_thread",
    "_show_error_on_main_thread",
    "_show_info_on_main_thread",
    "ask_yes_no_cancel",
    "borrar_archivo",
    "contar_palabras_y_inaudibles",
    "convertir_a_wav",
    "es_archivo_multimedia_exportable",
    "exportar_audio",
    "exportar_resumen",
    "exportar_transcripcion",
    "filedialog",
    "format_duration",
    "format_time",
    "iniciar_transcripcion",
    "iniciar_transcripcion_thread",
    "limpiar",
    "obtener_duracion_audio",
    "parse_time_to_srt",
    "parse_time_to_vtt",
    "procesar_audio",
    "seleccionar_archivos",
    "show_error",
    "show_info",
    "show_warning",
    "text_to_srt",
    "text_to_vtt",
]
