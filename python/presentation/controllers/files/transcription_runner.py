"""Background batch audio transcription worker and Tkinter thread marshalling."""

import os
import threading
import time
import tkinter as tk

import config
from config import idiomas, logger, report_error
from core.domain.entities import TranscriptionRecord
from presentation.controllers.files.media_queue import (
    contar_palabras_y_inaudibles,
    format_time,
)
from presentation.views.app_dialog import (
    ask_yes_no_cancel,
    show_error,
    show_info,
    show_warning,
)


def _ask_on_main_thread(ventana, title, message):
    """Show a yes/no/cancel dialog on the main thread without freezing Tk."""
    result = [None]
    event = threading.Event()

    def _show():
        result[0] = ask_yes_no_cancel(ventana, title, message)
        event.set()

    ventana.after(0, _show)
    event.wait()
    return result[0]


def _show_error_on_main_thread(ventana, title, message):
    ventana.after(0, lambda: show_error(ventana, title, message))


def _show_info_on_main_thread(ventana, title, message):
    ventana.after(0, lambda: show_info(ventana, title, message))


def _reset_transcription_widgets(boton_transcribir, progress_bar, spinner, frame_progress):
    boton_transcribir.configure(text="🎙️   Transcribir")
    progress_bar.configure(value=0)
    progress_bar.pack_forget()
    if spinner:
        spinner.stop()
        spinner.pack_forget()
    if frame_progress:
        frame_progress.pack_forget()


def iniciar_transcripcion_thread(
    lista_archivos,
    text_area,
    archivo_procesando,
    lista_archivos_paths,
    transcripcion_resultado,
    progress_bar,
    ventana,
    boton_transcribir,
    combobox_idioma_entrada,
    combobox_idioma_salida,
    diarizar_var=None,
    marcas_tiempo_var=None,
    spinner=None,
    frame_progress=None,
    on_file_done=None,
):
    from infrastructure.audio.reproductor import reproductor

    if reproductor.reproduciendo:
        show_warning(
            ventana,
            "Advertencia",
            "Hay una reproduccion en curso. Por favor, detenga la reproduccion antes de transcribir.",
        )
        return

    seleccion = lista_archivos.curselection()
    if not seleccion:
        show_warning(ventana, "Advertencia", "Seleccione un archivo de audio para transcribir.")
        config.transcripcion_en_curso = False
        return

    if config.transcripcion_activa:
        config.transcripcion_activa = False
        config.transcripcion_en_curso = False
        _reset_transcription_widgets(boton_transcribir, progress_bar, spinner, frame_progress)
        return

    idioma_entrada_val = combobox_idioma_entrada.get()
    idioma_salida_val = combobox_idioma_salida.get()
    diarizar_val = False
    timestamps_val = bool(marcas_tiempo_var.get()) if marcas_tiempo_var is not None else False

    config.transcripcion_activa = True
    config.transcripcion_en_curso = True
    boton_transcribir.configure(text="⏹   Detener")
    progress_bar["value"] = 0
    if frame_progress:
        frame_progress.pack(side=tk.TOP, fill=tk.X, pady=(10, 0))
    progress_bar.pack(pady=5, padx=60, fill=tk.X)
    if spinner:
        spinner.start()
        spinner.pack(side=tk.LEFT, padx=5)
    threading.Thread(
        target=iniciar_transcripcion,
        args=(
            lista_archivos,
            text_area,
            archivo_procesando,
            lista_archivos_paths,
            transcripcion_resultado,
            progress_bar,
            ventana,
            boton_transcribir,
            idioma_entrada_val,
            idioma_salida_val,
            diarizar_val,
            timestamps_val,
        ),
        kwargs={"spinner": spinner, "frame_progress": frame_progress, "on_file_done": on_file_done},
        daemon=True,
    ).start()


def procesar_audio(
    audio_file,
    idioma_entrada,
    translate,
    progress_bar,
    ventana,
    diarizar=False,
    status_cb=None,
    timestamps=False,
):
    """Transcribe a single file offline with faster-whisper."""
    filename = os.path.basename(audio_file)

    def progress_cb(fraction):
        def _update():
            progress_bar.configure(value=fraction * 100)
            if status_cb:
                status_cb(fraction)
        ventana.after(0, _update)

    def should_continue():
        return config.transcripcion_activa

    if timestamps:
        segments = config.transcription_service.transcribe_file_segments(
            audio_file,
            language=idioma_entrada,
            translate=translate,
            progress_cb=progress_cb,
            should_continue=should_continue,
        )
        parts = [f"[{format_time(start)} - {format_time(end)}] {text}" for start, end, text in segments]
        transcripcion_final = "\n".join(parts)
    else:
        transcripcion_final = config.transcription_service.transcribe_file(
            audio_file,
            language=idioma_entrada,
            translate=translate,
            progress_cb=progress_cb,
            should_continue=should_continue,
        )

    if not transcripcion_final:
        transcripcion_final = "No se pudo transcribir ninguna parte del audio."

    palabras, inaudibles = contar_palabras_y_inaudibles(transcripcion_final)
    return {
        "filename": filename,
        "archivo": audio_file,
        "transcripcion": transcripcion_final,
        "inaudibles": inaudibles,
        "palabras": palabras,
    }


