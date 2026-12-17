"""Gestión de cuentas, materias y sincronización de NotebookLM y fuentes de contexto."""

from __future__ import annotations

import threading

import config
from config import logger
from design.tokens import OSCURO
from infrastructure.services import notebooklm_service
from presentation.views.interview.constants import (
    NOTEBOOK_PLACEHOLDER,
    NOTEBOOK_PROFILE_SETTING_KEY,
    NOTEBOOK_TITLE_SETTING_KEY,
    PROFILE_PLACEHOLDER,
    notebook_id_setting_key,
)
from presentation.views.interview_material_ui import notebook_choices

P = OSCURO


class NotebookController:
    """Controla el catálogo de NotebookLM, sincronización y estado de disponibilidad."""

    def __init__(self, frame) -> None:
        self.frame = frame

    def _blocked_in_resolver(self) -> bool:
        return (
            getattr(self.frame, "_fixed_mode", None) == "resolver"
            and getattr(self.frame, "_current_mode", None) != "practica_oral"
        )

    def mark_connected(self, conectado: bool) -> None:
        frame = self.frame
        if not hasattr(frame, "notebook_conn_label"):
            return
        frame.notebook_conn_label.configure(
            text="● Conectado" if conectado else "○ Sin conectar",
            text_color=P.accent if conectado else P.muted,
        )
        frame.notebook_login_button.configure(
            text="Cambiar cuenta" if conectado else "Conectar"
        )

    def login(self) -> None:
        frame = self.frame
        if self._blocked_in_resolver():
            return
        try:
            notebooklm_service.launch_login(frame._active_profile)
        except Exception as exc:
            frame._set_notebook_status(str(exc), P.danger)
            return
        frame._set_notebook_status(
            "Completá el inicio de sesión y luego tocá «Actualizar materias».",
            P.accent,
        )

    def refresh_profiles(self) -> None:
        frame = self.frame
        if self._blocked_in_resolver():
            return
        frame._set_notebook_status("Buscando cuentas de NotebookLM…", P.accent, busy=True)

        def work():
            try:
                profiles = notebooklm_service.list_profiles()
            except Exception as exc:
                frame._schedule_ui(lambda message=str(exc): frame._set_notebook_status(message, P.danger))
                return
            frame._schedule_ui(lambda: apply(profiles))

        def apply(profiles):
            frame._profile_map = {profile.label: profile for profile in profiles}
            labels = list(frame._profile_map)
            if not labels:
                frame.profile_combo.configure(values=[PROFILE_PLACEHOLDER])
                frame.profile_var.set(PROFILE_PLACEHOLDER)
                if hasattr(frame, "_mark_notebook_connected"):
                    frame._mark_notebook_connected(False)
                frame._set_notebook_status(
                    "No hay cuentas conectadas. Tocá «Conectar».", P.danger
                )
                return
            if hasattr(frame, "_mark_notebook_connected"):
                frame._mark_notebook_connected(True)
            frame.profile_combo.configure(values=labels)
            saved = frame._load_setting(NOTEBOOK_PROFILE_SETTING_KEY)
            chosen = next(
                (label for label, p in frame._profile_map.items() if p.name == saved),
                labels[0],
            )
            frame.profile_var.set(chosen)
            resolved = frame._profile_map[chosen].name
            if resolved != frame._active_profile:
                frame._active_profile = resolved
                frame._notebook_map = {}
                frame._deactivate_notebook_context()
                frame.notebook_combo.configure(values=[NOTEBOOK_PLACEHOLDER])
                frame.notebook_var.set(NOTEBOOK_PLACEHOLDER)
                frame._apply_context_source_state()
            frame._refresh_notebooks()

        threading.Thread(target=work, daemon=True).start()

    def on_profile_change(self, choice: str) -> None:
        frame = self.frame
        profile = frame._profile_map.get(choice)
        if profile is None or profile.name == frame._active_profile:
            return
        frame._active_profile = profile.name
        if config.repository is not None:
            try:
                config.repository.set_setting(NOTEBOOK_PROFILE_SETTING_KEY, profile.name)
            except Exception as exc:
                logger.exception("Failed saving NotebookLM profile: %s", exc)
        # El catálogo y la materia activa pertenecen a la cuenta anterior.
        frame._notebook_map = {}
        frame._deactivate_notebook_context()
        frame.notebook_combo.configure(values=[NOTEBOOK_PLACEHOLDER])
        frame.notebook_var.set(NOTEBOOK_PLACEHOLDER)
        frame._apply_context_source_state()
        frame._refresh_notebooks()

    def refresh_notebooks(self) -> None:
        frame = self.frame
        if self._blocked_in_resolver():
            return
        profile = frame._active_profile
        schedule_ui = frame._schedule_ui

        def work():
            try:
                notebooks = notebooklm_service.list_notebooks(profile=profile)
            except Exception as exc:
                schedule_ui(
                    lambda message=str(exc): frame._set_notebook_status(message, P.danger)
                    if profile == frame._active_profile else None
                )
                return
            schedule_ui(lambda: apply(notebooks))

        def apply(notebooks):
            if profile != frame._active_profile:
                return
            selected_ref = frame._notebook_map.get(frame.notebook_var.get())
            frame._notebook_map = notebook_choices(notebooks)
            if not frame._notebook_map:
                frame._set_notebook_status(
                    f"{self.profile_email(profile)} no tiene materias con fuentes.", P.danger
                )
                return
            frame.notebook_combo.configure(values=list(frame._notebook_map))
            selected = next(
                (label for label, ref in frame._notebook_map.items()
                 if selected_ref and ref.id == selected_ref.id),
                None,
            )
            if selected is None:
                frame._deactivate_notebook_context()
                selected = frame._restore_saved_notebook()
            frame.notebook_var.set(selected or NOTEBOOK_PLACEHOLDER)
            frame._apply_context_source_state()
            if not selected:
                frame._set_notebook_status(
                    f"{len(frame._notebook_map)} materias en {self.profile_email(profile)} · elegí una.",
                    P.accent,
                )

        frame._set_notebook_status("Consultando materias de NotebookLM…", P.accent, busy=True)
        threading.Thread(target=work, daemon=True).start()

    def profile_email(self, name: str | None) -> str:
        for profile in self.frame._profile_map.values():
            if profile.name == name:
                return profile.email or profile.name
        return name or "la cuenta"

    def restore_saved_notebook(self) -> str | None:
        frame = self.frame
        saved_id = frame._load_setting(notebook_id_setting_key(frame._active_profile))
        if not saved_id:
            return None
        for label, notebook in frame._notebook_map.items():
            if notebook.id != saved_id:
                continue
            cached = notebooklm_service.cached_study_context(
                frame._load_setting, frame._active_profile, notebook.id
            )
            if cached:
                frame._active_notebook_id = notebook.id
                frame._active_notebook_title = notebook.title
                frame._active_notebook_context = cached
            return label
        return None

    def save_notebook_selection(self, notebook: notebooklm_service.NotebookRef) -> None:
        if config.repository is None:
            return
        try:
            config.repository.set_setting(
                notebook_id_setting_key(self.frame._active_profile), notebook.id
            )
            config.repository.set_setting(NOTEBOOK_TITLE_SETTING_KEY, notebook.title)
        except Exception as exc:
            logger.exception("Failed saving NotebookLM selection: %s", exc)

    def on_notebook_change(self, choice: str) -> None:
        frame = self.frame
        notebook = frame._notebook_map.get(choice)
        if notebook is None:
            return
        frame._deactivate_notebook_context()
        frame.notebook_combo.configure(border_color=P.line)
        cached = notebooklm_service.cached_study_context(
            frame._load_setting, frame._active_profile, notebook.id
        )
        if cached:
            frame._active_notebook_id = notebook.id
            frame._active_notebook_title = notebook.title
            frame._active_notebook_context = cached
        frame._apply_context_source_state()
        frame._save_notebook_selection(notebook)
        frame._set_notebook_status(
            (
                f"{notebook.title} lista desde caché · actualizando…"
                if cached
                else f"Sincronizando {notebook.title} automáticamente…"
            ),
            P.accent,
            busy=True,
        )
        frame._sync_notebook()

    def deactivate_context(self) -> None:
        frame = self.frame
        frame._active_notebook_id = None
        frame._active_notebook_title = None
        frame._active_notebook_context = None
        frame._notebook_sync_token = None

    def select_written_context(self) -> None:
        self.frame._apply_context_source_state()

    def select_notebook_context(self) -> None:
        frame = self.frame
        frame._apply_context_source_state()
        if (
            frame.use_notebook_var.get()
            and frame.notebook_var.get() in frame._notebook_map
            and not frame._active_notebook_context
        ):
            frame._sync_notebook()

    def apply_context_source_state(self) -> None:
        """Enable each context source independently; both may be active."""
        frame = self.frame
        notebook_active = hasattr(frame, "use_notebook_var") and frame.use_notebook_var.get()
        written_active = frame.use_written_context_var.get()
        frame.context_box.configure(state="normal" if written_active else "disabled")
        frame.cv_button.configure(state="normal" if written_active else "disabled")
        if not hasattr(frame, "notebook_combo"):
            return
        written_ready = written_active and frame._has_written_context()
        if not frame._uses_notebooklm():
            local_ready = bool(frame._active_notebook_id)
            if local_ready:
                text, color = self.notebook_ready_text(), P.accent
            elif frame._notebook_map:
                text, color = "Elegí una materia para usar su material local.", P.muted
            else:
                text, color = "No hay materias indexadas. Podés cargar\no pegar material.", P.muted
            frame.notebook_combo.configure(state="readonly" if frame._notebook_map else "disabled")
            frame.clear_subject_button.configure(state="normal" if local_ready else "disabled")
            frame._set_notebook_status(text, color)
            self.update_start_readiness(local_ready, written_ready)
            return
        control_state = "normal" if notebook_active else "disabled"
        frame.notebook_combo.configure(state="readonly" if notebook_active else "disabled")
        frame.profile_combo.configure(state="readonly" if notebook_active else "disabled")
        frame.notebook_login_button.configure(state=control_state)
        frame.notebook_refresh_button.configure(state=control_state)
        frame.notebook_sync_button.configure(state=control_state)
        materia_elegida = frame.notebook_var.get() in frame._notebook_map
        notebook_ready = notebook_active and (
            bool(frame._active_notebook_context) or materia_elegida
        )
        self.update_start_readiness(notebook_ready, written_ready)
        if frame._notebook_sync_token is not None:
            return
        if not notebook_active:
            frame._set_notebook_status("NotebookLM desactivado.", P.muted)
        elif notebook_ready:
            frame._set_notebook_status(self.notebook_ready_text(), P.accent)
        else:
            frame._set_notebook_status(
                "Elegí una materia: se sincronizará automáticamente.", P.accent
            )

    def notebook_ready_text(self) -> str:
        frame = self.frame
        title = frame._active_notebook_title or "La materia"
        if frame.use_written_context_var.get() and frame._has_written_context():
            return f"{title} lista. Se combinará con el contexto escrito."
        return f"{title} lista para usar."

    def update_start_readiness(self, notebook_ready: bool, written_ready: bool) -> None:
        frame = self.frame
        if not hasattr(frame, "start_button"):
            return
        ready = notebook_ready or written_ready
        frame.start_button.configure(state="normal" if ready else "disabled")
        if not hasattr(frame, "start_ready_label"):
            return
        if notebook_ready and written_ready:
            text, color = "Materia y contexto escrito listos.", P.accent
        elif notebook_ready:
            text, color = f"{frame._active_notebook_title or 'Materia'} lista.", P.accent
        elif written_ready:
            text, color = "Contexto escrito listo.", P.accent
        else:
            text, color = (
                "Cargá el material o elegí una materia." if frame._uses_notebooklm()
                else "Cargá el material o elegí una materia local.",
                P.warn,
            )
        frame.start_ready_label.configure(text=text, text_color=color)

    def sync_notebook(self) -> None:
        frame = self.frame
        if self._blocked_in_resolver():
            return
        notebook = frame._notebook_map.get(frame.notebook_var.get())
        if notebook is None:
            frame._set_notebook_status("Primero actualizá y seleccioná una materia.", P.danger)
            return
        logger.info("NotebookLM sync started: id=%s title=%s", notebook.id, notebook.title)
        frame.notebook_sync_button.configure(state="disabled")
        token = frame._notebook_sync_token = object()
        frame._set_notebook_status(f"Preparando material de {notebook.title}…", P.accent, busy=True)
        profile = frame._active_profile

        def work():
            try:
                context = notebooklm_service.sync_study_context(notebook.id, profile=profile)
            except Exception as exc:
                frame.after(0, lambda message=str(exc): finish_error(message))
                return
            frame.after(0, lambda: finish_success(context))

        def is_current_sync() -> bool:
            selected = frame._notebook_map.get(frame.notebook_var.get())
            return (
                token is frame._notebook_sync_token
                and profile == frame._active_profile
                and selected is not None and selected.id == notebook.id
            )

        def finish_error(message: str):
            if not is_current_sync():
                return
            frame.notebook_sync_button.configure(state="normal")
            frame._notebook_sync_token = None
            logger.error("NotebookLM sync failed: id=%s title=%s error=%s", notebook.id, notebook.title, message)
            if frame._active_notebook_context:
                frame._apply_context_source_state()
                frame._set_notebook_status(f"Usando la copia guardada de {notebook.title}.", P.warn)
                return
            frame._set_notebook_status(message, P.danger)

        def finish_success(context: str):
            if not is_current_sync():
                return
            value = f"[NotebookLM · {notebook.title}]\n{context}"
            frame._active_notebook_id = notebook.id
            frame._active_notebook_title = notebook.title
            frame._active_notebook_context = value
            frame._save_notebook_selection(notebook)
            if config.repository is not None and profile:
                try:
                    config.repository.set_setting(
                        notebooklm_service.study_context_key(profile, notebook.id), value,
                    )
                except Exception as exc:
                    logger.exception("Failed caching NotebookLM context: %s", exc)
            logger.info(
                "NotebookLM sync complete: id=%s title=%s chars=%s",
                notebook.id, notebook.title, len(value),
            )
            frame.notebook_sync_button.configure(state="normal")
            frame._notebook_sync_token = None
            frame.notebook_combo.configure(border_color=P.line)
            frame._apply_context_source_state()

        threading.Thread(target=work, daemon=True).start()
