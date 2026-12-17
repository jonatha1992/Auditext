"""Tests for the unified Resolver + Práctica oral tab and mode switching."""
from __future__ import annotations

import os
import sqlite3
import tkinter as tk
import unittest
from contextlib import closing
from tempfile import TemporaryDirectory
from unittest import mock

import customtkinter as ctk

import config
from infrastructure.services import notebooklm_service, resolver_material
from presentation.views.interfaz import crear_interfaz
from presentation.views.interview_frame import InterviewFrame
from tools.ia_pilot_ingest import SCHEMA


class UnifiedResolverTabTests(unittest.TestCase):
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

    def _seed_local_subject(self, subject_id: str) -> None:
        path = resolver_material.index_path(resolver_material.DEFAULT_PROFILE, subject_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO source VALUES (?, '{}', 'ok', 1, NULL, 18)", (subject_id,))
            db.execute("INSERT INTO chunk VALUES (1, ?, 1, 'Contenido de prueba')", (subject_id,))

    def test_unified_mode_switching_adapts_ui_material_and_session(self):
        with TemporaryDirectory() as fixture:
            with (
                mock.patch.dict(os.environ, {"AUDITEXT_RESOLVER_INDEX_DIR": fixture}),
                mock.patch.object(config, "repository", None),
            ):
                self._seed_local_subject(resolver_material.IA_ID)
                frame = InterviewFrame(self.root, fixed_mode="resolver")
                self.addCleanup(frame.destroy)
                frame.pack(fill="both", expand=True)
                self.root.update_idletasks()

                self.assertEqual(
                    list(frame.mode_combo.cget("values")),
                    ["Resolver preguntas", "Examen oral (respuestas completas)", "Práctica oral con profesor IA"],
                )
                self.assertEqual(frame.start_button.cget("text"), "Empezar a resolver")
                self.assertEqual(frame.header_subtitle.cget("text"), "")
                self.assertEqual(frame.header_subtitle.winfo_manager(), "")
                self.assertTrue(bool(frame.source_combo.grid_info()))
                self.assertFalse(bool(frame.candidate_box.grid_info()))
                frame._on_local_subject_change("Inteligencia Artificial")
                self.assertEqual(frame._active_notebook_id, resolver_material.IA_ID)

                # Cambiar a Examen oral mantiene FTS local y controles de audio del sistema.
                frame.mode_var.set("Examen oral (respuestas completas)")
                frame._on_mode_change("Examen oral (respuestas completas)")
                self.assertEqual(frame._current_mode, "examen_oral")
                self.assertEqual(frame.start_button.cget("text"), "Empezar a resolver")
                self.assertTrue(bool(frame.source_combo.grid_info()))
                self.assertEqual(frame._active_notebook_id, resolver_material.IA_ID)

                # Cambiar a Práctica oral activa tarjeta NotebookLM diferida y layout académico.
                with mock.patch.object(frame, "_refresh_profiles") as refresh_profiles:
                    frame.mode_var.set("Práctica oral con profesor IA")
                    frame._on_mode_change("Práctica oral con profesor IA")
                    refresh_profiles.assert_called_once_with()

                self.assertEqual(frame._current_mode, "practica_oral")
                self.assertEqual(frame.header_title.cget("text"), "Práctica oral")
                self.assertIn("profesor IA pregunta", frame.header_subtitle.cget("text"))
                self.assertEqual(frame.header_subtitle.winfo_manager(), "pack")
                self.assertLess(
                    frame.pack_slaves().index(frame.header_subtitle),
                    frame.pack_slaves().index(frame.prep),
                )
                self.assertEqual(frame.start_button.cget("text"), "Iniciar práctica oral")
                self.assertFalse(bool(frame.source_combo.grid_info()))
                self.assertTrue(bool(frame.candidate_box.grid_info()))
                self.assertGreaterEqual(int(frame.candidate_box.cget("height")), 140)
                self.assertIn("No lo sé", frame.dont_know_button.cget("text"))
                self.assertIn("DEVOLUCIÓN", frame.reply_titles[0].cget("text"))
                self.assertTrue(hasattr(frame, "profile_combo"))
                self.assertTrue(hasattr(frame, "notebook_login_button"))

                frame._active_notebook_context = "[NotebookLM · IA]\nÁrboles de búsqueda"
                frame.use_notebook_var.set(True)
                with (
                    mock.patch("presentation.views.interview_frame.interview_simulation.is_configured", return_value=True),
                    mock.patch.object(frame, "_start_simulation") as start_sim,
                ):
                    frame.start_session()
                start_sim.assert_called_once()
                self.assertIn("Árboles de búsqueda", start_sim.call_args.args[0])
                self.assertEqual(start_sim.call_args.args[2], "academic")

                # Volver a Resolver restaura la materia local FTS y deja NotebookLM inactivo.
                with mock.patch.object(notebooklm_service, "list_profiles") as list_profiles:
                    frame.mode_var.set("Resolver preguntas")
                    frame._on_mode_change("Resolver preguntas")
                    frame._refresh_profiles()
                    list_profiles.assert_not_called()
                self.assertEqual(frame.header_title.cget("text"), "Resolver preguntas")
                self.assertEqual(frame.header_subtitle.cget("text"), "")
                self.assertEqual(frame.header_subtitle.winfo_manager(), "")
                self.assertEqual(frame.start_button.cget("text"), "Empezar a resolver")
                self.assertTrue(bool(frame.source_combo.grid_info()))
                self.assertFalse(bool(frame.candidate_box.grid_info()))
                self.assertEqual(frame._active_notebook_id, resolver_material.IA_ID)

    def test_main_shell_has_single_unified_resolver_tab(self):
        with TemporaryDirectory() as fixture:
            top = ctk.CTkToplevel(self.root)
            top.withdraw()
            self.addCleanup(top.destroy)
            repo = mock.Mock(get_setting=mock.Mock(return_value=None), get_all=mock.Mock(return_value=[]))
            with (
                mock.patch.dict(os.environ, {"AUDITEXT_RESOLVER_INDEX_DIR": fixture}),
                mock.patch.object(config, "repository", repo),
                mock.patch.object(config, "transcription_service", mock.Mock()),
            ):
                widgets = crear_interfaz(top)
            labels = [btn.cget("text") for btn in widgets["nav_buttons"]]
            self.assertIn("Resolver", labels)
            self.assertNotIn("Práctica oral", labels)
            self.assertEqual(len(labels), 8)

    def test_interview_mode_keeps_header_subtitle_packed(self):
        with TemporaryDirectory() as fixture:
            with (
                mock.patch.dict(os.environ, {"AUDITEXT_RESOLVER_INDEX_DIR": fixture}),
                mock.patch.object(config, "repository", None),
            ):
                frame = InterviewFrame(self.root)
                self.addCleanup(frame.destroy)
                frame.pack(fill="both", expand=True)
                frame.update_idletasks()
                self.assertIn("entrevistador", frame.header_subtitle.cget("text"))
                self.assertEqual(frame.header_subtitle.winfo_manager(), "pack")
