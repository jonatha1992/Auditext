"""Tarjeta de reproducción de audio, barra de progreso y atajos de teclado."""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk
import customtkinter as ctk
import pygame

from config import logger
from design.tokens import FUENTES, ICONOS, RADIO
from infrastructure.audio.reproductor import (
    adelantar,
    detener_reproduccion,
    pausar_reanudar,
    reproducir,
    reproductor,
    retroceder,
)
from ..tooltip import Tooltip
from .theme import (
    COLOR_ACCENT,
    COLOR_ACCENT_HOVER,
    COLOR_BORDER,
    COLOR_MUTED,
    COLOR_PANEL,
    COLOR_PANEL_LIGHT,
    COLOR_TEXT_FG,
    P,
)


def build_player_card(ventana, view_archivos, lista_archivos, lista_archivos_paths) -> dict:
    card_reproductor = ctk.CTkFrame(
        view_archivos,
        fg_color=COLOR_PANEL,
        corner_radius=RADIO["panel"],
        border_color=COLOR_BORDER,
        border_width=1,
    )
    card_reproductor.pack(side=tk.TOP, fill=tk.X, padx=24, pady=6)

    frame_slider = ctk.CTkFrame(card_reproductor, fg_color="transparent")
    slider_progreso = ttk.Scale(
        frame_slider,
        from_=0,
        to=100,
        orient=tk.HORIZONTAL,
        style="ProgressScale.Horizontal.TScale",
    )
    slider_arrastrando = [False]

    frame_reproduccion = ctk.CTkFrame(card_reproductor, fg_color="transparent")
    frame_reproduccion.pack(side=tk.TOP, fill=tk.X, padx=16, pady=12)

    boton_reproducir = ctk.CTkButton(
        frame_reproduccion,
        text="",
        font=(ICONOS, 13),
        fg_color=COLOR_ACCENT,
        text_color=P.text,
        hover_color=COLOR_ACCENT_HOVER,
        width=36,
        height=36,
        corner_radius=18,
        command=lambda: reproducir(
            lista_archivos,
            lista_archivos_paths,
            boton_pausar_reanudar,
            label_reproduccion,
            label_tiempo,
            boton_adelantar,
            boton_retroceder,
            slider_progreso=slider_progreso,
            slider_arrastrando=slider_arrastrando,
            frame_slider=frame_slider,
        ),
    )
    boton_reproducir.pack(side=tk.LEFT)

    boton_retroceder = ctk.CTkButton(
        frame_reproduccion,
        text="⏪",
        font=(FUENTES[0], 12),
        fg_color="transparent",
        text_color=COLOR_TEXT_FG,
        hover_color=COLOR_PANEL_LIGHT,
        width=36,
        height=36,
        corner_radius=18,
        state="disabled",
        command=lambda: retroceder(label_tiempo),
    )
    boton_retroceder.pack(side=tk.LEFT, padx=(6, 0))

    boton_pausar_reanudar = ctk.CTkButton(
        frame_reproduccion,
        text="",
        font=(ICONOS, 12),
        fg_color="transparent",
        text_color=COLOR_TEXT_FG,
        hover_color=COLOR_PANEL_LIGHT,
        width=36,
        height=36,
        corner_radius=18,
        state="disabled",
        command=lambda: pausar_reanudar(
            boton_pausar_reanudar,
            label_reproduccion,
            label_tiempo,
            boton_adelantar,
            boton_retroceder,
            slider_progreso=slider_progreso,
            slider_arrastrando=slider_arrastrando,
        ),
    )
    boton_pausar_reanudar.pack(side=tk.LEFT, padx=(6, 0))

    boton_adelantar = ctk.CTkButton(
        frame_reproduccion,
        text="⏩",
        font=(FUENTES[0], 12),
        fg_color="transparent",
        text_color=COLOR_TEXT_FG,
        hover_color=COLOR_PANEL_LIGHT,
        width=36,
        height=36,
        corner_radius=18,
        state="disabled",
        command=lambda: adelantar(label_tiempo),
    )
    boton_adelantar.pack(side=tk.LEFT, padx=(6, 0))

    boton_detener = ctk.CTkButton(
        frame_reproduccion,
        text="",
        font=(ICONOS, 12),
        fg_color="transparent",
        text_color=COLOR_TEXT_FG,
        hover_color=COLOR_PANEL_LIGHT,
        width=36,
        height=36,
        corner_radius=18,
        command=lambda: detener_reproduccion(
            boton_pausar_reanudar,
            label_reproduccion,
            label_tiempo,
            boton_adelantar,
            boton_retroceder,
            slider_progreso=slider_progreso,
            frame_slider=frame_slider,
        ),
    )
    boton_detener.pack(side=tk.LEFT, padx=(6, 0))

    label_reproduccion = ctk.CTkLabel(
        frame_reproduccion, text="", font=(FUENTES[0], 11), text_color=COLOR_MUTED
    )
    label_reproduccion.pack(side=tk.LEFT, padx=(16, 6))

    label_tiempo = ctk.CTkLabel(
        frame_reproduccion, text="00:00 / 00:00", font=(FUENTES[0], 11), text_color=COLOR_TEXT_FG
    )
    label_tiempo.pack(side=tk.LEFT)

    Tooltip(boton_reproducir, "Reproducí el archivo de audio seleccionado en la lista.")
    Tooltip(boton_retroceder, "Retrocedé 5 segundos en la reproducción.")
    Tooltip(boton_pausar_reanudar, "Pausá o reanudá la reproducción.")
    Tooltip(boton_adelantar, "Avanzá 5 segundos en la reproducción.")
    Tooltip(boton_detener, "Detené la reproducción y volvé al inicio.")
    Tooltip(label_tiempo, "Tiempo actual / duración total del audio.")

    def iniciar_arrastre(_event) -> None:
        slider_arrastrando[0] = True

    def finalizar_arrastre(_event) -> None:
        slider_arrastrando[0] = False
        if reproductor.audio_actual:
            nuevo_tiempo = slider_progreso.get()
            reproductor.posicion_actual = nuevo_tiempo
            if reproductor.reproduciendo:
                if pygame.mixer.get_init():
                    try:
                        pygame.mixer.music.play(start=nuevo_tiempo)
                    except pygame.error:
                        logger.debug("No se pudo reposicionar el audio con pygame", exc_info=True)
                reproductor.tiempo_inicio = time.time() - nuevo_tiempo
            else:
                label_tiempo.configure(text=reproductor.obtener_tiempo_formateado())

    slider_progreso.bind("<ButtonPress-1>", iniciar_arrastre)
    slider_progreso.bind("<ButtonRelease-1>", finalizar_arrastre)

    def hotkey_play_pause(_event=None) -> None:
        if boton_pausar_reanudar.cget("state") == "normal":
            boton_pausar_reanudar.invoke()
        elif boton_reproducir.cget("state") == "normal":
            boton_reproducir.invoke()

    def hotkey_retroceder(_event=None) -> None:
        if boton_retroceder.cget("state") == "normal":
            boton_retroceder.invoke()

    def hotkey_adelantar(_event=None) -> None:
        if boton_adelantar.cget("state") == "normal":
            boton_adelantar.invoke()

    def toggle_fullscreen(_event=None):
        is_fs = ventana.attributes("-fullscreen")
        ventana.attributes("-fullscreen", not is_fs)
        return "break"

    ventana.bind("<Alt-p>", hotkey_play_pause)
    ventana.bind("<Alt-P>", hotkey_play_pause)
    ventana.bind("<Alt-Left>", hotkey_retroceder)
    ventana.bind("<Alt-Right>", hotkey_adelantar)
    ventana.bind("<F11>", toggle_fullscreen)

    return {
        "boton_reproducir": boton_reproducir,
        "boton_pausar_renaudar": boton_pausar_reanudar,
        "boton_detener": boton_detener,
        "label_reproduccion": label_reproduccion,
        "label_tiempo": label_tiempo,
        "frame_slider": frame_slider,
    }
