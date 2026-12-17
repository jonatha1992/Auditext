"""Modo Diligencia: clasificar audios B-*, sugerir, transcribir turnos A/B y exportar el Word."""

from __future__ import annotations

import tempfile
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

import config
from core.domain.diligencia import AudioMetadata, ReportEvent, ReportHeader
from infrastructure.diligencia.parser import scan_audio_folder
from infrastructure.services.call_analysis import DEFAULT_MODEL as DEFAULT_ANALYSIS_MODEL, CallAnalyzer
from presentation.controllers.diligencia import DiligenciaController

from design.tokens import OSCURO, FUENTES, ICONOS, RADIO

P = OSCURO  # la app corre en modo oscuro (main.py: set_appearance_mode('dark'))

BG = P.bg
PANEL = P.surface
PANEL_DARK = P.sunken
TEXT = P.text
MUTED = P.muted
DANGER = P.danger
MODELS = ("small", "medium", "large-v3")
SPEEDS = {"1×": 1.0, "0,75×": 0.75, "0,5×": 0.5}
KEYWORDS_SETTING = "diligencia_keywords"
ANALYSIS_MODEL_SETTING = "diligencia_ollama_model"


def _seconds_label(seconds: float) -> str:
    return f"{int(seconds // 60):02d}:{int(seconds % 60):02d}"


def _event_duration(fields: dict[str, str]) -> float | None:
    try:
        start = datetime.strptime(fields["Inicio"], "%d/%m/%Y %H:%M:%S")
        end = datetime.strptime(fields["Fin"], "%d/%m/%Y %H:%M:%S")
        return (end - start).total_seconds()
    except (KeyError, ValueError):
        return None


