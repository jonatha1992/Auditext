"""Acciones de resumen IA, copia, exportación, renombrado y borrado en Historial."""

from __future__ import annotations

import threading
import tkinter as tk
import customtkinter as ctk

import config
from infrastructure.services import summarizer
from presentation.controllers.funcionalidad import (
    es_archivo_multimedia_exportable,
    exportar_audio,
    exportar_resumen,
    exportar_transcripcion,
)
from ..app_dialog import (
    ask_export_choice,
    ask_input,
    ask_yes_no,
    show_error,
    show_info,
    show_warning,
)
from .theme import P


def update_summary_ui(frame) -> None:
    if not frame.selected_record:
        return

    summary = (frame.selected_record.get("summary") or "").strip()
    frame.txt_summary.pack_forget()
    frame.no_summary_frame.pack_forget()
    frame.summary_indicator.pack_forget()

    if summary:
        frame.txt_summary.pack(fill=tk.BOTH, expand=True)
        frame.txt_summary.configure(state="normal")
        frame.txt_summary.delete("1.0", tk.END)
        frame.txt_summary.insert("1.0", summary)
        frame.txt_summary.configure(state="disabled")
        frame.btn_copy_summary.configure(state="normal")

        lines = [
            ln.strip()
            for ln in summary.split("\n")
            if ln.strip()
            and (ln.strip().startswith("-") or ln.strip().startswith("•") or ln.strip().startswith("**"))
        ]
        count = len(lines) if lines else max(1, len([p for p in summary.split("\n\n") if p.strip()]))
        plural = "s" if count != 1 else ""
        frame.label_indicator_text.configure(text=f"Generado  -  {count} punto{plural} clave")
        frame.summary_indicator.pack(fill=tk.X, pady=(0, 10))
    else:
        frame.no_summary_frame.pack(fill=tk.BOTH, expand=True)
        frame.btn_copy_summary.configure(state="disabled")


def generate_summary(frame) -> None:
    if not frame.selected_record:
        return

    text = frame.txt_transcription.get("1.0", tk.END).strip()
    if not text:
        show_warning(frame, "Advertencia", "No hay texto transcrito para resumir.")
        return

    if not summarizer.is_configured():
        show_info(
            frame,
            "Resumen no configurado",
            "Falta una clave Gemini o NVIDIA. Crea un archivo .env en la raíz del proyecto "
            "con tu clave para habilitar el resumen.",
        )
        return

    frame.label_no_summary.pack_forget()
    frame.btn_gen_summary_inline.pack_forget()
    frame.spinner.pack(pady=40)
    frame.spinner.start()
    frame.set_status("Resumiendo con IA...")
    threading.Thread(target=frame._run_summary_thread, args=(text,), daemon=True).start()


def run_summary_thread(frame, text: str) -> None:
    try:
        summary = summarizer.summarize(text)
        frame.after(0, lambda s=summary: frame._summary_success(s))
    except Exception as exc:
        err_msg = str(exc)
        frame.after(0, lambda msg=err_msg: frame._summary_failed(msg))


def _restore_summary_controls(frame) -> None:
    frame.spinner.stop()
    frame.spinner.pack_forget()
    frame.label_no_summary.pack(pady=(20, 8), padx=20)
    frame.btn_gen_summary_inline.pack(pady=(0, 20))


def summary_success(frame, summary: str) -> None:
    _restore_summary_controls(frame)
    if frame.selected_record:
        file_path = frame.selected_record["file_path"]
        record = config.repository.get(file_path)
        if record:
            record.summary = summary
            config.repository.save(record)
        frame.selected_record["summary"] = summary
        for rec in frame.records:
            if rec["file_path"] == file_path:
                rec["summary"] = summary
                break
        frame.update_summary_ui()
        frame.set_status("¡Resumen listo!")
        show_info(frame, "Éxito", "El resumen de IA fue generado correctamente.")
    else:
        frame.set_status("")


def summary_failed(frame, err_msg: str) -> None:
    _restore_summary_controls(frame)
    frame.set_status("Error al resumir")
    show_error(frame, "Error de Resumen IA", f"No se pudo completar el resumen:\n\n{err_msg}")


def copy_transcription(frame) -> None:
    text = frame.txt_transcription.get("1.0", tk.END).strip()
    if text:
        frame.clipboard_clear()
        frame.clipboard_append(text)
        frame.show_toast("Transcripción copiada")


def copy_summary(frame) -> None:
    try:
        text = frame.txt_summary.get("1.0", tk.END).strip()
    except tk.TclError:
        text = ""
    if text:
        frame.clipboard_clear()
        frame.clipboard_append(text)
        frame.show_toast("Resumen copiado")


def export_transcription(frame) -> None:
    if not frame.selected_record:
        return

    record = frame.selected_record
    file_path = record.get("file_path", "")
    text = frame.txt_transcription.get("1.0", tk.END).strip()
    summary = (record.get("summary") or "").strip()

    available = []
    if text:
        available.append(("transcript", "Transcripción / subtítulos", "", P.accent))
    if summary:
        available.append(("summary", "Resumen", "", P.warn))
    if es_archivo_multimedia_exportable(file_path):
        available.append(("audio", "Audio", "", P.accent))

    if not available:
        show_warning(frame, "Exportar", "No hay contenido disponible para exportar en este registro.")
        return

    choice = ask_export_choice(frame, available)
    if not choice:
        return
    if choice == "transcript":
        exportar_transcripcion(text)
    elif choice == "summary":
        exportar_resumen(summary, parent=frame)
    elif choice == "audio":
        exportar_audio(file_path, parent=frame)


def rename_record(frame) -> None:
    if not frame.selected_record:
        return
    current_name = frame.selected_record.get("file_name", "")
    new_name = ask_input(frame, "Renombrar transcripción", "Nuevo nombre:", current_name)
    if not new_name or new_name == current_name:
        return

    file_path = frame.selected_record["file_path"]
    if config.repository.rename(file_path, new_name):
        frame.selected_record["file_name"] = new_name
        for rec in frame.records:
            if rec["file_path"] == file_path:
                rec["file_name"] = new_name
                break
        card = frame._card_widgets[frame._selected_idx]
        for child in card.winfo_children():
            if isinstance(child, ctk.CTkLabel):
                child.configure(text=f"  {new_name}")
                break
        frame.label_detail_title.configure(text=new_name)
        frame.show_toast("Nombre actualizado")
    else:
        show_error(frame, "Error", "No se pudo renombrar el registro.")


def delete_record(frame) -> None:
    if not frame.selected_record:
        return
    confirm = ask_yes_no(
        frame,
        "Confirmar eliminación",
        f"¿Estás seguro de que querés borrar la transcripción de "
        f"'{frame.selected_record['file_name']}' del historial?\n\n"
        "Esta acción no eliminará tu archivo de audio, solo el registro guardado.",
    )
    if confirm:
        try:
            config.repository.delete(frame.selected_record["file_path"])
            frame.show_toast("Registro eliminado")
            frame.load_history()
        except Exception as exc:
            show_error(frame, "Error", f"No se pudo eliminar el registro: {exc}")
