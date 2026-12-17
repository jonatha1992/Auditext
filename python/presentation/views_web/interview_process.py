"""Proceso que hospeda la ventana de Entrevista (pywebview/WebView2).

``webview.start()`` exige el hilo principal del proceso que lo corre. Tk ya es
dueño del hilo principal de la app, así que la ventana web vive en su propio
proceso: un hilo secundario lanzaba ``WebViewException: pywebview must be run on
a main thread`` y la entrevista no se abría nunca.
"""

from __future__ import annotations

import sys
from pathlib import Path


def plantilla() -> Path:
    if getattr(sys, "frozen", False):
        return (
            Path(sys._MEIPASS)  # type: ignore[attr-defined]
            / "presentation"
            / "views_web"
            / "templates"
            / "interview.html"
        )
    return Path(__file__).parent / "templates" / "interview.html"


def ejecutar_entrevista() -> None:
    """Corre la ventana web en el hilo principal de este proceso."""
    import webview

    from .interview_bridge import InterviewBridge

    bridge = InterviewBridge()
    webview.create_window(
        "Auditext · Entrevista",
        url=str(plantilla()),
        js_api=bridge,
        width=1100,
        height=760,
        min_size=(860, 600),
    )
    try:
        webview.start()
    finally:
        bridge.shutdown()
