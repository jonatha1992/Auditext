"""Ventana pywebview de la Entrevista.

Abre ``interview.html`` en una ventana WebView2 propia con un ``InterviewBridge``
como ``js_api``. ``webview.start()`` necesita el hilo principal del proceso, así
que la ventana corre en un proceso aparte (``interview_process``): Tk conserva su
mainloop y la app sigue respondiendo mientras la entrevista está abierta.
"""

from __future__ import annotations

import multiprocessing as mp

from config import logger

from .interview_process import ejecutar_entrevista


class InterviewWindow:
    """Ciclo de vida de la ventana de entrevista (una instancia por app)."""

    def __init__(self) -> None:
        self._proc: mp.process.BaseProcess | None = None

    def open(self) -> None:
        if self.is_open:
            return
        self._proc = mp.get_context("spawn").Process(
            target=ejecutar_entrevista, name="interview-webview", daemon=True
        )
        self._proc.start()

    def stop(self) -> None:
        """Cierra la ventana (cierre de la app)."""
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=5)
            if proc.is_alive():
                logger.debug("La ventana de entrevista no terminó a tiempo")

    @property
    def is_open(self) -> bool:
        proc = self._proc
        return proc is not None and proc.is_alive()

    @property
    def bridge(self):
        """Sin bridge en este proceso: lo expone la ventana, no la app."""
        return None