def iniciar_transcripcion(
    lista_archivos,
    text_area,
    archivo_procesando,
    lista_archivos_paths,
    transcripcion_resultado,
    progress_bar,
    ventana,
    boton_transcribir,
    idioma_entrada_val,
    idioma_salida_val,
    diarizar_val=False,
    timestamps_val=False,
    spinner=None,
    frame_progress=None,
    on_file_done=None,
):
    seleccion = lista_archivos.curselection()
    if not seleccion:
        show_warning(
            ventana,
            "Advertencia",
            "Por favor, seleccione al menos un archivo para transcribir.",
        )
        return

    diarizar = False
    archivos_seleccionados = [lista_archivos.get(i) for i in seleccion]
    total_archivos = len(archivos_seleccionados)

    idioma_entrada = idiomas[idioma_entrada_val]
    idioma_salida = idiomas[idioma_salida_val]

    # Offline translation: Whisper's translate task only targets English.
    translate = idioma_salida == "en" and idioma_entrada != "en"
    if (
        idioma_salida is not None
        and idioma_salida != "en"
        and idioma_salida != idioma_entrada
    ):
        show_info(
            ventana,
            "Traduccion offline",
            "La traduccion offline solo soporta ingles como destino. "
            "El audio se transcribira en su idioma original.",
        )

    config.transcripcion_activa = True
    config.transcripcion_en_curso = True
    ventana.after(0, lambda: boton_transcribir.configure(text="⏹   Detener"))

    if config.transcription_service._model is None:
        archivo_procesando.set("Cargando modelo de transcripcion (solo la primera vez)...")
        try:
            config.transcription_service._get_model()
        except Exception as e:
            logger.error(f"Error al cargar el modelo: {str(e)}")

    for index, archivo in enumerate(archivos_seleccionados):
        if not config.transcripcion_activa:
            break

        audio_file = next(
            key for key, value in lista_archivos_paths.items() if value == archivo
        )

        record = config.repository.get(audio_file)
        if record:
            respuesta = _ask_on_main_thread(
                ventana,
                "Transcripción Guardada",
                f"El archivo '{archivo}' ya tiene una transcripción en el historial.\n\n"
                "¿Querés cargar la transcripción guardada?\n"
                "- Seleccioná SÍ para cargarla al instante.\n"
                "- Seleccioná NO para volver a transcribirla desde cero.\n"
                "- Seleccioná CANCELAR para abortar el proceso.",
            )
            if respuesta is True:
                nuevo_texto = (
                    f"Transcripcion de {archivo} (Historial guardado): \n"
                    f"{record.transcription}\n\n"
                )
                ventana.after(0, lambda t=nuevo_texto: (
                    text_area.insert(tk.END, t),
                    text_area.see(tk.END),
                ))
                frac = ((index + 1) / total_archivos) * 100
                ventana.after(0, lambda v=frac: progress_bar.configure(value=v))
                continue
            elif respuesta is None:
                break

        archivo_procesando.set(f"Procesando: {archivo} ({index + 1}/{total_archivos})")
        logger.info(f"Procesando archivo: {audio_file}")
        _t_transcribe_start = None

        def status_cb(fraction):
            nonlocal _t_transcribe_start
            pct = int(fraction * 100)
            if fraction > 0.1001 and _t_transcribe_start is None:
                _t_transcribe_start = time.time()
            if _t_transcribe_start is not None and fraction > 0.1001:
                audio_fraction = min(1.0, (fraction - 0.1) / 0.8)
                if audio_fraction > 0.02:
                    elapsed_transcribing = time.time() - _t_transcribe_start
                    remaining = (elapsed_transcribing / audio_fraction) * (1.0 - audio_fraction)
                    if remaining > 120:
                        eta = f"~{int(remaining // 60)} min"
                    elif remaining > 60:
                        eta = "~1 min"
                    else:
                        eta = f"~{int(remaining)} seg"
                else:
                    eta = "calculando..."
            else:
                eta = "cargando..."
            archivo_procesando.set(f"Transcribiendo {pct}% ({eta}): {archivo} ({index + 1}/{total_archivos})")

        try:
            resultado = procesar_audio(
                audio_file, idioma_entrada, translate, progress_bar, ventana, diarizar, status_cb, timestamps=timestamps_val
            )
            if config.transcripcion_activa:
                nuevo_texto = (
                    f"Transcripcion de {archivo}: \n{resultado['transcripcion']}\n\n"
                    f"Palabras: {resultado['palabras']}\n\n"
                )
                ventana.after(0, lambda t=nuevo_texto: (
                    text_area.insert(tk.END, t),
                    text_area.see(tk.END),
                ))
                saved_path = config.repository.save(
                    TranscriptionRecord(
                        file_path=audio_file,
                        file_name=resultado["filename"],
                        duration=archivo.split("(")[-1].replace(")", "").strip(),
                        transcription=resultado["transcripcion"],
                        summary="",
                        language=idioma_entrada or "",
                    )
                )
                if on_file_done:
                    ventana.after(0, lambda fp=saved_path: on_file_done(fp))
            frac = ((index + 1) / total_archivos) * 100
            ventana.after(0, lambda v=frac: progress_bar.configure(value=v))
        except Exception as e:
            _show_error_on_main_thread(
                ventana,
                "Error",
                report_error(
                    f"Procesar {archivo}", e, f"No se pudo procesar el archivo {archivo}."
                ),
            )

        if not config.transcripcion_activa:
            break

    archivo_procesando.set("")

    if config.transcripcion_activa:
        _show_info_on_main_thread(
            ventana,
            "Informacion", f"Transcripcion completa para {total_archivos} archivo(s)."
        )

    ventana.after(
        0,
        lambda: _reset_transcription_widgets(boton_transcribir, progress_bar, spinner, frame_progress),
    )
    config.transcripcion_activa = False
    config.transcripcion_en_curso = False
