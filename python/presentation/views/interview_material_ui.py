"""Tarjetas de material académico (FTS local y NotebookLM diferido) para InterviewFrame."""
from __future__ import annotations

import logging
import tkinter as tk
from collections import Counter
from collections.abc import Callable, Iterable

import customtkinter as ctk
import config
from infrastructure.services.notebooklm_service import NotebookRef

from design.tokens import FUENTES, OSCURO, RADIO
from infrastructure.services import resolver_material
from .button_styles import SECUNDARIO, TERCIARIO
from .searchable_combo import SearchableCombo

P = OSCURO
PANEL = P.surface
PANEL_DARK = P.sunken
BORDER = P.line
ACCENT = P.accent
ACCENT_HOVER = P.accent_hover
TEXT = P.text
MUTED = P.muted

NOTEBOOK_PLACEHOLDER = "Seleccioná una materia…"
PROFILE_PLACEHOLDER = "Conectá una cuenta…"


def notebook_choices(notebooks: Iterable[NotebookRef]) -> dict[str, NotebookRef]:
    by_id = {ref.id: ref for ref in notebooks}
    labels = Counter(ref.label for ref in by_id.values())
    return {ref.label if labels[ref.label] == 1 else f"{ref.label} · {ref.id}": ref for ref in by_id.values()}


def material_selector(parent, label: str, placeholder: str, command: Callable[[str], None], *, account=False):
    ctk.CTkLabel(parent, text=label, font=(FUENTES[0], 8, "bold"), text_color=MUTED).pack(
        anchor=tk.W, padx=12, pady=(4, 0) if account else 0)
    var = tk.StringVar(master=parent, value=placeholder)
    combo = SearchableCombo(
        parent, variable=var, values=[placeholder], placeholder=placeholder, command=command,
        surface=PANEL, border=BORDER, text_color=TEXT, muted=MUTED, accent=ACCENT, font=(FUENTES[0], 11),
    )
    combo.pack(fill=tk.X, padx=12, pady=(2, 6) if account else (4, 8))
    return var, combo


def _merge_local_subjects(frame, profile: str, notebooks: list[NotebookRef], subjects: dict[str, NotebookRef]) -> None:
    owners = frame._local_subject_profiles
    existing = {ref.id: label for label, ref in subjects.items() if owners[label] == profile}
    for label, ref in notebook_choices(notebooks).items():
        if profile != resolver_material.DEFAULT_PROFILE:
            label = f"{label} ({profile})"
        label = existing.get(ref.id, label)
        while label in subjects and (owners[label], subjects[label].id) != (profile, ref.id):
            label = f"{label} · {ref.id}"
        owners[label] = profile
        subjects[label] = ref


def _refresh_local_subjects(frame, profile: str, notebooks: list[NotebookRef]) -> None:
    if not frame.winfo_exists():
        return
    active = frame._active_material_kind == "local"
    subjects = frame._notebook_map if active else frame._local_material_state["map"]
    was_empty = not subjects
    _merge_local_subjects(frame, profile, notebooks, subjects)
    frame._local_material_widgets[1].configure(values=subjects)
    if active and was_empty:
        frame._apply_context_source_state()


def _open_resolver_import(frame) -> None:
    from .resolver_import_dialog import ResolverImportDialog

    dialog = getattr(frame, "_resolver_import_dialog", None)
    if dialog is not None and dialog.winfo_exists():
        dialog.lift()
        return
    frame._resolver_import_dialog = ResolverImportDialog(
        frame.winfo_toplevel(), lambda profile, refs: _refresh_local_subjects(frame, profile, refs))