class DiligenciaFrame(ctk.CTkFrame):
    def __init__(self, parent, controller: DiligenciaController | None = None, analyzer: CallAnalyzer | None = None):
        super().__init__(parent, fg_color=BG)
        self.controller = controller or self._default_controller()
        self.analyzer = analyzer or CallAnalyzer()
        self.metadata: list[AudioMetadata] = []
        self.events: dict[int, ReportEvent] = {}
        self.outcomes: dict[int, tk.StringVar] = {}
        self.transcripts: dict[int, ctk.CTkTextbox] = {}
        self.suggestions: dict[int, object] = {}
        self.suggestion_labels: dict[int, ctk.CTkLabel] = {}
        self.selected_index: int | None = None
        self.cancel_event: threading.Event | None = None
        self.playback_path: Path | None = None
        self.playback_generation = 0
        self.playback_lock = threading.Lock()
        self._build()

    @staticmethod
    def _default_controller() -> DiligenciaController:
        from infrastructure.services.onnx_transcriber import OfflineTranscriptionService
        from presentation.controllers.diligencia import ModelServiceCache

        seed = {}
        current = config.transcription_service
        if current is not None:
            seed[current.model_size] = current
        return DiligenciaController(ModelServiceCache(lambda size: OfflineTranscriptionService(model_size=size), seed))

    # ---- construcción ----
    def _build(self) -> None:
        ctk.CTkLabel(self, text="Diligencia de transcripción", font=(FUENTES[0], 20, "bold"), text_color=TEXT).pack(anchor=tk.W, padx=24, pady=(20, 2))
        ctk.CTkLabel(self, text="Cargá los audios B-*, revisá su clasificación y generá el Word.", text_color=MUTED).pack(anchor=tk.W, padx=24)
        controls = ctk.CTkFrame(self, fg_color="transparent")
        controls.pack(fill=tk.X, padx=24, pady=10)
        ctk.CTkButton(controls, text="Elegí una carpeta de audios", command=self.choose_folder).pack(side=tk.LEFT)
        self.language = tk.StringVar(value="es")
        self.model = tk.StringVar(value="medium")
        self.clean_audio = tk.BooleanVar(value=True)
        ctk.CTkOptionMenu(controls, variable=self.language, values=["es", "en", "auto"], width=80).pack(side=tk.LEFT, padx=6)
        ctk.CTkOptionMenu(controls, variable=self.model, values=list(MODELS), width=110).pack(side=tk.LEFT, padx=6)
        ctk.CTkCheckBox(controls, text="Limpiar audio telefónico", variable=self.clean_audio).pack(side=tk.LEFT, padx=10)
        self.folder_label = ctk.CTkLabel(controls, text="Sin carpeta seleccionada", text_color=MUTED, anchor="w")
        self.folder_label.pack(side=tk.LEFT, padx=10)

        fields = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=RADIO['panel'])
        fields.pack(fill=tk.X, padx=24, pady=4)
        self.header_vars = {key: tk.StringVar() for key in ("Informe anterior", "Informe elevado", "Producido N°", "N° abonado", "CD abonado", "Fecha")}
        for index, (key, variable) in enumerate(self.header_vars.items()):
            ctk.CTkLabel(fields, text=key, text_color=MUTED).grid(row=index // 3 * 2, column=index % 3, sticky="w", padx=10, pady=(8, 0))
            ctk.CTkEntry(fields, textvariable=variable, width=210).grid(row=index // 3 * 2 + 1, column=index % 3, sticky="ew", padx=10, pady=(0, 8))

        analysis = ctk.CTkFrame(self, fg_color="transparent")
        analysis.pack(fill=tk.X, padx=24, pady=(6, 0))
        ctk.CTkLabel(analysis, text="Palabras clave", text_color=MUTED).pack(side=tk.LEFT)
        self.keywords_entry = ctk.CTkEntry(analysis, width=260, placeholder_text="separadas por coma")
        self.keywords_entry.pack(side=tk.LEFT, padx=6)
        ctk.CTkLabel(analysis, text="Modelo Ollama", text_color=MUTED).pack(side=tk.LEFT, padx=(10, 0))
        self.analysis_model_entry = ctk.CTkEntry(analysis, width=180)
        self.analysis_model_entry.pack(side=tk.LEFT, padx=6)
        self._load_analysis_settings()

        self.events_frame = ctk.CTkScrollableFrame(self, corner_radius=12, fg_color=PANEL, height=220)
        self.events_frame.pack(fill=tk.BOTH, expand=True, padx=24, pady=8)
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill=tk.X, padx=24)
        self.transcribe_button = ctk.CTkButton(actions, text="Transcribí marcados", command=self.start_transcription)
        self.transcribe_button.pack(side=tk.LEFT)
        self.cancel_button = ctk.CTkButton(actions, text="Cancelá", command=self.cancel_transcription, state="disabled")
        self.cancel_button.pack(side=tk.LEFT, padx=8)
        self.suggest_button = ctk.CTkButton(actions, text="Sugerí", command=self.start_suggestions)
        self.suggest_button.pack(side=tk.LEFT, padx=8)
        ctk.CTkButton(actions, text="Exportá informe Word", command=self.export_report).pack(side=tk.RIGHT)
        self.status = ctk.CTkLabel(self, text="", anchor="w", text_color=MUTED)
        self.status.pack(fill=tk.X, padx=24, pady=(5, 0))
        self._build_turn_editor()

    def _build_turn_editor(self) -> None:
        panel = ctk.CTkFrame(self, fg_color="transparent")
        panel.pack(fill=tk.BOTH, expand=True, padx=24, pady=(0, 10))
        names = ctk.CTkFrame(panel, fg_color="transparent")
        names.pack(fill=tk.X)
        self.speaker_entries = {}
        for label in ("A", "B"):
            ctk.CTkLabel(names, text=f"Nombre {label}", text_color=MUTED).pack(side=tk.LEFT)
            entry = ctk.CTkEntry(names, placeholder_text=f"Nombre {label}", width=150)
            entry.pack(side=tk.LEFT, padx=(5, 12))
            entry.bind("<KeyRelease>", self._speaker_names_changed)
            self.speaker_entries[label] = entry
        self.speed = tk.StringVar(value="1×")
        ctk.CTkSegmentedButton(names, values=list(SPEEDS), variable=self.speed).pack(side=tk.LEFT, padx=10)
        ctk.CTkButton(names, text="■ Detener", width=90, command=self.stop_playback).pack(side=tk.LEFT)
        self.turn_editor = ctk.CTkScrollableFrame(panel, height=130, label_text="Turnos del audio seleccionado", fg_color=PANEL_DARK)
        self.turn_editor.pack(fill=tk.BOTH, expand=True, pady=(5, 0))

    # ---- ajustes de análisis ----
    def _load_analysis_settings(self) -> None:
        repository = config.repository
        keywords = (repository.get_setting(KEYWORDS_SETTING) if repository else None) or ""
        model = (repository.get_setting(ANALYSIS_MODEL_SETTING) if repository else None) or DEFAULT_ANALYSIS_MODEL
        self.keywords_entry.insert(0, keywords)
        self.analysis_model_entry.insert(0, model)

    def _analysis_settings(self) -> tuple[list[str], str]:
        raw = self.keywords_entry.get()
        model = self.analysis_model_entry.get().strip() or DEFAULT_ANALYSIS_MODEL
        if config.repository:
            config.repository.set_setting(KEYWORDS_SETTING, raw)
            config.repository.set_setting(ANALYSIS_MODEL_SETTING, model)
        return [item.strip() for item in raw.split(",") if item.strip()], model

    # ---- carpeta y eventos ----
    def choose_folder(self) -> None:
        folder = filedialog.askdirectory(title="Elegir carpeta con audios B-*")
        if not folder:
            return
        self.metadata = scan_audio_folder(folder)
        self.folder_label.configure(text=folder)
        for widget in self.events_frame.winfo_children():
            widget.destroy()
        for store in (self.outcomes, self.transcripts, self.events, self.suggestions, self.suggestion_labels):
            store.clear()
        self.selected_index = None
        self._render_turns()
        for index, metadata in enumerate(self.metadata):
            self._add_event(index, metadata)
        self.status.configure(text=f"{len(self.metadata)} audios listados; faltan los TXT que todavía no estén.")

    def _add_event(self, index: int, metadata: AudioMetadata) -> None:
        row = ctk.CTkFrame(self.events_frame, fg_color=PANEL_DARK, corner_radius=RADIO['panel'])
        row.pack(fill=tk.X, padx=4, pady=5)
        row.grid_columnconfigure(0, weight=1)
        missing = not metadata.path.with_suffix(".txt").is_file()
        ctk.CTkLabel(row, text=metadata.path.name + ("  ·  FALTA .txt" if missing else ""), anchor="w",
                     text_color=DANGER if missing else TEXT).grid(row=0, column=0, sticky="ew", padx=10, pady=6)
        duration = _event_duration(metadata.fields)
        default = "transcribe" if duration is not None and duration > 20 else "negative"
        variable = tk.StringVar(value=default)
        self.outcomes[index] = variable
        ctk.CTkOptionMenu(row, variable=variable, values=["negative", "irrelevant", "transcribe"], width=160).grid(row=0, column=1, padx=8)
        editor = ctk.CTkTextbox(row, height=48, wrap="word")
        editor.insert("1.0", "A: ")
        editor.grid(row=1, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 8))
        editor.bind("<FocusIn>", lambda _e, item=index: self._select_event(item))
        self.transcripts[index] = editor
        suggestion = ctk.CTkFrame(row, fg_color="transparent")
        suggestion.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 8))
        label = ctk.CTkLabel(suggestion, text="Sin sugerencia", anchor="w", justify="left", wraplength=720, text_color=MUTED)
        label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ctk.CTkButton(suggestion, text="Aplicá", width=70, command=lambda item=index: self.apply_suggestion(item)).pack(side=tk.RIGHT, padx=(8, 0))
        self.suggestion_labels[index] = label
        self.events[index] = ReportEvent(metadata.path.stem, dict(metadata.fields), duration_s=duration or 0,
                                         outcome=default, cell_present=metadata.cell_present)

    # ---- sugerencias (reglas + Ollama opcional) ----
    def start_suggestions(self) -> None:
        items = [(index, box.get("1.0", "end-1c")) for index, box in self.transcripts.items() if box.get("1.0", "end-1c").strip()]
        if not items:
            self.status.configure(text="No hay transcripciones para sugerir.")
            return
        self.suggest_button.configure(state="disabled")
        keywords, model = self._analysis_settings()
        durations = {index: self.events[index].duration_s for index, _ in items}

        def worker() -> None:
            results = [(index, self.analyzer.suggest(text, durations[index], keywords, model)) for index, text in items]
            self.after(0, self._suggestions_done, results)
        threading.Thread(target=worker, daemon=True).start()

    def _suggestions_done(self, results) -> None:
        self.suggestions = dict(results)
        for index, result in results:
            summary = f" · {result.summary}" if result.summary else ""
            hits = f" · Palabras clave: {', '.join(result.keywords)}" if result.keywords else ""
            self.suggestion_labels[index].configure(text=f"Sugerencia: {result.outcome} ({result.reason}){summary}{hits}")
        local_ai = any(result.source in {"ia", "reglas+ia"} for _, result in results)
        self.status.configure(text="Sugerencias listas." if local_ai else "IA local no disponible: sólo reglas")
        self.suggest_button.configure(state="normal")

    def apply_suggestion(self, index: int) -> None:
        suggestion = self.suggestions.get(index)
        if suggestion is None:
            self.status.configure(text="Primero generá una sugerencia para este evento.")
            return
        outcome = "transcribe" if suggestion.outcome == "review" else suggestion.outcome
        self.outcomes[index].set(outcome)
        self.events[index].outcome = outcome

    # ---- turnos ----
    def _select_event(self, index: int) -> None:
        event = self.events.get(index)
        if event is None or not event.turns:
            return
        self.selected_index = index
        for label, value in (("A", event.speaker_a), ("B", event.speaker_b)):
            self.speaker_entries[label].delete(0, "end")
            self.speaker_entries[label].insert(0, value)
        self._render_turns()

    def _speaker_names_changed(self, _event=None) -> None:
        if self.selected_index is not None:
            self.controller.set_speaker_names(self.events[self.selected_index], self.speaker_entries["A"].get(), self.speaker_entries["B"].get())

    def _render_turns(self) -> None:
        for child in self.turn_editor.winfo_children():
            child.destroy()
        if self.selected_index is None:
            return
        for index, turn in enumerate(self.events[self.selected_index].turns):
            row = ctk.CTkFrame(self.turn_editor, fg_color="transparent")
            row.pack(fill=tk.X, padx=3, pady=2)
            ctk.CTkLabel(row, text=_seconds_label(turn.start), width=48, text_color=MUTED).pack(side=tk.LEFT)
            ctk.CTkButton(row, text="\ue768", font=(ICONOS, 12), width=28, height=28, corner_radius=RADIO["control"], command=lambda item=index: self.play_turn(item)).pack(side=tk.LEFT, padx=(0, 4))
            ctk.CTkButton(row, text=turn.speaker, width=32, height=28, corner_radius=RADIO["control"], command=lambda item=index: self._toggle_speaker(item)).pack(side=tk.LEFT, padx=5)
            entry = ctk.CTkEntry(row, placeholder_text="Texto del turno")
            entry.insert(0, turn.text)
            entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
            entry.bind("<KeyRelease>", lambda _e, item=index, field=entry: setattr(self.events[self.selected_index].turns[item], "text", field.get()))

    def _toggle_speaker(self, index: int) -> None:
        self.controller.toggle_speaker(self.events[self.selected_index], index)
        self._render_turns()

    # ---- reproducción de un turno (recorte + cámara lenta) ----
    def play_turn(self, index: int) -> None:
        if self.selected_index is None:
            return
        event = self.events[self.selected_index]
        if not 0 <= index < len(event.turns):
            return
        audio_path = next((item.path for item in self.metadata if item.path.stem == event.filename), None)
        if audio_path is None:
            self.status.configure(text="No se encontró el audio de este turno.")
            return
        turn = event.turns[index]
        self.playback_generation += 1
        self.status.configure(text="Preparando reproducción del turno…")
        threading.Thread(target=self._playback_worker, daemon=True,
                         args=(audio_path, max(0.0, turn.start - 0.3), turn.end + 0.3, SPEEDS[self.speed.get()], self.playback_generation)).start()

    def _playback_worker(self, audio_path: Path, start: float, end: float, rate: float, generation: int) -> None:
        from infrastructure.audio import segment_playback as sp

        temp_path: Path | None = None
        try:
            samples = sp.load_segment(audio_path, start, end)
            if rate != 1.0:
                samples = sp.time_stretch(samples, rate)
            with tempfile.NamedTemporaryFile(prefix="auditext-turn-", suffix=".wav", delete=False) as temporary:
                temp_path = Path(temporary.name)
            sp.write_wav(temp_path, samples)
            with self.playback_lock:
                if generation != self.playback_generation:
                    return
                self.playback_path = temp_path
                sp.play_file(temp_path)
            self.after(0, self._playback_status, generation, "Reproduciendo turno.")
        except Exception as exc:
            self.after(0, self._playback_status, generation, f"Error al reproducir: {exc}")
        finally:
            if temp_path is not None and temp_path != self.playback_path:
                temp_path.unlink(missing_ok=True)

    def _playback_status(self, generation: int, message: str) -> None:
        if generation == self.playback_generation:
            self.status.configure(text=message)

    def stop_playback(self) -> None:
        from infrastructure.audio import segment_playback as sp

        self.playback_generation += 1
        with self.playback_lock:
            sp.stop()
            if self.playback_path is not None:
                self.playback_path.unlink(missing_ok=True)
                self.playback_path = None
        self.status.configure(text="Reproducción detenida.")

    # ---- transcripción por lote ----
    def start_transcription(self) -> None:
        selected = [(i, m) for i, m in enumerate(self.metadata) if self.outcomes[i].get() == "transcribe"]
        if not selected or self.cancel_event is not None:
            return
        self.cancel_event = threading.Event()
        self.cancel_button.configure(state="normal")
        paths = [item.path for _, item in selected]
        language, model, clean = self.language.get(), self.model.get(), self.clean_audio.get()
        cancel_event = self.cancel_event

        def worker() -> None:
            try:
                events = self.controller.transcribe_report_events(
                    paths, language, model, clean_audio=clean, cancel_event=cancel_event,
                    on_progress=lambda cur, total, p: self.after(0, self.status.configure, {"text": f"Transcribiendo {cur}/{total}: {p:.0%}"}))
                self.after(0, self._transcription_done, selected, events)
            except Exception as exc:
                self.after(0, self._transcription_failed, exc)
        threading.Thread(target=worker, daemon=True).start()

    def _transcription_done(self, selected, events) -> None:
        for (index, _), event in zip(selected, events):
            self.events[index] = event
            self.transcripts[index].delete("1.0", "end")
            self.transcripts[index].insert("1.0", event.transcript)
        if events:
            self._select_event(selected[0][0])
        self.cancel_event = None
        self.cancel_button.configure(state="disabled")
        self.status.configure(text=f"Transcripción completada: {len(events)} eventos.")

    def _transcription_failed(self, error: Exception) -> None:
        self.cancel_event = None
        self.cancel_button.configure(state="disabled")
        self.status.configure(text=f"Error al transcribir: {error}")

    def cancel_transcription(self) -> None:
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.status.configure(text="Se solicitó la cancelación.")

    # ---- exportación ----
    def export_report(self) -> None:
        target = filedialog.asksaveasfilename(title="Exportar diligencia", defaultextension=".docx", filetypes=[("Documento Word", "*.docx")])
        if not target:
            return
        values = [variable.get().strip() for variable in self.header_vars.values()]
        header = ReportHeader(" ".join(item for item in values[:2] if item), values[2], values[3], values[4], values[5])
        events = []
        for index, metadata in enumerate(self.metadata):
            event = self.events[index]
            event.fields = dict(metadata.fields)
            event.duration_s = _event_duration(event.fields) or event.duration_s
            event.outcome = self.outcomes[index].get()
            if not event.turns:
                event.transcript = self.transcripts[index].get("1.0", "end-1c")
            events.append(event)
        try:
            saved = self.controller.export_diligence(header, events, target)
        except (OSError, ValueError) as exc:
            messagebox.showerror("No se pudo exportar", str(exc), parent=self)
            return
        messagebox.showinfo("Informe exportado", f"Documento guardado en:\n{saved}", parent=self)

    def set_blocked(self, blocked: bool) -> None:
        state = "disabled" if blocked else "normal"
        self.transcribe_button.configure(state=state)
        self.suggest_button.configure(state=state)
