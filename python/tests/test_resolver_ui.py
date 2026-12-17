"""UI and routing regression tests for the standalone question resolver."""

from __future__ import annotations

import os
import sqlite3
import tkinter as tk
import unittest
from contextlib import closing
from tempfile import TemporaryDirectory
from unittest import mock

import customtkinter as ctk

from design.tokens import OSCURO

import config
from infrastructure.services import notebooklm_service, resolver_material
from presentation.views.interview_frame import InterviewFrame, RESOLVER_SUBJECT_SETTING_KEY, notebook_id_setting_key
from presentation.views.practice_frame import PracticeFrame
from tools.ia_pilot_ingest import SCHEMA

class ResolverFrameTests(unittest.TestCase):
    # Un root de Tk por test agota el intérprete de Tcl alrededor de los 50
    # casos: a partir de ahí ``ctk.CTk()`` falla y la clase entera se saltea
    # sola. El root se comparte y lo que se rehace por test es el frame, que es
    # donde vive el estado que cada caso necesita limpio.
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = ctk.CTk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk is not available: {exc}")
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "root", None) is not None:
            cls.root.destroy()
            cls.root = None

    def setUp(self):
        fixture = self.enterContext(TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"AUDITEXT_RESOLVER_INDEX_DIR": fixture}))
        self.enterContext(mock.patch.object(config, "repository", None))
        self.frame = InterviewFrame(self.root, fixed_mode="resolver")
        self.frame.pack(fill="both", expand=True)
        self.root.update_idletasks()

    def tearDown(self):
        if hasattr(self, "frame"):
            self.frame.destroy()

    def test_notebook_refresh_ignores_ui_shutdown_from_worker(self):
        frame = mock.Mock()
        frame.after.side_effect = RuntimeError("main thread is not in main loop")
        # El guarda real vive en _schedule_ui: sobre un Mock puro devolvería otro
        # Mock y el test pasaría sin ejercitar nada.
        frame._schedule_ui = lambda callback: InterviewFrame._schedule_ui(
            frame, callback
        )

        def run_immediately(*, target, daemon):
            self.assertTrue(daemon)
            target()
            return mock.Mock()

        with (
            mock.patch.object(
                notebooklm_service,
                "list_notebooks",
                side_effect=notebooklm_service.NotebookLMError("offline"),
            ),
            mock.patch(
                "presentation.views.interview_frame.threading.Thread",
                side_effect=run_immediately,
            ),
        ):
            InterviewFrame._refresh_notebooks(frame)

        frame.after.assert_called()

    def test_profile_refresh_ignores_ui_shutdown_from_worker(self):
        frame = mock.Mock()
        frame.after.side_effect = RuntimeError("main thread is not in main loop")
        frame._schedule_ui = lambda callback: InterviewFrame._schedule_ui(
            frame, callback
        )

        def run_immediately(*, target, daemon):
            target()
            return mock.Mock()

        with (
            mock.patch.object(
                notebooklm_service,
                "list_profiles",
                side_effect=notebooklm_service.NotebookLMError("offline"),
            ),
            mock.patch(
                "presentation.views.interview_frame.threading.Thread",
                side_effect=run_immediately,
            ),
        ):
            InterviewFrame._refresh_profiles(frame)

        frame.after.assert_called()

    def _practice_frame(self):
        practice = PracticeFrame(self.root)
        self.addCleanup(practice.destroy)
        return practice

    def _load_two_profiles(self, practice):
        """Deja el frame con las dos cuentas cargadas y 'default' activa."""
        profiles = [
            notebooklm_service.ProfileRef("default", "joni@gmail.com"),
            notebooklm_service.ProfileRef("personal2", "tecno@gmail.com"),
        ]
        practice._profile_map = {p.label: p for p in profiles}
        practice.profile_combo.configure(values=[p.label for p in profiles])
        practice.profile_var.set(profiles[0].label)
        practice._active_profile = "default"
        return profiles

    def test_notebooks_are_listed_under_the_chosen_account(self):
        practice = self._practice_frame()
        profiles = self._load_two_profiles(practice)
        calls = []

        def fake_list(profile=None):
            calls.append(profile)
            return [notebooklm_service.NotebookRef("nb-2", "CIBERDELITO", 42)]

        def run_immediately(*, target, daemon):
            target()
            return mock.Mock()

        with (
            mock.patch.object(notebooklm_service, "list_notebooks", fake_list),
            mock.patch(
                "presentation.views.interview_frame.threading.Thread",
                side_effect=run_immediately,
            ),
            mock.patch.object(
                practice, "after", lambda _delay, callback: callback()
            ),
        ):
            practice._on_profile_change(profiles[1].label)

        self.assertEqual(practice._active_profile, "personal2")
        self.assertEqual(calls, ["personal2"])
        self.assertIn(
            "CIBERDELITO · 42 fuentes", practice.notebook_combo.cget("values")
        )

    def test_switching_account_drops_the_previous_subject_material(self):
        practice = self._practice_frame()
        profiles = self._load_two_profiles(practice)
        practice._notebook_map = {
            "FISICA I · 10 fuentes": notebooklm_service.NotebookRef(
                "nb-1", "FISICA I", 10
            )
        }
        practice.notebook_var.set("FISICA I · 10 fuentes")
        practice._active_notebook_id = "nb-1"
        practice._active_notebook_title = "FISICA I"
        practice._active_notebook_context = "[NotebookLM · FISICA I]\nmaterial"

        with mock.patch.object(practice, "_refresh_notebooks"):
            practice._on_profile_change(profiles[1].label)

        # Arrancar la sesión con material de la cuenta anterior sería peor que
        # no tener material: nada avisa que el temario no es el que se ve.
        self.assertIsNone(practice._active_notebook_context)
        self.assertIsNone(practice._active_notebook_id)
        self.assertEqual(practice._notebook_map, {})
        self.assertEqual(practice.notebook_var.get(), "Seleccioná una materia…")

    def test_a_late_catalog_from_the_old_account_is_discarded(self):
        practice = self._practice_frame()
        self._load_two_profiles(practice)

        def run_immediately(*, target, daemon):
            target()
            return mock.Mock()

        def fake_list(profile=None):
            # El usuario cambia de cuenta mientras la consulta está en vuelo.
            practice._active_profile = "personal2"
            return [notebooklm_service.NotebookRef("nb-1", "FISICA I", 10)]

        with (
            mock.patch.object(notebooklm_service, "list_notebooks", fake_list),
            mock.patch(
                "presentation.views.interview_frame.threading.Thread",
                side_effect=run_immediately,
            ),
            mock.patch.object(
                practice, "after", lambda _delay, callback: callback()
            ),
        ):
            practice._refresh_notebooks()

        self.assertNotIn("FISICA I · 10 fuentes", practice.notebook_combo.cget("values"))
        self.assertEqual(practice._notebook_map, {})

    def test_each_account_remembers_its_own_subject(self):
        from presentation.views.interview_frame import notebook_id_setting_key

        self.assertNotEqual(
            notebook_id_setting_key("default"),
            notebook_id_setting_key("personal2"),
        )

    def test_resolver_interface_is_spanish_and_question_focused(self):
        self.assertEqual(self.frame.mode_var.get(), "Resolver preguntas")
        self.assertEqual(
            list(self.frame.mode_combo.cget("values")),
            ["Resolver preguntas", "Examen oral (respuestas completas)", "Práctica oral con profesor IA"],
        )
        self.assertEqual(self.frame.lang_var.get(), "Español")
        self.assertIn("TU RESPUESTA", self.frame.mic_label.cget("text"))
        self.assertIn("MICRÓFONO", self.frame.mic_label.cget("text"))
        self.assertEqual(
            self.frame.question_label.cget("text"),
            "Esperando una pregunta...",
        )
        self.assertTrue(bool(self.frame.transcripts_frame.grid_info()))
        self.assertIs(self.frame.transcripts_frame.master, self.frame.reply_panel.side_frame)
        self.assertTrue(bool(self.frame.interviewer_transcript_label.grid_info()))
        self.assertTrue(bool(self.frame.interviewer_box.grid_info()))
        self.assertFalse(bool(self.frame.candidate_transcript_label.grid_info()))
        self.assertFalse(bool(self.frame.candidate_box.grid_info()))
        self.assertTrue(bool(self.frame.source_combo.grid_info()))
        # Dos columnas: respuesta principal a la izquierda; ideas, detalles y escucha a la derecha.
        main, details = self.frame.reply_boxes
        self.assertIs(main.master, self.frame.reply_panel.main_card)
        self.assertIs(details.master, self.frame.reply_panel.side_frame)
        self.assertEqual(int(self.frame.reply_panel.main_card.grid_info()["column"]), 0)
        self.assertEqual(int(self.frame.reply_panel.side_frame.grid_info()["column"]), 1)
        self.assertEqual(self.frame.reply_titles[0].cget("text"), "PARA DECIR")
        self.assertTrue(hasattr(self.frame, "notebook_combo"))
        self.assertEqual(self.frame.notebook_var.get(), "Seleccioná una materia…")
        self.assertTrue(self.frame.use_written_context_var.get())
        for control in ("use_notebook_var", "profile_combo", "notebook_conn_label",
                        "notebook_login_button", "notebook_refresh_button", "notebook_sync_button"):
            self.assertFalse(hasattr(self.frame, control), control)
        self.assertEqual(self.frame.notebook_combo.cget("state"), "disabled")
        self.assertEqual(self.frame.notebook_combo.cget("values"), [])
        self.assertIn("No hay materias indexadas", self.frame.notebook_status.cget("text"))

    def test_academic_practice_is_a_separate_professor_module(self):
        practice = PracticeFrame(self.root)
        try:
            practice.pack(fill="both", expand=True)
            self.root.update_idletasks()
            self.assertEqual(practice._current_mode, "practica_oral")
            self.assertEqual(
                list(practice.mode_combo.cget("values")),
                ["Práctica oral con profesor IA"],
            )
            self.assertIn("Práctica oral", practice.header_title.cget("text"))
            self.assertFalse(bool(practice.source_combo.grid_info()))
            self.assertTrue(bool(practice.candidate_box.grid_info()))
            self.assertTrue(hasattr(practice, "hint_button"))
            self.assertTrue(hasattr(practice, "dont_know_button"))
            self.assertIn("No lo sé", practice.dont_know_button.cget("text"))
            self.assertTrue(hasattr(practice, "start_answer_button"))
            self.assertIn(
                "Voy con mi respuesta",
                practice.start_answer_button.cget("text"),
            )
            self.assertTrue(hasattr(practice, "read_question_button"))
            self.assertTrue(hasattr(practice, "stop_button"))
            self.assertTrue(hasattr(practice, "mastered_button"))
            for button in (
                practice.read_question_button,
                practice.dont_know_button,
                practice.hint_button,
                practice.start_answer_button,
                practice.stop_button,
            ):
                self.assertEqual(int(button.cget("height")), 38)
                self.assertEqual(int(button.cget("corner_radius")), 6)  # DESIGN.md: radio 6 en botones
            self.assertEqual(
                practice.start_answer_button.cget("text_color"), OSCURO.on_accent
            )
            self.assertEqual(
                practice.dont_know_button.cget("text_color"), OSCURO.text
            )
            self.assertEqual(
                practice.read_question_button.cget("border_color"), OSCURO.line
            )
            self.assertEqual(
                practice.hint_button.cget("text_color_disabled"), OSCURO.muted
            )
            self.assertGreaterEqual(int(practice.candidate_box.cget("height")), 140)
            self.assertIs(practice.support_frame.master, practice.reply_panel.side_frame)
            self.assertEqual(len(practice.reply_boxes), 2)
            self.assertTrue(hasattr(practice, "notebook_login_button"))
            self.assertTrue(practice.use_notebook_var.get())
            self.assertFalse(practice.use_written_context_var.get())
            self.assertEqual(practice.notebook_login_button.cget("state"), "normal")
            self.assertIn("DEVOLUCIÓN", practice.reply_titles[0].cget("text"))
            self.assertIn(
                "después de responder",
                practice.reply_boxes[0].get("1.0", "end").lower(),
            )
        finally:
            practice.destroy()

    def test_practice_questions_use_the_synced_notebook_material(self):
        practice = PracticeFrame(self.root)
        try:
            practice._active_notebook_id = "uml"
            practice._active_notebook_title = "UML"
            practice._active_notebook_context = "[NotebookLM · UML]\nClases y objetos"
            practice.use_notebook_var.set(True)
            practice.use_written_context_var.set(False)
            previous_repository = config.repository
            config.repository = None
            try:
                with (
                    mock.patch(
                        "presentation.views.interview_frame.interview_simulation.is_configured",
                        return_value=True,
                    ),
                    mock.patch.object(practice, "_start_simulation") as start,
                ):
                    practice.start_session()
            finally:
                config.repository = previous_repository

            self.assertIn("Clases y objetos", start.call_args.args[0])
            self.assertEqual(start.call_args.args[2], "academic")
        finally:
            practice.destroy()

    def test_next_simulation_question_resumes_the_existing_microphone_listener(self):
        self.frame._simulation_session = mock.Mock(answer_lang="es", state="waiting_answer")
        self.frame.candidate_listener.is_running = mock.Mock(return_value=True)
        self.frame.candidate_listener.resume = mock.Mock()
        turn = mock.Mock(
            action="follow_up",
            question="¿Por qué una clase no es una instancia?",
            feedback="Bien encaminado.",
            improvements=(),
            strengths=(),
        )

        self.frame._apply_simulation_turn(turn)

        self.frame.candidate_listener.resume.assert_called_once_with()

    def test_academic_professor_reads_every_question_before_listening(self):
        self.frame._simulation_session = mock.Mock(
            answer_lang="es", state="waiting_answer", simulation_type="academic"
        )
        self.frame.candidate_listener.is_running = mock.Mock(return_value=True)
        self.frame.candidate_listener.pause = mock.Mock()
        self.frame.candidate_listener.resume = mock.Mock()
        original_after = self.frame.after
        self.frame.after = mock.Mock(side_effect=lambda _delay, callback: callback())
        turn = mock.Mock(
            action="next_topic",
            question="¿Qué significa equifinalidad?",
            feedback="",
            improvements=(),
            strengths=(),
            example_answer="",
        )

        with mock.patch(
            "presentation.views.interview_frame.tts.speak_async"
        ) as speak:
            self.frame._apply_simulation_turn(turn)

        speak.assert_called_once()
        self.assertEqual(
            speak.call_args.args[0], "¿Qué significa equifinalidad?"
        )
        self.frame.candidate_listener.resume.assert_not_called()

        speak.call_args.kwargs["on_done"]()
        self.frame.candidate_listener.resume.assert_not_called()
        self.assertEqual(self.frame.start_answer_button.cget("state"), "normal")
        self.assertEqual(self.frame.complete_answer_button.cget("state"), "disabled")
        self.frame.after = original_after

    def test_simulation_feedback_shows_an_improved_answer_example(self):
        self.frame._simulation_session = mock.Mock(answer_lang="es", state="waiting_answer")
        self.frame.candidate_listener.is_running = mock.Mock(return_value=True)
        self.frame.candidate_listener.resume = mock.Mock()
        turn = mock.Mock(
            action="follow_up",
            question="¿Qué diferencia existe entre ambos sistemas?",
            feedback="La idea principal está encaminada.",
            improvements=("Explicar qué estados comparten.",),
            strengths=("Identificaste la finalidad.",),
            example_answer=(
                "Un sistema equifinal puede llegar al mismo resultado desde "
                "condiciones iniciales diferentes."
            ),
        )

        self.frame._apply_simulation_turn(turn)

        improvement = self.frame.reply_boxes[1].get("1.0", "end")
        self.assertIn("Para mejorar", improvement)
        self.assertIn("Ejemplo de respuesta mejorada", improvement)
        self.assertIn("condiciones iniciales diferentes", improvement)

    def test_confirming_simulation_answer_clears_student_text_for_next_turn(self):
        self.frame._simulation_session = mock.Mock(state="waiting_answer")
        self.frame._simulation_answer_parts = ["Mi respuesta actual."]
        self.frame.candidate_box.insert("1.0", "Mi respuesta actual.")
        self.frame.candidate_listener.pause = mock.Mock()

        self.frame._simulation_busy = True
        with mock.patch(
            "presentation.views.interview_frame.threading.Thread"
        ):
            self.frame._submit_drained_simulation_answer()

        self.assertEqual(
            self.frame.candidate_box.get("1.0", "end").strip(), ""
        )

    def test_dont_know_submits_a_teaching_request(self):
        self.frame._simulation_session = mock.Mock(state="waiting_answer")
        self.frame._simulation_busy = False

        with mock.patch.object(
            self.frame, "_submit_simulation_answer"
        ) as submit:
            self.frame._submit_dont_know()

        self.assertEqual(
            self.frame._simulation_answer_parts,
            ["No lo sé. Explicame el concepto y mostrame un ejemplo."],
        )
        submit.assert_called_once_with()

    def test_academic_question_waits_for_explicit_answer_start(self):
        self.frame._simulation_session = mock.Mock(
            answer_lang="es", simulation_type="academic"
        )
        self.frame._session_ended = False
        self.frame.candidate_listener.is_running = mock.Mock(return_value=True)
        self.frame.candidate_listener.resume = mock.Mock()
        original_after = self.frame.after
        self.frame.after = mock.Mock(return_value="knowledge-timer")

        self.frame._question_speech_finished()

        self.frame.candidate_listener.resume.assert_not_called()
        self.assertEqual(self.frame.start_answer_button.cget("state"), "normal")
        self.assertEqual(self.frame.complete_answer_button.cget("state"), "disabled")
        self.frame.after.assert_called_once_with(
            10_000, self.frame._show_knowledge_check
        )
        self.assertEqual(self.frame._knowledge_check_after_id, "knowledge-timer")
        self.frame.after = original_after

    def test_start_answer_clears_previous_text_and_opens_microphone_boundary(self):
        self.frame._simulation_session = mock.Mock(
            answer_lang="es", simulation_type="academic"
        )
        self.frame._simulation_answer_parts = ["Texto anterior"]
        self.frame.candidate_box.insert("1.0", "Texto anterior")
        self.frame.candidate_queue.put("Audio anterior")
        self.frame.candidate_listener.is_running = mock.Mock(return_value=True)
        self.frame.candidate_listener.resume = mock.Mock()

        self.frame._start_simulation_answer()

        self.assertTrue(self.frame._simulation_answering)
        self.assertEqual(self.frame._simulation_answer_parts, [])
        self.assertEqual(self.frame.candidate_box.get("1.0", "end").strip(), "")
        self.assertTrue(self.frame.candidate_queue.empty())
        self.frame.candidate_listener.resume.assert_called_once_with()
        self.assertEqual(self.frame.start_answer_button.cget("state"), "disabled")
        self.assertEqual(self.frame.complete_answer_button.cget("state"), "normal")

    def test_academic_transcription_is_ignored_before_answer_start(self):
        self.frame._simulation_session = mock.Mock(
            state="waiting_answer", simulation_type="academic"
        )
        self.frame._simulation_answering = False
        self.frame.candidate_queue.put("Ruido antes de empezar")

        self.frame._append_batch(
            self.frame.candidate_box, "candidate", self.frame.candidate_queue
        )

        self.assertEqual(self.frame._simulation_answer_parts, [])
        self.assertEqual(self.frame.candidate_box.get("1.0", "end").strip(), "")

    def test_academic_feedback_waits_for_user_before_showing_next_question(self):
        self.frame._simulation_session = mock.Mock(
            answer_lang="es", state="waiting_answer", simulation_type="academic"
        )
        self.frame.question_label.configure(text="Pregunta actual")
        turn = mock.Mock(
            action="follow_up",
            question="Pregunta siguiente",
            feedback="Primero revisemos el concepto.",
            improvements=("Diferenciar entrada y salida.",),
            strengths=(),
            example_answer="Una respuesta correcta de ejemplo.",
        )

        with mock.patch.object(
            self.frame, "_speak_learning_feedback"
        ) as speak_feedback:
            self.frame._apply_simulation_turn(turn)

        self.assertEqual(self.frame.question_label.cget("text"), "Pregunta actual")
        self.assertIs(self.frame._pending_simulation_turn, turn)
        speak_feedback.assert_called_once_with(turn)

    def test_learning_feedback_is_read_before_next_question_modal(self):
        self.frame._simulation_session = mock.Mock(answer_lang="es")
        turn = mock.Mock(
            feedback="La diferencia central está en el estado inicial.",
            improvements=("Nombrar el resultado final.",),
            example_answer="Distintos estados iniciales pueden llegar al mismo final.",
        )
        original_after = self.frame.after
        self.frame.after = mock.Mock(side_effect=lambda _delay, callback: callback())
        self.frame._show_next_question_dialog = mock.Mock()

        with mock.patch(
            "presentation.views.interview_frame.tts.speak_async"
        ) as speak:
            self.frame._speak_learning_feedback(turn)

        spoken = speak.call_args.args[0]
        self.assertIn("La diferencia central", spoken)
        self.assertIn("Ejemplo de respuesta mejorada", spoken)
        self.frame._show_next_question_dialog.assert_not_called()

        speak.call_args.kwargs["on_done"]()
        self.frame._show_next_question_dialog.assert_called_once_with()
        self.frame.after = original_after

    def test_academic_practice_export_keeps_questions_answers_and_feedback(self):
        self.frame._simulation_session = mock.Mock()
        self.frame._simulation_session.report.return_value = "Fortalezas: definición clara."
        self.frame.interviewer_box.insert("1.0", "¿Qué es una clase?")
        self.frame.candidate_box.insert("1.0", "Es una plantilla para crear objetos.")

        combined = self.frame._combined_transcript()

        self.assertIn("PROFESOR IA\n¿Qué es una clase?", combined)
        self.assertIn("ESTUDIANTE\nEs una plantilla", combined)
        self.assertIn("DEVOLUCIÓN\nFortalezas", combined)

    def test_interview_offers_ai_simulation_with_explicit_answer_boundary(self):
        interview = InterviewFrame(self.root)
        try:
            self.assertIn(
                "Simulacro con IA",
                list(interview.mode_combo.cget("values")),
            )
            interview.mode_var.set("Simulacro con IA")
            interview._on_mode_change("Simulacro con IA")

            self.assertEqual(interview._current_mode, "simulacro")
            self.assertEqual(interview.start_button.cget("text"), "Iniciar simulacro")
            self.assertTrue(hasattr(interview, "complete_answer_button"))
        finally:
            interview.destroy()

    def test_context_sources_can_be_enabled_together(self):
        practice = self._practice_frame()
        practice.use_written_context_var.set(True)
        practice._select_notebook_context()
        practice.use_notebook_var.set(True)
        practice._select_notebook_context()
        self.assertTrue(practice.use_notebook_var.get())
        self.assertTrue(practice.use_written_context_var.get())
        self.assertEqual(practice.context_box._textbox.cget("state"), "normal")
        self.assertEqual(practice.notebook_combo.cget("state"), "readonly")
        self.assertEqual(practice.start_button.cget("state"), "disabled")

        practice.use_notebook_var.set(False)
        practice._select_notebook_context()

        self.assertTrue(practice.use_written_context_var.get())
        self.assertFalse(practice.use_notebook_var.get())

    def test_audio_apps_can_refresh_after_chrome_starts(self):
        with mock.patch(
            "infrastructure.audio.process_loopback.list_audio_apps",
            return_value=[("chrome.exe", 4242)],
        ):
            self.frame._refresh_audio_sources()

        values = list(self.frame.source_combo.cget("values"))
        self.assertTrue(any("chrome.exe" in value for value in values))
        self.assertTrue(hasattr(self.frame, "refresh_sources_button"))

    def test_audio_source_refresh_preserves_current_selection(self):
        label = "App: chrome.exe (PID 4242)"
        self.frame._source_map[label] = ("app", 4242)
        self.frame.source_var.set(label)

        with mock.patch(
            "infrastructure.audio.process_loopback.list_audio_apps",
            return_value=[("chrome.exe", 4242), ("vlc.exe", 99)],
        ):
            self.frame._refresh_audio_sources()

        self.assertEqual(self.frame.source_var.get(), label)
        self.assertEqual(self.frame.context_box._textbox.cget("state"), "normal")
        self.assertEqual(self.frame.notebook_combo.cget("state"), "disabled")
        self.assertEqual(self.frame.start_button.cget("state"), "disabled")

        self.frame.context_box.delete("1.0", "end")
        self.frame.context_box.insert("1.0", "Unidad 1: derivadas")
        self.frame._apply_context_source_state()

        self.assertEqual(self.frame.start_button.cget("state"), "normal")

    def test_start_is_locked_until_some_material_is_loaded(self):
        self.frame.context_box.delete("1.0", "end")
        self.frame._apply_context_source_state()

        self.assertEqual(self.frame.start_button.cget("state"), "disabled")
        self.assertIn("Cargá el material", self.frame.start_ready_label.cget("text"))

        self.frame.context_box.insert("1.0", "Temario de Álgebra")
        self.frame._apply_context_source_state()

        self.assertEqual(self.frame.start_button.cget("state"), "normal")
        self.assertIn("Contexto escrito", self.frame.start_ready_label.cget("text"))

    def test_synced_subject_stays_ready_after_typing(self):
        practice = self._practice_frame()
        practice.use_notebook_var.set(True)
        practice._active_notebook_id = "nb-1"
        practice._active_notebook_title = "Álgebra"
        practice._active_notebook_context = "[NotebookLM · Álgebra]\nUnidad 1"
        practice.context_box.delete("1.0", "end")
        practice._apply_context_source_state()

        self.assertIn("lista para usar", practice.notebook_status.cget("text"))

        # A keystroke in the written box used to wipe the ready message even
        # though the material was still loaded.
        practice.context_box.insert("1.0", "a")
        practice._apply_context_source_state()

        self.assertIn("Álgebra", practice.notebook_status.cget("text"))
        self.assertIn("lista", practice.notebook_status.cget("text"))
        self.assertEqual(practice.start_button.cget("state"), "normal")

    def test_last_subject_is_restored_from_the_local_cache(self):
        practice = self._practice_frame()
        notebook = notebooklm_service.NotebookRef(
            id="nb-1", title="Álgebra", source_count=3
        )
        practice._notebook_map = {notebook.label: notebook}
        practice._active_profile = "default"
        settings = {
            notebook_id_setting_key("default"): "nb-1",
            notebooklm_service.study_context_key("default", "nb-1"): "[NotebookLM · Álgebra]\nUnidad 1",
        }

        with mock.patch.object(
            practice, "_load_setting", side_effect=settings.get
        ):
            label = practice._restore_saved_notebook()

        self.assertEqual(label, notebook.label)
        self.assertEqual(practice._active_notebook_id, "nb-1")
        self.assertEqual(practice._active_notebook_title, "Álgebra")
        self.assertIn("Unidad 1", practice._active_notebook_context)

    def test_resolver_refuses_to_start_without_material(self):
        self.frame.context_box.delete("1.0", "end")
        with (
            mock.patch(
                "presentation.views.interview_frame.interview_live.is_configured",
                return_value=True,
            ),
            mock.patch(
                "presentation.views.interview_frame.show_warning"
            ) as warning,
            mock.patch.object(self.frame.worker, "start") as worker_start,
        ):
            self.frame.start_session()

        warning.assert_called_once()
        worker_start.assert_not_called()

    def test_resolver_routes_system_as_question_and_mic_as_user(self):
        self.frame.context_box.delete("1.0", "end")
        self.frame.context_box.insert("1.0", "Temario de la materia")
        selected_source = self.frame._source_map.get(
            self.frame.source_var.get()
        )
        selected_mic = self.frame._microphone_map.get(self.frame.mic_var.get())
        previous_repository = config.repository
        config.repository = None
        try:
            with (
                mock.patch(
                    "presentation.views.interview_frame.interview_live.is_configured",
                    return_value=True,
                ),
                mock.patch.object(self.frame.worker, "start") as worker_start,
                mock.patch.object(
                    self.frame.candidate_listener, "start"
                ) as candidate_start,
            ):
                self.frame.start_session()
        finally:
            config.repository = previous_repository

        worker_start.assert_called_once()
        kwargs = worker_start.call_args.kwargs
        self.assertEqual(
            (kwargs["source_type"], kwargs["source_val"]),
            selected_source,
        )
        self.assertEqual(kwargs["interview_assist_mode"], "resolver")
        self.assertEqual(kwargs["interview_answer_lang"], "es")
        candidate_start.assert_called_once_with(
            selected_mic, language="es"
        )

    def test_oral_exam_accepts_a_course_program_or_schedule(self):
        self.frame.mode_combo.set("Examen oral (respuestas completas)")
        self.frame._on_mode_change("Examen oral (respuestas completas)")

        self.assertEqual(
            self.frame.context_label.cget("text"),
            "PROGRAMA / TEMARIO / CRONOGRAMA",
        )
        self.assertIn("programa", self.frame.context_box.get("1.0", "end").lower())
        self.assertIn("cronograma", self.frame.context_box.get("1.0", "end").lower())

    def test_written_context_can_be_cleared(self):
        self.frame.context_box.delete("1.0", "end")
        self.frame.context_box.insert("1.0", "Contenido para eliminar")

        self.frame.clear_context_button.invoke()

        self.assertEqual(self.frame.context_box.get("1.0", "end").strip(), "")

    def test_saved_resolution_includes_question_suggestions_and_user_answer(self):
        self.frame.interviewer_box.insert("1.0", "¿Qué es la fotosíntesis?")
        self.frame.candidate_box.insert("1.0", "Es el proceso que transforma la luz.")
        self.frame.reply_boxes[0]._reply_text = "La fotosíntesis convierte energía lumínica en química."
        self.frame.reply_boxes[1]._reply_text = "La planta usa la luz del sol para fabricar su alimento."

        combined = self.frame._combined_transcript()

        self.assertIn("PREGUNTA\n¿Qué es la fotosíntesis?", combined)
        self.assertIn("RESPUESTA CORTA\nLa fotosíntesis", combined)
        self.assertIn("RESPUESTA AMPLIADA\nLa planta usa", combined)
        self.assertIn("TU RESPUESTA\nEs el proceso", combined)

    def _ask(self, question: str, short: str, detail: str = "", *, partial=False, loading=None):
        """Feed one coach answer through the same path the Live session uses.

        ``loading`` reproduces the status that opens a generation. It fires once
        per question, not once per delta: the sealing delta of a stream that
        already started closes that same turn.
        """
        if loading is None:
            loading = not partial
        if loading:
            self.frame._set_answer_loading(True)
        self.frame._apply_assist(
            mock.Mock(
                pregunta_es=question,
                respuestas=[short, detail],
                marcadas=[short, detail],
                ideas_clave=[],
                partial=partial,
            )
        )

    def test_every_answer_is_kept_in_the_session_history(self):
        self._ask("¿Qué es una clase?", "Un molde para crear objetos.")
        self._ask("¿Y un objeto?", "Una instancia concreta de una clase.")
        self._ask("¿Qué es la herencia?", "Reusar el comportamiento de otra clase.")

        self.assertEqual(len(self.frame._qa_history), 3)
        self.assertEqual(
            [entry["pregunta"] for entry in self.frame._qa_history],
            ["¿Qué es una clase?", "¿Y un objeto?", "¿Qué es la herencia?"],
        )
        # En modo vivo se sigue viendo la última, como antes.
        self.assertEqual(
            self.frame.reply_boxes[0]._reply_text,
            "Reusar el comportamiento de otra clase.",
        )

    def test_going_back_shows_the_previous_question_and_answer(self):
        self._ask("¿Qué es una clase?", "Un molde para crear objetos.")
        self._ask("¿Y un objeto?", "Una instancia concreta de una clase.")
        self._ask("¿Qué es la herencia?", "Reusar el comportamiento de otra clase.")

        self.frame._history_go(-1)

        self.assertEqual(self.frame._history_index, 1)
        self.assertEqual(self.frame.question_label.cget("text"), "¿Y un objeto?")
        self.assertEqual(
            self.frame.reply_boxes[0]._reply_text,
            "Una instancia concreta de una clase.",
        )
        self.assertEqual(self.frame.history_counter.cget("text"), "Pregunta 2 de 3")

    def test_a_new_answer_does_not_steal_the_screen_while_browsing(self):
        self._ask("Uno", "Respuesta uno.")
        self._ask("Dos", "Respuesta dos.")
        self._ask("Tres", "Respuesta tres.")
        self.frame._history_go(-1)

        self._ask("Cuatro", "Respuesta cuatro.")

        # Se graba, pero la pantalla sigue en el turno que estaba leyendo.
        self.assertEqual(len(self.frame._qa_history), 4)
        self.assertEqual(self.frame.question_label.cget("text"), "Dos")
        self.assertEqual(self.frame.reply_boxes[0]._reply_text, "Respuesta dos.")
        self.assertEqual(self.frame.history_counter.cget("text"), "Pregunta 2 de 4")
        self.assertIn("2 respuestas nuevas", self.frame.history_hint.cget("text"))

        self.frame._history_latest()

        self.assertIsNone(self.frame._history_index)
        self.assertEqual(self.frame.question_label.cget("text"), "Cuatro")
        self.assertEqual(self.frame.reply_boxes[0]._reply_text, "Respuesta cuatro.")
        self.assertEqual(self.frame.history_hint.cget("text"), "")

    def test_streaming_partials_fill_one_turn_instead_of_many(self):
        self.frame._set_answer_loading(True)
        self._ask("", "La fotosíntesis convier", partial=True)
        self._ask("¿Qué es la fotosíntesis?", "La fotosíntesis convierte luz.", partial=True)
        self._ask(
            "¿Qué es la fotosíntesis?",
            "La fotosíntesis convierte luz.",
            "La planta fabrica su alimento.",
            loading=False,
        )

        self.assertEqual(len(self.frame._qa_history), 1)
        entry = self.frame._qa_history[0]
        self.assertEqual(entry["pregunta"], "¿Qué es la fotosíntesis?")
        self.assertEqual(entry["respuestas"][0], "La fotosíntesis convierte luz.")
        self.assertEqual(entry["respuestas"][1], "La planta fabrica su alimento.")

    def test_saved_session_keeps_every_question_not_just_the_last(self):
        self._ask("¿Qué es una clase?", "Un molde.", "Define atributos y métodos.")
        self._ask("¿Y un objeto?", "Una instancia.", "Ocupa memoria en tiempo de ejecución.")
        self.frame.candidate_box.insert("1.0", "Creo que es un molde.")
        self.frame.interviewer_box.insert("1.0", "que es una clase\ny un objeto")

        combined = self.frame._combined_transcript()

        self.assertIn("PREGUNTA 1\n¿Qué es una clase?", combined)
        self.assertIn("RESPUESTA CORTA\nUn molde.", combined)
        self.assertIn("PREGUNTA 2\n¿Y un objeto?", combined)
        self.assertIn("RESPUESTA AMPLIADA\nOcupa memoria", combined)
        self.assertIn("TU RESPUESTA\nCreo que es un molde.", combined)
        # El crudo del micrófono se guarda además de la glosa limpia.
        self.assertIn("TRANSCRIPCIÓN ESCUCHADA\nque es una clase", combined)

    def test_navigation_bar_stays_hidden_until_there_is_something_to_go_back_to(self):
        self._ask("Única pregunta", "Única respuesta.")

        self.assertEqual(self.frame.history_bar.winfo_manager(), "")

        self._ask("Segunda pregunta", "Segunda respuesta.")

        self.assertEqual(self.frame.history_bar.winfo_manager(), "pack")

    def test_copy_uses_the_turn_on_screen_not_the_latest_one(self):
        self._ask("Uno", "Respuesta uno.")
        self._ask("Dos", "Respuesta dos.")
        self.frame._history_go(-1)
        self.frame._set_status = mock.Mock()

        self.frame._copy_reply(0)

        self.assertEqual(self.frame.clipboard_get(), "Respuesta uno.")

    def _simulation_turn(self, question, feedback="", strengths=()):
        return mock.Mock(
            action="follow_up",
            question=question,
            feedback=feedback,
            improvements=(),
            strengths=strengths,
            example_answer="",
        )

    def test_simulation_pairs_each_question_with_its_own_feedback(self):
        self.frame._simulation_session = mock.Mock(answer_lang="es", state="waiting_answer")
        self.frame.candidate_listener.is_running = mock.Mock(return_value=True)
        self.frame.candidate_listener.resume = mock.Mock()

        self.frame._apply_simulation_turn(self._simulation_turn("¿Qué es un sistema?"))
        self.frame._apply_simulation_turn(
            self._simulation_turn(
                "¿Y la equifinalidad?",
                feedback="Bien la primera.",
                strengths=("Definiste el límite.",),
            )
        )

        # La devolución llega junto con la pregunta siguiente, pero pertenece a
        # la anterior: tiene que quedar en ese turno, no en el nuevo.
        self.assertEqual(len(self.frame._qa_history), 2)
        first, second = self.frame._qa_history
        self.assertEqual(first["pregunta"], "¿Qué es un sistema?")
        self.assertEqual(first["respuestas"][0], "Bien la primera.")
        self.assertEqual(first["ideas"], ["Definiste el límite."])
        self.assertEqual(second["pregunta"], "¿Y la equifinalidad?")
        self.assertEqual(second["respuestas"][0], "")

    def test_simulation_feedback_does_not_steal_the_screen_while_browsing(self):
        self.frame._simulation_session = mock.Mock(answer_lang="es", state="waiting_answer")
        self.frame.candidate_listener.is_running = mock.Mock(return_value=True)
        self.frame.candidate_listener.resume = mock.Mock()
        self.frame._apply_simulation_turn(self._simulation_turn("Primera"))
        self.frame._apply_simulation_turn(
            self._simulation_turn("Segunda", feedback="Devolución de la primera.")
        )
        self.frame._history_go(-1)

        self.frame._apply_simulation_turn(
            self._simulation_turn("Tercera", feedback="Devolución de la segunda.")
        )

        self.assertEqual(self.frame.question_label.cget("text"), "Primera")
        self.assertEqual(
            self.frame.reply_boxes[0]._reply_text, "Devolución de la primera."
        )
        self.assertEqual(self.frame.history_counter.cget("text"), "Pregunta 1 de 3")

    def test_simulation_hint_is_kept_in_the_turn_it_belongs_to(self):
        self.frame._simulation_session = mock.Mock(answer_lang="es", state="waiting_answer")
        self.frame.candidate_listener.is_running = mock.Mock(return_value=True)
        self.frame.candidate_listener.resume = mock.Mock()
        self.frame._apply_simulation_turn(self._simulation_turn("¿Qué es un sistema?"))

        self.frame._apply_simulation_hint("Pensá en las partes y sus relaciones.")

        entry = self.frame._qa_history[-1]
        self.assertEqual(entry["pregunta"], "¿Qué es un sistema?")
        self.assertIn("Pensá en las partes", entry["respuestas"][0])

    def test_simulation_keeps_every_student_answer_not_just_the_last(self):
        session = mock.Mock(answer_lang="es", state="waiting_answer")
        session.report.return_value = "Buen desempeño general."
        self.frame._simulation_session = session
        self.frame.candidate_listener.is_running = mock.Mock(return_value=True)
        self.frame.candidate_listener.resume = mock.Mock()
        self.frame.candidate_listener.pause = mock.Mock()
        self.frame.candidate_listener.wait_until_idle = mock.Mock()

        def answer(text):
            """Recorre el mismo camino que el botón «Completé mi respuesta»."""
            self.frame._simulation_answer_parts = [text]
            self.frame._simulation_busy = False
            with mock.patch(
                "presentation.views.interview_frame.threading.Thread"
            ):
                self.frame._submit_drained_simulation_answer()

        self.frame._apply_simulation_turn(
            self._simulation_turn("¿Qué es un sistema?")
        )
        answer("Un conjunto de partes relacionadas.")
        self.frame._apply_simulation_turn(
            self._simulation_turn("¿Y la equifinalidad?", feedback="Correcto.")
        )
        answer("Llegar al mismo fin desde distintos inicios.")

        # La caja del estudiante se vacía en cada turno: si la respuesta no
        # queda en el historial, no queda en ningún lado.
        self.assertEqual(self.frame.candidate_box.get("1.0", "end").strip(), "")
        answers = [e["respuesta_usuario"] for e in self.frame._qa_history]
        self.assertEqual(
            answers,
            [
                "Un conjunto de partes relacionadas.",
                "Llegar al mismo fin desde distintos inicios.",
            ],
        )

        combined = self.frame._combined_transcript()

        self.assertIn("PREGUNTA 1\n¿Qué es un sistema?", combined)
        self.assertIn("Un conjunto de partes relacionadas.", combined)
        self.assertIn("PREGUNTA 2\n¿Y la equifinalidad?", combined)
        self.assertIn("Llegar al mismo fin desde distintos inicios.", combined)
        self.assertIn("DEVOLUCIÓN\nCorrecto.", combined)
        self.assertIn("Buen desempeño general.", combined)

    def test_the_student_answer_stays_in_the_question_it_answered(self):
        session = mock.Mock(answer_lang="es", state="waiting_answer")
        self.frame._simulation_session = session
        self.frame.candidate_listener.is_running = mock.Mock(return_value=True)
        self.frame.candidate_listener.resume = mock.Mock()
        self.frame.candidate_listener.pause = mock.Mock()
        self.frame._apply_simulation_turn(self._simulation_turn("Primera"))
        self.frame._simulation_answer_parts = ["Respuesta a la primera."]
        self.frame._simulation_busy = False

        with mock.patch("presentation.views.interview_frame.threading.Thread"):
            self.frame._submit_drained_simulation_answer()
        self.frame._apply_simulation_turn(
            self._simulation_turn("Segunda", feedback="Devolución de la primera.")
        )

        # Pregunta, respuesta y devolución del mismo turno viajan juntas.
        first = self.frame._qa_history[0]
        self.assertEqual(first["pregunta"], "Primera")
        self.assertEqual(first["respuesta_usuario"], "Respuesta a la primera.")
        self.assertEqual(first["respuestas"][0], "Devolución de la primera.")
        self.assertEqual(self.frame._qa_history[1]["respuesta_usuario"], "")

    def test_reset_clears_the_history_and_hides_the_navigator(self):
        self._ask("Uno", "Respuesta uno.")
        self._ask("Dos", "Respuesta dos.")
        self.frame._history_go(-1)

        self.frame.reset_session()

        self.assertEqual(self.frame._qa_history, [])
        self.assertIsNone(self.frame._history_index)
        self.assertEqual(self.frame.history_bar.winfo_manager(), "")

    def test_answer_loading_indicator_marks_a_new_response(self):
        self.frame._set_answer_loading(True)

        self.assertTrue(self.frame._answer_loading)
        self.assertTrue(bool(self.frame.answer_loading_label.grid_info()))
        self.assertIn("respuesta nueva", self.frame.answer_loading_label.cget("text").lower())
        self.assertEqual(self.frame.reply_boxes[0]._reply_text, "")

        self.frame._apply_assist(mock.Mock(
            pregunta_es="Pregunta", respuestas=["Respuesta nueva", "Detalle nuevo"],
            marcadas=["Respuesta **nueva**", "Detalle nuevo"], ideas_clave=[], partial=False))
        self.assertFalse(self.frame._answer_loading)
        self.assertFalse(bool(self.frame.answer_loading_label.grid_info()))
        box = self.frame.reply_boxes[0]._textbox  # negrita sin asteriscos visibles
        self.assertEqual(box.get("1.0", "end-1c"), "Respuesta nueva")
        self.assertEqual(box.get(*map(str, box.tag_ranges("clave"))), "nueva")

    def test_oral_generation_status_also_replaces_the_previous_answer(self):
        self.frame.status_queue.put("Generando sugerencias...")

        self.frame._drain_queues()

        self.assertTrue(self.frame._answer_loading)
        self.assertEqual(self.frame.reply_boxes[0]._reply_text, "")

    def test_interview_module_does_not_offer_resolver_or_oral_modes(self):
        interview = InterviewFrame(self.root)
        try:
            self.assertEqual(
                list(interview.mode_combo.cget("values")),
                [
                    "Entrevista laboral",
                    "Práctica de idioma",
                    "Conversación general",
                    "Simulacro con IA",
                ],
            )
        finally:
            interview.destroy()

    def test_active_session_can_pause_and_resume_without_stopping(self):
        self.frame.worker.is_running = mock.Mock(return_value=True)
        self.frame.candidate_listener.is_running = mock.Mock(return_value=True)
        self.frame.worker.pause = mock.Mock()
        self.frame.worker.resume = mock.Mock()
        self.frame.candidate_listener.pause = mock.Mock()
        self.frame.candidate_listener.resume = mock.Mock()

        self.frame.toggle_pause()

        self.assertTrue(self.frame._session_paused)
        self.frame.worker.pause.assert_called_once_with()
        self.frame.candidate_listener.pause.assert_called_once_with()
        self.assertIn("Reanudar", self.frame.pause_button.cget("text"))

        self.frame.toggle_pause()

        self.assertFalse(self.frame._session_paused)
        self.frame.worker.resume.assert_called_once_with()
        self.frame.candidate_listener.resume.assert_called_once_with()
        self.assertIn("Pausar", self.frame.pause_button.cget("text"))

    def _indexed_subject(self, profile, subject_id):
        path = resolver_material.index_path(profile, subject_id)
        path.parent.mkdir(exist_ok=True)
        text = "Material de bisección: marcador alfa"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO source VALUES (?, '{}', 'ok', 1, NULL, ?)", (subject_id, len(text)))
            db.execute("INSERT INTO chunk VALUES (1, ?, 1, ?)", (subject_id, text))
        return path

    def test_resolver_restores_only_indexed_default_subjects_and_keeps_notebooklm_idle(self):
        default = resolver_material.DEFAULT_PROFILE
        local_id, other_id = resolver_material.IA_ID, resolver_material.NUMERICAL_ID
        path = self._indexed_subject(default, local_id)
        self._indexed_subject("otro-perfil", other_id)
        legacy = f"notebooklm_selected_id_{default}"
        settings = {legacy: local_id, RESOLVER_SUBJECT_SETTING_KEY: other_id,
                    "notebooklm_profile": "otro-perfil", f"notebooklm_context_{local_id}": "Guía ajena"}
        methods = ("list_profiles", "list_notebooks", "launch_login", "sync_study_context")
        blocked = [self.enterContext(mock.patch.object(notebooklm_service, name)) for name in methods]
        repo = mock.Mock(get_setting=mock.Mock(side_effect=settings.get),
                         set_setting=mock.Mock(side_effect=settings.__setitem__))
        with mock.patch.object(config, "repository", repo):
            frame = InterviewFrame(self.root, fixed_mode="resolver")
            self.addCleanup(frame.destroy)
            self.assertEqual(list(frame._notebook_map), ["Inteligencia Artificial"])
            self.assertEqual(frame.notebook_combo.cget("state"), "readonly")
            self.assertIsNone(frame._active_notebook_id)
            self.assertEqual(frame.start_button.cget("state"), "disabled")
            frame._refresh_profiles()
            frame._refresh_notebooks()
            frame._login_notebooklm()
            frame._sync_notebook()
            frame._on_local_subject_change("Materia remota")
            repo.set_setting.assert_not_called()
            frame._on_local_subject_change("Inteligencia Artificial")
            self.assertEqual(frame.start_button.cget("state"), "normal")
            repo.set_setting.assert_called_once_with(RESOLVER_SUBJECT_SETTING_KEY, local_id)
            reopened = InterviewFrame(self.root, fixed_mode="resolver")
            self.addCleanup(reopened.destroy)
            self.assertEqual(reopened.notebook_combo.get(), "Inteligencia Artificial")
            self.assertEqual(reopened._active_profile, default)
            self.assertEqual(reopened._active_notebook_id, local_id)
            reopened.context_box.delete("1.0", "end")
            reopened.context_box.insert("1.0", "Apunte de muestra")
            with (
                mock.patch("presentation.views.interview_frame.interview_live.is_configured", return_value=True),
                mock.patch.object(reopened.worker, "start") as worker,
                mock.patch.object(reopened.candidate_listener, "start"),
            ):
                reopened.start_session()
            material = worker.call_args.kwargs["interview_context"]
            self.assertEqual(material.index, path)
            self.assertEqual(material.fallback, "Apunte de muestra")
            self.assertEqual(material.written, "Apunte de muestra")
            retrieved = material.retrieve("bisección", 1800)
            self.assertIn("marcador alfa", retrieved)
            self.assertNotIn("Guía ajena", retrieved)
            reopened._on_local_subject_change(None)
            cleared = InterviewFrame(self.root, fixed_mode="resolver")
            self.addCleanup(cleared.destroy)
            self.assertIsNone(cleared._active_notebook_id)
        for call in blocked:
            call.assert_not_called()

    def test_practice_only_requests_catalog_on_first_visit(self):
        with mock.patch.object(PracticeFrame, "_refresh_profiles") as refresh:
            practice = self._practice_frame()
            refresh.assert_not_called()
            practice.open_catalog()
            practice.open_catalog()
            refresh.assert_called_once_with()

    def test_selecting_a_subject_starts_sync_automatically(self):
        practice = self._practice_frame()
        notebook = mock.Mock(id="ads", title="ADS III")
        practice._notebook_map = {"ADS III": notebook}
        practice.use_notebook_var.set(True)

        with (
            mock.patch.object(practice, "_save_notebook_selection"),
            mock.patch.object(practice, "_sync_notebook") as sync,
        ):
            practice._on_notebook_change("ADS III")

        sync.assert_called_once_with()

    def test_cached_subject_enables_start_immediately(self):
        practice = self._practice_frame()
        practice._active_profile = "default"
        notebook = mock.Mock(id="ads", title="ADS III")
        practice._notebook_map = {"ADS III": notebook}
        practice.notebook_var.set("ADS III")
        practice.use_notebook_var.set(True)
        practice._apply_context_source_state()
        # Elegir la materia ya habilita el inicio; el sync sigue detrás.
        self.assertEqual(practice.start_button.cget("state"), "normal")
        with (
            mock.patch.object(
                practice,
                "_load_setting",
                return_value="[NotebookLM · ADS III]\nMaterial guardado.",
            ),
            mock.patch.object(practice, "_save_notebook_selection"),
            mock.patch.object(practice, "_sync_notebook"),
        ):
            practice._on_notebook_change("ADS III")

        self.assertEqual(practice.start_button.cget("state"), "normal")
        self.assertIn("caché", practice.notebook_status.cget("text"))

    def test_written_material_allows_start_while_notebook_syncs(self):
        practice = self._practice_frame()
        practice.use_written_context_var.set(True)
        practice.context_box.delete("1.0", "end")
        practice.context_box.insert("1.0", "Programa completo de ADS III")
        practice.use_notebook_var.set(True)
        practice._active_notebook_context = None

        practice._apply_context_source_state()

        self.assertEqual(practice.start_button.cget("state"), "normal")

if __name__ == "__main__":
    unittest.main()
