"""Persistencia y selección de modo, idioma y contexto escrito/CV."""

from __future__ import annotations

import tkinter as tk

import config
from config import logger
from infrastructure.services import interview_live
from presentation.views.interview.constants import (
    CONTEXT_SETTING_KEY,
    FrameDeps,
    MODE_SETTING_KEY,
    RESOLVER_MODE_SETTING_KEY,
)
from presentation.views.interview_config import (
    ALL_PLACEHOLDERS,
    LANG_LABELS,
    LANG_SETTING_KEY,
    MODE_CONTEXT,
    MODE_LABELS,
)


class ContextController:
    """Maneja contexto escrito, carga de CV y preferencias de modo/idioma."""

    def __init__(self, frame, deps: FrameDeps) -> None:
        self.frame = frame
        self.deps = deps

    def load_setting(self, key: str) -> str | None:
        if config.repository is None:
            return None
        try:
            value = config.repository.get_setting(key)
            return value.strip() if value and value.strip() else None
        except Exception as exc:
            logger.exception("Failed loading setting %s: %s", key, exc)
            return None

    def sync_written_box_state(self, *_args) -> None:
        frame = self.frame
        if not hasattr(frame, "context_box"):
            return
        state = "normal" if frame.use_written_context_var.get() else "disabled"
        frame.context_box.configure(state=state)
        frame.cv_button.configure(state=state)

    def has_written_context(self) -> bool:
        value = self.frame.context_box.get("1.0", tk.END).strip()
        return bool(value and value not in ALL_PLACEHOLDERS)

    def upload_cv_file(self) -> None:
        from tkinter import filedialog

        frame = self.frame
        cfg = MODE_CONTEXT.get(frame._current_mode or "entrevista", MODE_CONTEXT["entrevista"])
        what = cfg.get("file_title", "CV")
        path = filedialog.askopenfilename(
            title=f"Seleccionar {what}",
            filetypes=[
                ("Documentos (PDF, Word, texto)", "*.pdf;*.docx;*.txt;*.md"),
                ("PDF", "*.pdf"),
                ("Word", "*.docx"),
                ("Texto", "*.txt;*.md"),
            ],
        )
        if not path:
            return
        try:
            text = self.extract_cv_text(path)
        except Exception as exc:
            logger.exception("Failed extracting CV text from %s: %s", path, exc)
            self.deps.show_error(frame, what, f"No se pudo leer el archivo:\n{exc}")
            return
        if not text.strip():
            self.deps.show_warning(
                frame, what, "El archivo no tiene texto extraíble (¿PDF escaneado como imagen?)."
            )
            return
        frame.context_box.delete("1.0", tk.END)
        frame.context_box.insert("1.0", text.strip())
        self.save_context(text.strip(), frame._current_mode or "entrevista")
        frame._apply_context_source_state()

    def clear_written_context(self) -> None:
        """Clear the editable written context without restoring its placeholder."""
        frame = self.frame
        was_disabled = frame.context_box._textbox.cget("state") == "disabled"
        if was_disabled:
            frame.context_box.configure(state="normal")
        frame.context_box.delete("1.0", tk.END)
        if frame._current_mode:
            frame._mode_contexts[frame._current_mode] = ""
        if was_disabled:
            frame.context_box.configure(state="disabled")
        self.save_context("", frame._current_mode or "entrevista")
        frame._apply_context_source_state()

    @staticmethod
    def extract_cv_text(path: str) -> str:
        lower = path.lower()
        if lower.endswith(".pdf"):
            from pypdf import PdfReader

            reader = PdfReader(path)
            return "\n".join((page.extract_text() or "") for page in reader.pages)
        if lower.endswith(".docx"):
            import docx

            document = docx.Document(path)
            return "\n".join(p.text for p in document.paragraphs)
        with open(path, encoding="utf-8", errors="ignore") as fh:
            return fh.read()

    def load_saved_mode_label(self) -> str:
        frame = self.frame
        default_label = frame._mode_labels()[0]
        if config.repository is None:
            return default_label
        setting_key = (
            RESOLVER_MODE_SETTING_KEY
            if frame._fixed_mode == "resolver"
            else MODE_SETTING_KEY
        )
        try:
            saved = config.repository.get_setting(setting_key)
        except Exception as exc:
            logger.exception("Failed loading saved assist mode: %s", exc)
            return default_label
        for label, mode in MODE_LABELS.items():
            if mode == saved and label in frame._mode_labels():
                return label
        return default_label

    def on_mode_change(self, choice: str) -> None:
        """Ajusta la etiqueta, el placeholder y el botón de CV según el modo."""
        frame = self.frame
        new_mode = MODE_LABELS.get(choice, "entrevista")
        cfg = MODE_CONTEXT.get(new_mode, MODE_CONTEXT["entrevista"])
        oral_mode = (
            new_mode in interview_live.ORAL_ASSIST_MODES
            or new_mode == "practica_oral"
        )
        prev = getattr(frame, "_current_mode", None)
        if prev is not None and prev != new_mode:
            current = frame.context_box.get("1.0", tk.END).strip()
            if current in ALL_PLACEHOLDERS:
                current = ""
            self.save_context(current, prev)

        frame.context_label.configure(text=cfg["label"], text_color=cfg["color"])
        if cfg["show_cv"]:
            frame.cv_button.configure(text=cfg.get("file_button", "Cargar CV…"))
            frame.cv_button.pack(side=tk.RIGHT)
        else:
            frame.cv_button.pack_forget()

        if prev != new_mode:
            saved = self.load_saved_context(new_mode)
            context_was_disabled = frame.context_box._textbox.cget("state") == "disabled"
            if context_was_disabled:
                frame.context_box.configure(state="normal")
            frame.context_box.delete("1.0", tk.END)
            frame.context_box.insert("1.0", saved or cfg["placeholder"])
            if context_was_disabled:
                frame.context_box.configure(state="disabled")
            frame.lang_var.set(self.lang_label_for(new_mode))

        if oral_mode:
            frame.lang_var.set("Español")
            frame.lang_combo.configure(state="disabled")
        else:
            frame.lang_combo.configure(state="readonly")

        frame._context_placeholder = cfg["placeholder"]
        frame._current_mode = new_mode
        frame._sync_material_panel(trigger_catalog=prev is not None and prev != new_mode)
        frame._apply_simulation_mode_ui()

    def lang_label_for(self, mode: str) -> str:
        """Saved answer language for `mode`, or the mode's default."""
        frame = self.frame
        if mode in interview_live.ORAL_ASSIST_MODES:
            return "Español"
        cfg = MODE_CONTEXT.get(mode, MODE_CONTEXT["entrevista"])
        code = frame._mode_langs.get(mode) or cfg.get("default_lang", "en")
        if mode not in frame._mode_langs and config.repository is not None:
            try:
                saved = config.repository.get_setting(f"{LANG_SETTING_KEY}_{mode}")
                if saved in LANG_LABELS.values():
                    code = saved
            except Exception as exc:
                logger.exception("Failed loading saved answer language: %s", exc)
        for label, value in LANG_LABELS.items():
            if value == code:
                return label
        return next(iter(LANG_LABELS))

    def load_saved_lang_label(self) -> str:
        return self.lang_label_for(MODE_LABELS.get(self.frame.mode_var.get(), "entrevista"))

    def on_lang_change(self, choice: str) -> None:
        """Persist the answer language for the mode currently selected."""
        frame = self.frame
        code = LANG_LABELS.get(choice, "en")
        mode = frame._current_mode or "entrevista"
        frame._mode_langs[mode] = code
        if config.repository is None:
            return
        try:
            config.repository.set_setting(f"{LANG_SETTING_KEY}_{mode}", code)
        except Exception as exc:
            logger.exception("Failed saving answer language: %s", exc)

    def load_saved_context(self, mode: str = "entrevista") -> str | None:
        frame = self.frame
        if mode in frame._mode_contexts:
            return frame._mode_contexts[mode] or None
        if config.repository is None:
            return None
        try:
            saved = config.repository.get_setting(f"{CONTEXT_SETTING_KEY}_{mode}")
            if saved and saved.strip():
                return saved.strip()
            # Migración: contexto viejo guardado en la clave global (era el CV).
            if mode == "entrevista":
                legacy = config.repository.get_setting(CONTEXT_SETTING_KEY)
                return legacy.strip() or None if legacy else None
            return None
        except Exception as exc:
            logger.exception("Failed loading saved interview context: %s", exc)
            return None

    def save_context(self, context: str, mode: str = "entrevista") -> None:
        self.frame._mode_contexts[mode] = context
        if config.repository is None:
            return
        try:
            config.repository.set_setting(f"{CONTEXT_SETTING_KEY}_{mode}", context)
        except Exception as exc:
            logger.exception("Failed saving interview context: %s", exc)
