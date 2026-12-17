"""Focused, dual-source interview coaching experience."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
import customtkinter as ctk
import soundcard as sc

import config
from design.tokens import OSCURO
from infrastructure.services import (
    interview_live,
    interview_simulation,
    notebooklm_service,
    tts,
)
from infrastructure.services.candidate_listener import CandidateListener
from infrastructure.services.live_transcriber import DEFAULT_DIR, Transcriber
from .app_dialog import ask_input, show_error, show_info, show_warning
from .interview.active_view import build_active, set_transcripts_visible
from .interview.audio_sources import AudioSourceController
from .interview.constants import (
    FrameDeps,
    NEXT_QUESTION_GRACE_MS as _NEXT_QUESTION_GRACE_MS,
    RESOLVER_SUBJECT_SETTING_KEY,
    notebook_id_setting_key,
)
from .interview.context_manager import ContextController
from .interview.history_panel import HistoryPanel
from .interview.live_presenter import LivePresenter
from .interview.notebook_controller import NotebookController
from .interview.prep_view import (
    apply_simulation_mode_ui,
    build_closing,
    build_header,
    build_preparation,
    mode_labels,
)
from .interview.session_persistence import SessionPersistence
from .interview.session_runner import SessionRunner
from .interview.simulation_controller import SimulationController
from .interview.simulation_pacing import SimulationPacing
from .interview_config import MODE_LABELS
from .interview_material_ui import activate_material_card, on_local_subject_change
from .loading import LoadingText

P = OSCURO

# Referencias a módulos externos expuestas en la fachada para tests que parchean
# presentation.views.interview_frame.<modulo>.*
_PATCHED_MODULES = (config, interview_live, interview_simulation, notebooklm_service, sc, threading)


def _frame_deps() -> FrameDeps:
    return FrameDeps(
        show_error=lambda *a, **k: show_error(*a, **k),
        show_info=lambda *a, **k: show_info(*a, **k),
        show_warning=lambda *a, **k: show_warning(*a, **k),
        ask_input=lambda *a, **k: ask_input(*a, **k),
        tts_provider=lambda: tts,
        grace_ms_provider=lambda: _NEXT_QUESTION_GRACE_MS,
    )


def _ctrl(frame, attr: str, cls, *, with_deps: bool = True):
    inst = getattr(frame, attr, None)
    if isinstance(inst, cls):
        return inst
    return cls(frame, _frame_deps()) if with_deps else cls(frame)


class InterviewFrame(ctk.CTkFrame):
    """Guided preparation, active interview, and closing flow."""

    _on_local_subject_change = on_local_subject_change
    _widget_is_packed = staticmethod(SimulationController.widget_is_packed)
    _extract_cv_text = staticmethod(ContextController.extract_cv_text)

    def __init__(self, parent, fixed_mode: str | None = None):
        super().__init__(parent, fg_color="transparent")
        self._fixed_mode = fixed_mode if fixed_mode in MODE_LABELS.values() else None
        self.out_dir = DEFAULT_DIR
        self.interviewer_queue: queue.Queue[str] = queue.Queue()
        self.candidate_queue: queue.Queue[str] = queue.Queue()
        self.status_queue: queue.Queue[str] = queue.Queue()
        self.assist_queue: queue.Queue = queue.Queue()
        self.worker = Transcriber(self.interviewer_queue, self.status_queue)
        self.candidate_listener = CandidateListener(
            self.candidate_queue.put,
            self.status_queue.put,
            on_audio=self.worker.push_candidate_audio,
        )
        self._source_map: dict[str, tuple[str, object]] = {}
        self._microphone_map: dict[str, str | None] = {}
        self._notebook_map: dict[str, notebooklm_service.NotebookRef] = {}
        self._profile_map: dict[str, notebooklm_service.ProfileRef] = {}
        self._active_profile: str | None = None
        self._active_notebook_id: str | None = None
        self._active_notebook_title: str | None = None
        self._active_notebook_context: str | None = None
        self._notebook_sync_token: object | None = None
        self._catalog_requested = False
        self._session_ended = False
        self._session_paused = False
        self._mic_error_shown = False
        self._simulation_session = None
        self._simulation_type = "interview"
        self._simulation_answer_parts: list[str] = []
        self._simulation_answering = False
        self._simulation_busy = False
        self._simulation_current_question = ""
        self._pending_simulation_turn = None
        self._knowledge_check_after_id = None
        self._knowledge_dialog = None
        self._next_question_dialog = None
        self._next_question_after_id = None
        self._qa_history: list[dict] = []
        self._history_index: int | None = None
        self._history_open = False
        self._history_window = None

        deps = _frame_deps()
        self._audio_ctrl = AudioSourceController(self)
        self._context_ctrl = ContextController(self, deps)
        self._notebook_ctrl = NotebookController(self)
        self._sim_ctrl = SimulationController(self, deps)
        self._pacing_ctrl = SimulationPacing(self, deps)
        self._history_ctrl = HistoryPanel(self, deps)
        self._persist_ctrl = SessionPersistence(self, deps)
        self._runner_ctrl = SessionRunner(self, deps)
        self._live_ctrl = LivePresenter(self, deps)

        self._build_loaders()
        build_header(self)
        build_preparation(self)
        build_active(self)
        apply_simulation_mode_ui(self)
        build_closing(self)
        self.show_preparation()
        self.refresh_devices()
        self.after(3000, self._auto_refresh_audio_sources)
        self.after(100, self._drain_queues)

    # ------------------------------------------------------------------ loaders
    def _build_loaders(self) -> None:
        self._status_loader = LoadingText(
            self._label_writer("status_label"), self._after_safe, self._cancel_after, idle_prefix="●",
        )
        self._notebook_loader = LoadingText(
            self._label_writer("notebook_status"), self._after_safe, self._cancel_after,
        )
        self._question_loader = LoadingText(
            self._label_writer("question_label"), self._after_safe, self._cancel_after,
        )
        self._answer_loader = LoadingText(
            self._label_writer("answer_loading_label"), self._after_safe, self._cancel_after,
        )

    def _label_writer(self, attribute: str):
        def write(text: str, color=None) -> None:
            label = getattr(self, attribute, None)
            if label is None:
                return
            try:
                if color is None:
                    label.configure(text=text)
                else:
                    label.configure(text=text, text_color=color)
            except (RuntimeError, tk.TclError):
                pass

        return write

    def _after_safe(self, ms: int, callback):
        try:
            return self.after(ms, callback)
        except (RuntimeError, tk.TclError):
            return None

    def _cancel_after(self, token) -> None:
        try:
            self.after_cancel(token)
        except (RuntimeError, tk.TclError, ValueError):
            pass

    def _loaders(self):
        return (
            getattr(self, "_status_loader", None),
            getattr(self, "_notebook_loader", None),
            getattr(self, "_question_loader", None),
            getattr(self, "_answer_loader", None),
        )

    def destroy(self) -> None:
        for loader in self._loaders():
            if loader is not None:
                loader.stop()
        super().destroy()

    def _schedule_ui(self, callback) -> bool:
        try:
            self.after(0, callback)
        except (RuntimeError, tk.TclError):
            return False
        return True

    def _set_status(self, text: str, color: str | None = None, *, busy: bool = False) -> None:
        if color is None:
            color = P.danger if "error" in text.lower() else P.accent if "activ" in text.lower() else P.muted
        self._status_loader.show(text, color, busy=busy)

    def _set_notebook_status(self, text: str, color: str = P.muted, *, busy: bool = False) -> None:
        self._notebook_loader.show(text, color, busy=busy)

    def _set_question_text(self, text: str, *, busy: bool = False) -> None:
        self._question_loader.show(text, busy=busy)

    # -------------------------------------------------------------- navegación
    def _uses_notebooklm(self) -> bool:
        mode = getattr(self, "_current_mode", None)
        return mode == "practica_oral" or (mode is None and self._fixed_mode == "practica_oral")

    def open_catalog(self) -> None:
        if self._uses_notebooklm() and not self._catalog_requested:
            self._catalog_requested = True
            self._refresh_profiles()

    def _sync_material_panel(self, *, trigger_catalog: bool = False) -> None:
        if hasattr(self, "_material_host"):
            activate_material_card(
                self, use_notebooklm=self._uses_notebooklm(),
                setting_key=RESOLVER_SUBJECT_SETTING_KEY,
                legacy_key_fn=notebook_id_setting_key, trigger_catalog=trigger_catalog,
            )

    def _mode_labels(self) -> list[str]:
        return mode_labels(self._fixed_mode)

    def _apply_simulation_mode_ui(self) -> None:
        apply_simulation_mode_ui(self)

    def _set_transcripts_visible(self, visible: bool) -> None:
        set_transcripts_visible(self, visible)

    def show_preparation(self) -> None:
        self.active.pack_forget()
        self.closing.pack_forget()
        self.prep.pack(fill=tk.BOTH, expand=True, padx=24, pady=(0, 20))
        self._set_status("Preparación")

    def show_active(self) -> None:
        self.prep.pack_forget()
        self.closing.pack_forget()
        self.active.pack(fill=tk.BOTH, expand=True)
        if self.record_var.get():
            self._set_status("Grabando audio", P.danger)
        else:
            self._set_status("Sesión activa", P.accent)

    def show_closing(self) -> None:
        self.prep.pack_forget()
        self.active.pack_forget()
        self.closing.pack(fill=tk.X, padx=24, pady=(30, 20))
        interviewer_words = len(self.interviewer_box.get("1.0", tk.END).split())
        candidate_words = len(self.candidate_box.get("1.0", tk.END).split())
        self.closing_summary.configure(
            text=(
                f"Preguntas detectadas: {interviewer_words} palabras"
                if self._fixed_mode == "resolver"
                else f"Entrevistador: {interviewer_words} palabras · Vos: {candidate_words} palabras"
            )
        )
        recording = bool(self.record_var.get())
        self.closing_hint.configure(
            text=(
                "El audio se está guardando en Historial para que puedas escucharlo."
                if recording
                else "Solo se guardará el texto. Activá «Guardar audio» la próxima vez para poder reproducir."
            ),
            text_color=P.accent if recording else P.muted,
        )

    # ----------------------------------------------------- delegación a piezas
    def refresh_devices(self) -> None: _ctrl(self, "_audio_ctrl", AudioSourceController, with_deps=False).refresh_devices()
    def _refresh_audio_sources(self) -> None: _ctrl(self, "_audio_ctrl", AudioSourceController, with_deps=False).refresh_audio_sources()
    def _auto_refresh_audio_sources(self) -> None: _ctrl(self, "_audio_ctrl", AudioSourceController, with_deps=False).auto_refresh_audio_sources()

    def _load_setting(self, key: str) -> str | None: return _ctrl(self, "_context_ctrl", ContextController).load_setting(key)
    def _sync_written_box_state(self, *args) -> None: _ctrl(self, "_context_ctrl", ContextController).sync_written_box_state(*args)
    def _has_written_context(self) -> bool: return _ctrl(self, "_context_ctrl", ContextController).has_written_context()
    def _upload_cv_file(self) -> None: _ctrl(self, "_context_ctrl", ContextController).upload_cv_file()
    def _clear_written_context(self) -> None: _ctrl(self, "_context_ctrl", ContextController).clear_written_context()
    def _load_saved_mode_label(self) -> str: return _ctrl(self, "_context_ctrl", ContextController).load_saved_mode_label()
    def _on_mode_change(self, choice: str) -> None: _ctrl(self, "_context_ctrl", ContextController).on_mode_change(choice)
    def _lang_label_for(self, mode: str) -> str: return _ctrl(self, "_context_ctrl", ContextController).lang_label_for(mode)
    def _load_saved_lang_label(self) -> str: return _ctrl(self, "_context_ctrl", ContextController).load_saved_lang_label()
    def _on_lang_change(self, choice: str) -> None: _ctrl(self, "_context_ctrl", ContextController).on_lang_change(choice)
    def _load_saved_context(self, mode: str = "entrevista") -> str | None: return _ctrl(self, "_context_ctrl", ContextController).load_saved_context(mode)
    def _save_context(self, context: str, mode: str = "entrevista") -> None: _ctrl(self, "_context_ctrl", ContextController).save_context(context, mode)

    def _mark_notebook_connected(self, conectado: bool) -> None: _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).mark_connected(conectado)
    def _login_notebooklm(self) -> None: _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).login()
    def _refresh_profiles(self) -> None: _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).refresh_profiles()
    def _on_profile_change(self, choice: str) -> None: _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).on_profile_change(choice)
    def _refresh_notebooks(self) -> None: _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).refresh_notebooks()
    def _restore_saved_notebook(self) -> str | None: return _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).restore_saved_notebook()
    def _save_notebook_selection(self, notebook) -> None: _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).save_notebook_selection(notebook)
    def _on_notebook_change(self, choice: str) -> None: _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).on_notebook_change(choice)
    def _deactivate_notebook_context(self) -> None: _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).deactivate_context()
    def _select_written_context(self) -> None: _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).select_written_context()
    def _select_notebook_context(self) -> None: _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).select_notebook_context()
    def _apply_context_source_state(self) -> None: _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).apply_context_source_state()
    def _sync_notebook(self) -> None: _ctrl(self, "_notebook_ctrl", NotebookController, with_deps=False).sync_notebook()

    def _start_simulation(self, context: str, answer_lang: str, simulation_type: str = "interview") -> None: _ctrl(self, "_sim_ctrl", SimulationController).start(context, answer_lang, simulation_type)
    def _apply_simulation_turn(self, turn) -> None: _ctrl(self, "_sim_ctrl", SimulationController).apply_turn(turn)
    def _present_simulation_question(self, turn) -> None: _ctrl(self, "_sim_ctrl", SimulationController).present_question(turn)
    def _request_simulation_hint(self) -> None: _ctrl(self, "_sim_ctrl", SimulationController).request_hint()
    def _skip_mastered_question(self) -> None: _ctrl(self, "_sim_ctrl", SimulationController).skip_mastered_question()
    def _submit_dont_know(self) -> None: _ctrl(self, "_sim_ctrl", SimulationController).submit_dont_know()
    def _apply_simulation_hint(self, hint: str) -> None: _ctrl(self, "_sim_ctrl", SimulationController).apply_hint(hint)
    def _submit_simulation_answer(self) -> None: _ctrl(self, "_sim_ctrl", SimulationController).submit_answer()
    def _submit_drained_simulation_answer(self) -> None: _ctrl(self, "_sim_ctrl", SimulationController).submit_drained_answer()
    def _simulation_retry_buttons(self) -> list: return _ctrl(self, "_sim_ctrl", SimulationController).retry_buttons()
    def _simulation_failed(self, message: str) -> None: _ctrl(self, "_sim_ctrl", SimulationController).failed(message)
    def _finish_simulation(self) -> None: _ctrl(self, "_sim_ctrl", SimulationController).finish()

    def _speak_learning_feedback(self, turn) -> None: _ctrl(self, "_pacing_ctrl", SimulationPacing).speak_learning_feedback(turn)
    def _resume_simulation_answer_capture(self) -> None: _ctrl(self, "_pacing_ctrl", SimulationPacing).resume_answer_capture()
    def _start_simulation_answer(self) -> None: _ctrl(self, "_pacing_ctrl", SimulationPacing).start_answer()
    def _speak_simulation_question(self) -> None: _ctrl(self, "_pacing_ctrl", SimulationPacing).speak_question()
    def _question_speech_finished(self) -> None: _ctrl(self, "_pacing_ctrl", SimulationPacing).question_speech_finished()
    def _schedule_knowledge_check(self) -> None: _ctrl(self, "_pacing_ctrl", SimulationPacing).schedule_knowledge_check()
    def _cancel_knowledge_check(self) -> None: _ctrl(self, "_pacing_ctrl", SimulationPacing).cancel_knowledge_check()
    def _show_knowledge_check(self) -> None: _ctrl(self, "_pacing_ctrl", SimulationPacing).show_knowledge_check()
    def _dismiss_knowledge_dialog(self) -> None: _ctrl(self, "_pacing_ctrl", SimulationPacing).dismiss_knowledge_dialog()
    def _cancel_next_question_timer(self) -> None: _ctrl(self, "_pacing_ctrl", SimulationPacing).cancel_next_question_timer()
    def _show_next_question_dialog(self) -> None: _ctrl(self, "_pacing_ctrl", SimulationPacing).show_next_question_dialog()
    def _continue_to_next_question(self) -> None: _ctrl(self, "_pacing_ctrl", SimulationPacing).continue_to_next_question()

    def _build_history_bar(self, *, anchor) -> None: _ctrl(self, "_history_ctrl", HistoryPanel).build_bar(anchor=anchor)
    def _history_record(self, **kwargs) -> None: _ctrl(self, "_history_ctrl", HistoryPanel).record(**kwargs)
    def _history_render(self, index: int) -> None: _ctrl(self, "_history_ctrl", HistoryPanel).render(index)
    def _history_go(self, delta: int) -> None: _ctrl(self, "_history_ctrl", HistoryPanel).go(delta)
    def _history_latest(self) -> None: _ctrl(self, "_history_ctrl", HistoryPanel).latest()
    def _history_update_nav(self) -> None: _ctrl(self, "_history_ctrl", HistoryPanel).update_nav()
    def _show_history_window(self) -> None: _ctrl(self, "_history_ctrl", HistoryPanel).show_window()
    def _close_history_window(self) -> None: _ctrl(self, "_history_ctrl", HistoryPanel).close_window()
    def _fill_history_window(self) -> None: _ctrl(self, "_history_ctrl", HistoryPanel).fill_window()

    def _combined_transcript(self) -> str: return _ctrl(self, "_persist_ctrl", SessionPersistence).combined_transcript()
    def _register_in_history(self) -> None: _ctrl(self, "_persist_ctrl", SessionPersistence).register_in_history()
    def save_session(self) -> None: _ctrl(self, "_persist_ctrl", SessionPersistence).save_session()
    def discard_session(self) -> None: _ctrl(self, "_persist_ctrl", SessionPersistence).discard_session()

    def start_session(self) -> None: _ctrl(self, "_runner_ctrl", SessionRunner).start_session()
    def finish_session(self) -> None: _ctrl(self, "_runner_ctrl", SessionRunner).finish_session()
    def toggle_pause(self) -> None: _ctrl(self, "_runner_ctrl", SessionRunner).toggle_pause()
    def stop_session(self) -> None: _ctrl(self, "_runner_ctrl", SessionRunner).stop_session()
    def reset_session(self) -> None: _ctrl(self, "_runner_ctrl", SessionRunner).reset_session()

    def _drain_queues(self) -> None: _ctrl(self, "_live_ctrl", LivePresenter).drain_queues()
    def _append_batch(self, box, role: str, source: "queue.Queue[str]") -> None: _ctrl(self, "_live_ctrl", LivePresenter).append_batch(box, role, source)
    def _apply_assist(self, assist) -> None: _ctrl(self, "_live_ctrl", LivePresenter).apply_assist(assist)
    def _set_answer_loading(self, loading: bool) -> None: _ctrl(self, "_live_ctrl", LivePresenter).set_answer_loading(loading)
    def _set_box_text(self, box, text: str, keywords: bool = False, *, keep_view: bool = False) -> None: _ctrl(self, "_live_ctrl", LivePresenter).set_box_text(box, text, keywords, keep_view=keep_view)
    def _copy_text(self, text: str) -> None: _ctrl(self, "_live_ctrl", LivePresenter).copy_text(text)
    def _copy_reply(self, index: int) -> None: _ctrl(self, "_live_ctrl", LivePresenter).copy_reply(index)
    def _speak_reply(self, index: int) -> None: _ctrl(self, "_live_ctrl", LivePresenter).speak_reply(index)
    def _speak_word_at(self, event) -> str | None: return _ctrl(self, "_live_ctrl", LivePresenter).speak_word_at(event)
