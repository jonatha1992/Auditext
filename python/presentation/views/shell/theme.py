"""Paleta de colores y estilos ttk compartidos del shell principal."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from design.tokens import OSCURO

P = OSCURO

COLOR_BG = P.bg
COLOR_SIDEBAR = P.sidebar
COLOR_PANEL = P.surface
COLOR_PANEL_LIGHT = P.surface
COLOR_TEXT_FG = P.text
COLOR_MUTED = P.muted
COLOR_ACCENT = P.accent
COLOR_ACCENT_HOVER = P.accent_hover
COLOR_BORDER = P.line


def setup_theme(ventana) -> None:
    try:
        ventana.configure(fg_color=COLOR_BG)
    except tk.TclError:
        ventana.configure(bg=COLOR_BG)
    style = ttk.Style(ventana)
    try:
        style.theme_use("clam")
    except tk.TclError:
        return

    style.configure(
        "Archivos.Horizontal.TProgressbar",
        background=COLOR_ACCENT,
        troughcolor=COLOR_PANEL_LIGHT,
        borderwidth=0,
    )
    style.configure(
        "ProgressScale.Horizontal.TScale",
        background=COLOR_PANEL,
        troughcolor=P.sunken,
        slidercolor=COLOR_ACCENT,
        borderwidth=0,
    )
