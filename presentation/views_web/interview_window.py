"""Ventana pywebview de la Entrevista.

Abre ``interview.html`` en una ventana WebView2 propia y conecta un
``InterviewBridge`` como ``js_api``. ``webview.start()`` bloquea, así que corre
en un hilo daemon: la ventana principal de Tk sigue con su mainloop en el hilo
principal y la UI web se comunica con el bridge vía ``poll()``.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from config import logger

from .interview_bridge import InterviewBridge


def _template_path() -> Path:
    if getattr(sys, "frozen", False):
        return (
            Path(sys._MEIPASS)  # type: ignore[attr-defined]
            / "presentation"
            / "views_web"
            / "templates"
            / "interview.html"
        )
    return Path(__file__).parent / "templates" / "interview.html"


class InterviewWindow:
    """Ciclo de vida de la ventana de entrevista (una instancia por app)."""

    def __init__(self) -> None:
        self._bridge: InterviewBridge | None = None
        self._window = None
        self._thread: threading.Thread | None = None
        self._open_lock = threading.Lock()

    def open(self) -> None:
        with self._open_lock:
            if self._window is not None:
                return
            bridge = InterviewBridge()
            self._bridge = bridge
            self._thread = threading.Thread(
                target=self._run,
                args=(bridge,),
                daemon=True,
                name="interview-webview",
            )
            self._thread.start()

    def _run(self, bridge: InterviewBridge) -> None:
        # Import diferido: webview arrastra WebView2/pythonnet y solo hace falta
        # cuando el usuario abre la vista, no en el arranque de la app.
        import webview

        self._window = webview.create_window(
            "Auditext · Entrevista",
            url=str(_template_path()),
            js_api=bridge,
            width=1100,
            height=760,
            min_size=(860, 600),
        )
        webview.start()  # bloquea hasta que la ventana se cierra
        bridge.shutdown()
        self._window = None
        self._bridge = None

    def stop(self) -> None:
        """Detiene la sesión y cierra la ventana (cierre de la app)."""
        bridge = self._bridge
        if bridge is not None:
            bridge.shutdown()
        window = self._window
        if window is not None:
            try:
                window.destroy()
            except Exception as exc:
                logger.debug("No se pudo cerrar la ventana de entrevista: %s", exc)

    @property
    def is_open(self) -> bool:
        return self._window is not None

    @property
    def bridge(self) -> InterviewBridge | None:
        return self._bridge
