"""Ventana principal y navegación entre vistas de AudioText."""

from __future__ import annotations

import tkinter as tk
import customtkinter as ctk

import config
from infrastructure.repositories.sqlite_repository import SQLiteTranscriptionRepository
from infrastructure.services.onnx_transcriber import OfflineTranscriptionService
from .ajustes_frame import AjustesFrame
from .historial_frame import HistorialFrame
from .interview_frame import InterviewFrame
from .live_frame import LiveFrame
from .microphone_test_frame import MicrophoneTestFrame
from .shell.files_view import (
    activar_boton_borrar,
    borrar_y_actualizar,
    build_files_view,
)
from .shell.sidebar import build_sidebar
from .shell.theme import (
    COLOR_ACCENT,
    COLOR_ACCENT_HOVER,
    COLOR_BG,
    COLOR_BORDER,
    COLOR_MUTED,
    COLOR_PANEL,
    COLOR_PANEL_LIGHT,
    COLOR_SIDEBAR,
    COLOR_TEXT_FG,
    P,
    setup_theme as _setup_theme,
)

__all__ = [
    "COLOR_ACCENT",
    "COLOR_ACCENT_HOVER",
    "COLOR_BG",
    "COLOR_BORDER",
    "COLOR_MUTED",
    "COLOR_PANEL",
    "COLOR_PANEL_LIGHT",
    "COLOR_SIDEBAR",
    "COLOR_TEXT_FG",
    "P",
    "_setup_theme",
    "activar_boton_borrar",
    "borrar_y_actualizar",
    "centrar_ventana",
    "crear_interfaz",
]


def crear_interfaz(ventana):
    if config.repository is None:
        config.repository = SQLiteTranscriptionRepository(config.DB_PATH)
        config.repository.init_db()
    if config.transcription_service is None:
        config.transcription_service = OfflineTranscriptionService(model_size=config.MODEL_SIZE)

    ventana.geometry("1200x700")
    _setup_theme(ventana)

    diligencia_holder: list = []
    pintar_nav_ref: list = []

    def get_view_diligencia():
        if not diligencia_holder:
            from .diligencia_frame import DiligenciaFrame
            diligencia_holder.append(DiligenciaFrame(right_content))
        return diligencia_holder[0]

    def switch_view(view_name: str) -> None:
        view_archivos.pack_forget()
        view_envivo.pack_forget()
        view_resolver.pack_forget()
        view_microfono.pack_forget()
        if diligencia_holder:
            if view_name != "diligencia":
                diligencia_holder[0].stop_playback()
            diligencia_holder[0].pack_forget()
        view_historial.pack_forget()
        view_ajustes.pack_forget()

        if hasattr(view_historial, "_stop_history_playback"):
            view_historial._stop_history_playback()
        if view_name != "resolver" and (
            view_resolver.worker.is_running()
            or view_resolver.candidate_listener.is_running()
        ):
            view_resolver.finish_session()

        view_entrevista.pack_forget()
        pintar_nav_ref[0](view_name)

        if view_name == "archivos":
            view_archivos.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        elif view_name == "envivo":
            view_envivo.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            if hasattr(view_envivo, "refresh_devices"):
                view_envivo.refresh_devices()
        elif view_name == "entrevista":
            view_entrevista.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            view_entrevista.refresh_devices()
        elif view_name == "resolver":
            view_resolver.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            view_resolver.open_catalog()
            view_resolver.refresh_devices()
        elif view_name == "microfono":
            view_microfono.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            view_microfono.refresh_devices()
        elif view_name == "diligencia":
            get_view_diligencia().pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        elif view_name == "historial":
            view_historial.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            view_historial.load_history()
        elif view_name == "ajustes":
            view_ajustes.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            view_ajustes.refresh_db_stats()

    _, pintar_nav, nav_buttons = build_sidebar(ventana, switch_view)
    pintar_nav_ref.append(pintar_nav)

    right_content = ctk.CTkFrame(ventana, corner_radius=0, fg_color=COLOR_BG, border_width=0)
    right_content.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    view_archivos, files_widgets = build_files_view(ventana, right_content)
    view_envivo = LiveFrame(right_content)
    view_entrevista = InterviewFrame(right_content)
    view_resolver = InterviewFrame(right_content, fixed_mode="resolver")
    view_microfono = MicrophoneTestFrame(right_content)
    view_ajustes = AjustesFrame(right_content)
    view_historial = HistorialFrame(right_content)

    switch_view("archivos")

    return {
        **files_widgets,
        "live_frame": view_envivo,
        "microphone_test_frame": view_microfono,
        "get_diligencia_frame": get_view_diligencia,
        "switch_view": switch_view,
        "nav_buttons": nav_buttons,
        "historial_frame": view_historial,
    }


def centrar_ventana(ventana, ancho: int = 1200, alto: int = 700) -> None:
    ventana.update_idletasks()
    ancho_pantalla = ventana.winfo_screenwidth()
    alto_pantalla = ventana.winfo_screenheight()
    x = (ancho_pantalla // 2) - (ancho // 2)
    y = (alto_pantalla // 2) - (alto // 2)
    ventana.geometry(f"{ancho}x{alto}+{x}+{y}")
