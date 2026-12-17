from __future__ import annotations

import sqlite3
import tkinter as tk
from collections.abc import Callable
from concurrent.futures import Future
from threading import Thread
from typing import TypeVar

import customtkinter as ctk

from design.tokens import FUENTES, OSCURO, RADIO
from infrastructure.services import notebooklm_service as nlm, resolver_import, resolver_material
from infrastructure.services.notebook_ingest import IngestResult
from infrastructure.services.notebooklm_sources import SourceError
from .app_dialog import FormDialog
from .button_styles import SECUNDARIO
from .interview_material_ui import NOTEBOOK_PLACEHOLDER, PROFILE_PLACEHOLDER, material_selector, notebook_choices

TITLE = 'Importar desde NotebookLM'
P = OSCURO
T = TypeVar('T')


class ResolverImportDialog(FormDialog):
    def __init__(self, parent: tk.Misc, on_import: Callable[[str, list[nlm.NotebookRef]], None]):
        super().__init__(parent, TITLE)
        self._on_import = on_import
        self._pending: str | None = None
        self._profiles: dict[str, nlm.ProfileRef] = {}
        self._notebooks: dict[str, nlm.NotebookRef] = {}
        self._catalog_profile: str | None = None
        self._selected: str | None = None

        card = ctk.CTkFrame(self, fg_color=P.surface, corner_radius=RADIO['panel'], border_color=P.line, border_width=1)
        card.pack(fill=tk.BOTH, expand=True, padx=24, pady=(0, 8))
        _, self.profile_combo = material_selector(card, 'CUENTA', PROFILE_PLACEHOLDER, self._choose_profile, account=True)
        _, self.notebook_combo = material_selector(card, 'MATERIA', NOTEBOOK_PLACEHOLDER, self._choose_notebook)
        self.status = ctk.CTkLabel(card, text='', font=(FUENTES[0], 10), text_color=P.muted,
                                   justify=tk.LEFT, wraplength=340, anchor=tk.W)
        self.status.pack(fill=tk.X, padx=12, pady=(7, 10))
        actions = ctk.CTkFrame(self, fg_color='transparent')
        actions.pack(fill=tk.X, padx=24, pady=(8, 20))
        self.import_button = ctk.CTkButton(actions, text='Importar', height=28, command=self._import, **SECUNDARIO)
        self.import_button.pack(side=tk.LEFT)
        self.close_button = ctk.CTkButton(actions, text='Cerrar', height=28, command=self._close, **SECUNDARIO)
        self.close_button.pack(side=tk.RIGHT)
        self.protocol('WM_DELETE_WINDOW', self._close)
        self.bind('<Escape>', lambda _event: self._close())
        self.present(parent, 420, 310, modal=False)
        self._run(nlm.list_profiles, self._show_profiles, 'Buscando cuentas de NotebookLM…',
                  'No se pudieron cargar las cuentas de NotebookLM.')

    def _close(self) -> None:
        if self._pending is None:
            self.destroy()

    def destroy(self) -> None:
        if self._pending is not None:
            self.after_cancel(self._pending)
        super().destroy()

    def _controls(self, busy: bool = False) -> None:
        self.profile_combo.configure(state='normal' if not busy and self._profiles else 'disabled')
        self.notebook_combo.configure(state='normal' if not busy and self._notebooks else 'disabled')
        self.import_button.configure(state='normal' if not busy and self._selected else 'disabled')
        self.close_button.configure(state='disabled' if busy else 'normal')

    def _run(self, work: Callable[[], T], apply: Callable[[T], None], loading: str, failure: str) -> None:
        result: Future[T] = Future()

        def worker() -> None:
            try:
                result.set_result(work())
            except Exception as exc:
                result.set_exception(exc)

        def poll() -> None:
            if not result.done():
                self._pending = self.after(35, poll)
                return
            self._pending = None
            try:
                value = result.result()
            except (ValueError, OSError, sqlite3.Error, nlm.NotebookLMError, SourceError):
                self.status.configure(text=failure, text_color=P.danger)
            else:
                apply(value)
            finally:
                self._controls(self._pending is not None)

        self.status.configure(text=loading, text_color=P.muted)
        self._controls(busy=True)
        self._pending = self.after(35, poll)
        Thread(target=worker, daemon=True).start()

    def _show_profiles(self, profiles: list[nlm.ProfileRef]) -> None:
        self._profiles = {ref.label: ref for ref in profiles}
        self.profile_combo.configure(values=self._profiles)
        self.status.configure(text='Elegí una cuenta.' if profiles else 'No hay cuentas conectadas a NotebookLM.')

    def _choose_profile(self, label: str) -> None:
        if self._pending is not None or label not in self._profiles:
            return
        profile = self._profiles[label].name
        self._catalog_profile = None
        self._notebooks = {}
        self._selected = None
        self.notebook_combo.set(NOTEBOOK_PLACEHOLDER)
        self.notebook_combo.configure(values=[])

        def show(notebooks: list[nlm.NotebookRef]) -> None:
            self._catalog_profile = profile
            self._notebooks = notebook_choices(notebooks)
            self.notebook_combo.configure(values=self._notebooks)
            self.status.configure(text='Elegí la materia.' if notebooks else 'La cuenta no tiene materias.')

        self._run(lambda: nlm.list_notebooks(profile=profile), show, 'Consultando materias de NotebookLM…',
                  'No se pudieron cargar las materias de la cuenta.')

    def _choose_notebook(self, label: str) -> None:
        if self._pending is not None or label not in self._notebooks:
            return
        self._selected = label
        self.status.configure(text='Importá el material para usarlo sin conexión.', text_color=P.muted)
        self._controls()

    def _import(self) -> None:
        account = self._profiles.get(self.profile_combo.get())
        if (self._pending is not None or account is None or account.name != self._catalog_profile
                or self.notebook_combo.get() != self._selected or self._selected is None):
            return
        profile = account.name
        ref = self._notebooks[self._selected]
        catalog = tuple(self._notebooks.values())

        def work() -> tuple[IngestResult, list[nlm.NotebookRef]]:
            result = resolver_import.import_notebook(profile, ref.id, ref.title, catalog_profile=profile, catalog=catalog)
            return result, resolver_material.local_subjects(profile) if result['chunks'] else []

        def show(imported: tuple[IngestResult, list[nlm.NotebookRef]]) -> None:
            result, subjects = imported
            if subjects:
                self._on_import(profile, subjects)
            message = (f"Descargadas: {result['fetched']} · Reutilizadas: {result['reused']}\n"
                       f"Con errores: {result['failed']} · Conservadas: {result['retained']}\n"
                       f"Fuentes disponibles: {result['available']} · Pasajes: {result['chunks']}")
            self.status.configure(text=message, text_color=P.warn if result['failed'] else P.muted)

        self._run(work, show, 'Importando material…', 'No se pudo importar el material. Volvé a intentarlo.')
