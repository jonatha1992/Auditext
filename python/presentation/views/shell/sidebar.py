"""Barra lateral de navegación, estado activo y colapso del shell."""

from __future__ import annotations

import tkinter as tk
import customtkinter as ctk

from design.tokens import FUENTES, ICONOS, RADIO
from ..iconos import (
    AJUSTES, BOMBILLA, CARPETA, ENTREVISTA, HISTORIAL, MICROFONO, PAGINA, icono,
)
from ..tooltip import Tooltip
from .theme import COLOR_MUTED, COLOR_PANEL_LIGHT, COLOR_SIDEBAR, P

NAV_ITEMS = {
    "archivos": (CARPETA, "Archivos"),
    "envivo": (MICROFONO, "En vivo"),
    "entrevista": (ENTREVISTA, "Entrevista"),
    "resolver": (BOMBILLA, "Resolver"),
    "microfono": (MICROFONO, "Probar micrófono"),
    "diligencia": (PAGINA, "Diligencia"),
    "historial": (HISTORIAL, "Historial"),
    "ajustes": (AJUSTES, "Ajustes"),
}

_NAV_TOOLTIPS = {
    "archivos": "Transcribí archivos de audio (MP3, WAV, M4A, FLAC) a texto de forma offline.",
    "envivo": "Transcribí en tiempo real lo que reproduce el sistema o el micrófono.",
    "entrevista": "Seguí la conversación y recibí ayuda para responder con fluidez.",
    "resolver": "Resolvé preguntas, prepará un examen oral o practicá oralmente con profesor IA según tu material.",
    "microfono": "Probá señal, reproducción y transcripción antes de una sesión oral.",
    "diligencia": "Clasificá audios B-*, sugerí con reglas/Ollama, corregí turnos A/B y exportá el informe Word.",
    "historial": "Revisá, buscá y exportá transcripciones guardadas anteriormente.",
    "ajustes": "Configuración de la app: base de datos, modelo, carpetas.",
}


def build_sidebar(ventana, on_switch):
    sidebar_frame = ctk.CTkFrame(
        ventana, width=208, corner_radius=0, fg_color=COLOR_SIDEBAR, border_width=0
    )
    sidebar_frame.pack(side=tk.LEFT, fill=tk.Y)
    sidebar_frame.pack_propagate(False)

    logo_frame = ctk.CTkFrame(sidebar_frame, fg_color="transparent")
    logo_frame.pack(fill=tk.X, pady=(24, 28), padx=12)

    label_logo = ctk.CTkLabel(
        logo_frame, text="AudioText", font=(FUENTES[0], 20, "bold"), text_color=P.accent
    )
    label_logo.pack(side=tk.LEFT, padx=(8, 0))

    btn_toggle_sidebar = ctk.CTkButton(
        logo_frame,
        text="",
        font=(ICONOS, 15),
        fg_color="transparent",
        text_color=COLOR_MUTED,
        hover_color=COLOR_PANEL_LIGHT,
        width=32,
        height=32,
        corner_radius=6,
    )
    btn_toggle_sidebar.pack(side=tk.RIGHT)

    nav: dict[str, ctk.CTkButton] = {}

    def pintar_nav(activo: str) -> None:
        for clave, btn in nav.items():
            glifo, _ = NAV_ITEMS[clave]
            prendido = clave == activo
            btn.configure(
                fg_color=P.sel if prendido else "transparent",
                text_color=P.text if prendido else P.muted,
                image=icono(glifo, P.accent if prendido else P.muted, 16),
            )

    nav_buttons: list[ctk.CTkButton] = []
    for clave, (glifo, texto) in NAV_ITEMS.items():
        abajo = clave == "ajustes"
        btn = ctk.CTkButton(
            sidebar_frame,
            text=texto,
            image=icono(glifo, P.muted, 16),
            compound="left",
            font=(FUENTES[0], 13),
            fg_color="transparent",
            text_color=P.muted,
            hover_color=P.surface,
            anchor=tk.W,
            width=184,
            height=36,
            corner_radius=RADIO["control"],
            command=lambda c=clave: on_switch(c),
        )
        btn.pack(side=tk.BOTTOM if abajo else tk.TOP, fill=tk.X, padx=12, pady=2)
        nav[clave] = btn
        nav_buttons.append(btn)
        Tooltip(btn, _NAV_TOOLTIPS[clave])

    sidebar_collapsed = [False]

    def toggle_sidebar() -> None:
        colapsado = not sidebar_collapsed[0]
        sidebar_frame.configure(width=60 if colapsado else 208)
        for clave, btn in nav.items():
            _, texto = NAV_ITEMS[clave]
            if colapsado:
                btn.configure(text="", anchor=tk.CENTER, width=40)
            else:
                btn.configure(text=texto, anchor=tk.W, width=184)
            btn.pack_configure(padx=8 if colapsado else 12)
        if colapsado:
            label_logo.pack_forget()
            btn_toggle_sidebar.pack_forget()
            btn_toggle_sidebar.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
            btn_toggle_sidebar.configure(width=36)
        else:
            btn_toggle_sidebar.pack_forget()
            label_logo.pack(side=tk.LEFT, padx=(8, 0))
            btn_toggle_sidebar.pack(side=tk.RIGHT)
            btn_toggle_sidebar.configure(width=32)
        sidebar_collapsed[0] = colapsado

    btn_toggle_sidebar.configure(command=toggle_sidebar)
    return sidebar_frame, pintar_nav, nav_buttons