def on_local_subject_change(frame, choice: str | None) -> None:
    subject = frame._notebook_map.get(choice) if choice is not None else None
    if choice is not None and subject is None:
        return
    default = resolver_material.DEFAULT_PROFILE
    frame._active_profile = frame._local_subject_profiles[choice] if subject else default
    frame._active_notebook_id = subject.id if subject else None
    frame._active_notebook_title = subject.title if subject else None
    frame.notebook_combo.set(choice or NOTEBOOK_PLACEHOLDER)
    frame._apply_context_source_state()
    if config.repository is not None:
        saved = subject.id if subject else "-"
        if frame._active_profile != default:
            saved = f"{frame._active_profile}/{saved}"
        try:
            config.repository.set_setting(frame._local_subject_setting, saved)
        except Exception:
            logging.getLogger(__name__).exception("Failed saving local Resolver selection")


def build_local_subject_card(frame, parent, *, setting_key: str, legacy_key_fn) -> None:
    """Construye la tarjeta de materia local FTS sin inicializar NotebookLM."""
    card = ctk.CTkFrame(parent, fg_color=PANEL_DARK, corner_radius=RADIO['panel'])
    header = ctk.CTkFrame(card, fg_color="transparent")
    header.pack(fill=tk.X, padx=12, pady=(10, 2))
    ctk.CTkLabel(header, text="MATERIA LOCAL", font=(FUENTES[0], 9, "bold"), text_color=P.accent).pack(side=tk.LEFT)
    frame.clear_subject_button = ctk.CTkButton(
        header, text="Limpiar", command=lambda: frame._on_local_subject_change(None),
        width=82, height=28, **TERCIARIO,
    )
    frame.clear_subject_button.pack(side=tk.RIGHT)
    if frame._fixed_mode == "resolver":
        frame.import_subject_button = ctk.CTkButton(
            header, text="Importar desde NotebookLM", width=175, height=28,
            command=lambda: _open_resolver_import(frame), **SECUNDARIO,
        )
        frame.import_subject_button.pack(side=tk.RIGHT, padx=6)
    var, combo = material_selector(card, "MATERIA", NOTEBOOK_PLACEHOLDER, frame._on_local_subject_change)
    status = ctk.CTkLabel(card, text="", font=(FUENTES[0], 10), text_color=MUTED)
    status.pack(anchor=tk.W, padx=12, pady=(7, 10))

    profile = resolver_material.DEFAULT_PROFILE
    subjects: dict[str, NotebookRef] = {}
    frame._local_subject_profiles = {}
    frame._local_subject_setting = setting_key
    for owner in resolver_material.local_profiles() if frame._fixed_mode == "resolver" else (profile,):
        _merge_local_subjects(frame, owner, resolver_material.local_subjects(owner), subjects)
    combo.configure(values=subjects)
    saved = frame._load_setting(setting_key) or frame._load_setting(legacy_key_fn(profile)) or ""
    saved_profile, _, saved_id = saved.rpartition("/")
    active_id = active_title = None
    for label, ref in subjects.items():
        if (frame._local_subject_profiles[label], ref.id) == (saved_profile or profile, saved_id):
            combo.set(label)
            profile, active_id, active_title = frame._local_subject_profiles[label], ref.id, ref.title
            break
    frame._local_material_card = card
    frame._local_material_widgets = (var, combo, status)
    frame._local_material_state = {
        "profile": profile, "map": subjects, "id": active_id, "title": active_title, "context": None,
    }


def build_notebooklm_card(frame, parent) -> None:
    """Construye la tarjeta de NotebookLM bajo demanda para práctica oral."""
    card = ctk.CTkFrame(parent, fg_color=PANEL_DARK, corner_radius=RADIO['panel'])
    header = ctk.CTkFrame(card, fg_color="transparent")
    header.pack(fill=tk.X, padx=12, pady=(10, 2))
    ctk.CTkLabel(header, text="NOTEBOOKLM · MATERIA", font=(FUENTES[0], 9, "bold"), text_color=P.accent).pack(side=tk.LEFT)
    frame.notebook_conn_label = ctk.CTkLabel(header, text="○ Sin conectar", font=(FUENTES[0], 9, "bold"), text_color=MUTED)
    frame.notebook_conn_label.pack(side=tk.LEFT, padx=(8, 0))
    frame.use_notebook_var = tk.BooleanVar(value=True)
    frame.use_notebook_check = ctk.CTkCheckBox(
        header, text="Usar NotebookLM", variable=frame.use_notebook_var,
        command=frame._select_notebook_context, width=125,
        fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER, text_color=TEXT,
    )
    frame.use_notebook_check.pack(side=tk.RIGHT)
    frame.profile_var, frame.profile_combo = material_selector(
        card, "CUENTA", PROFILE_PLACEHOLDER, frame._on_profile_change, account=True)
    var, combo = material_selector(card, "MATERIA", NOTEBOOK_PLACEHOLDER, frame._on_notebook_change)
    actions = ctk.CTkFrame(card, fg_color="transparent")
    actions.pack(fill=tk.X, padx=12)
    frame.notebook_login_button = ctk.CTkButton(
        actions, text="Conectar", width=110, height=28, command=frame._login_notebooklm, **SECUNDARIO,
    )
    frame.notebook_login_button.pack(side=tk.LEFT)
    frame.notebook_refresh_button = ctk.CTkButton(
        actions, text="Actualizar materias", width=150, height=28,
        command=frame._refresh_profiles, **SECUNDARIO,
    )
    frame.notebook_refresh_button.pack(side=tk.LEFT, padx=6)
    frame.notebook_sync_button = ctk.CTkButton(
        actions, text="Sincronizar materia", width=150, height=28,
        command=frame._sync_notebook, **SECUNDARIO,
    )
    status = ctk.CTkLabel(
        card, text="Conectá NotebookLM y elegí la materia para comenzar.",
        font=(FUENTES[0], 10), text_color=MUTED,
    )
    status.pack(anchor=tk.W, padx=12, pady=(7, 10))
    frame._nlm_material_card = card
    frame._nlm_material_widgets = (var, combo, status)
    frame._nlm_material_state = {
        "profile": None, "map": {}, "id": None, "title": None, "context": None,
    }


def _save_active_state(frame, kind: str) -> None:
    target = "_nlm_material_state" if kind == "nlm" else "_local_material_state"
    setattr(frame, target, {
        "profile": frame._active_profile,
        "map": frame._notebook_map,
        "id": frame._active_notebook_id,
        "title": frame._active_notebook_title,
        "context": frame._active_notebook_context,
    })


def activate_material_card(
    frame, *, use_notebooklm: bool, setting_key: str, legacy_key_fn, trigger_catalog: bool = False,
) -> None:
    """Alterna entre la tarjeta FTS local y la de NotebookLM preservando cada estado."""
    target = "nlm" if use_notebooklm else "local"
    current = getattr(frame, "_active_material_kind", None)
    if current == target:
        if use_notebooklm and trigger_catalog:
            frame.open_catalog()
        return
    if current is not None:
        _save_active_state(frame, current)
        old_card = getattr(frame, f"_{current}_material_card", None)
        if old_card is not None:
            old_card.pack_forget()
    if target == "nlm":
        if not hasattr(frame, "_nlm_material_card"):
            build_notebooklm_card(frame, frame._material_host)
        card = frame._nlm_material_card
        widgets = frame._nlm_material_widgets
        state = frame._nlm_material_state
    else:
        if not hasattr(frame, "_local_material_card"):
            build_local_subject_card(frame, frame._material_host, setting_key=setting_key, legacy_key_fn=legacy_key_fn)
        card = frame._local_material_card
        widgets = frame._local_material_widgets
        state = frame._local_material_state
    frame._active_material_kind = target
    frame.notebook_var, frame.notebook_combo, frame.notebook_status = widgets
    frame._active_profile = state["profile"]
    frame._notebook_map = state["map"]
    frame._active_notebook_id = state["id"]
    frame._active_notebook_title = state["title"]
    frame._active_notebook_context = state["context"]
    card.pack(fill=tk.X)
    frame._apply_context_source_state()
    if use_notebooklm and trigger_catalog:
        frame.open_catalog()
