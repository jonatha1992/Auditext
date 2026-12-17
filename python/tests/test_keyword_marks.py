"""Palabras clave en negrita: parser de marcas y tag en el textbox."""

import tkinter as tk
import unittest

import customtkinter as ctk

from infrastructure.services import interview_live
from infrastructure.services.keyword_marks import MAX_KEYWORDS, plain, segments
from presentation.views.keyword_text import KEYWORD_TAG, insert_marked


class SegmentsTests(unittest.TestCase):
    def test_closed_marks_become_bold_segments(self):
        self.assertEqual(
            segments("El **dominio** manda y la **capa** sigue"),
            [("El ", False), ("dominio", True), (" manda y la ", False),
             ("capa", True), (" sigue", False)],
        )

    def test_open_mark_while_streaming_shows_no_asterisks(self):
        self.assertEqual(
            segments("El **dominio** y la **cap"),
            [("El ", False), ("dominio", True), (" y la cap", False)],
        )
        self.assertEqual(segments("hola *"), [("hola ", False)])

    def test_text_without_marks_is_untouched(self):
        self.assertEqual(segments("sin marcas"), [("sin marcas", False)])
        self.assertEqual(segments(""), [])

    def test_only_first_three_keywords_are_bold(self):
        text = " ".join(f"**k{i}**" for i in range(5))
        bold = [t for t, b in segments(text) if b]
        self.assertEqual(bold, [f"k{i}" for i in range(MAX_KEYWORDS)])
        self.assertNotIn("*", "".join(t for t, _ in segments(text)))

    def test_plain_drops_every_asterisk(self):
        self.assertEqual(plain("a **b** c **d"), "a b c d")


class ParseAssistTests(unittest.TestCase):
    def test_plain_answers_and_marked_answers_diverge_only_in_asterisks(self):
        assist = interview_live.parse_assist_lines(
            "R: Uso **inyección** de dependencias\nA: Permite **testear** mejor\n"
            "P: ¿Qué es **DI**?\nI: **solid**; acoplamiento"
        )
        self.assertEqual(
            assist.respuestas,
            ["Uso inyección de dependencias", "Permite testear mejor"],
        )
        self.assertEqual(
            assist.marcadas,
            ["Uso **inyección** de dependencias", "Permite **testear** mejor"],
        )
        self.assertEqual(assist.pregunta_es, "¿Qué es DI?")
        self.assertEqual(assist.ideas_clave, ["solid", "acoplamiento"])

    def test_open_mark_in_partial_keeps_spoken_text_clean(self):
        assist = interview_live.parse_assist_lines(
            "R: Uso **inyección de dep", partial=True
        )
        self.assertEqual(assist.respuestas, ["Uso inyección de dep"])
        self.assertNotIn("*", "".join(t for t, _ in segments(assist.marcadas[0])))

    def test_answer_without_marks_has_equal_variants(self):
        assist = interview_live.parse_assist_lines("R: Respuesta simple")
        self.assertEqual(assist.respuestas, assist.marcadas)

    def test_json_fallback_strips_asterisks(self):
        assist = interview_live.parse_assist(
            '{"pregunta_es":"Hola","respuestas":["Hi **there**"]}'
        )
        self.assertEqual(assist.respuestas, ["Hi there"])


class InsertMarkedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = ctk.CTk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk is not available: {exc}")
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.box = ctk.CTkTextbox(self.root, font=("Segoe UI", 16), text_color="#abcdef")
        self.addCleanup(self.box.destroy)

    def test_keywords_get_a_bold_tag_with_the_box_family_and_no_new_color(self):
        insert_marked(self.box, "Uso **inyección** y **capas** hoy **cerr")
        text = self.box.get("1.0", "end-1c")
        self.assertEqual(text, "Uso inyección y capas hoy cerr")
        inner = self.box._textbox
        ranges = inner.tag_ranges(KEYWORD_TAG)
        tagged = [
            inner.get(str(ranges[i]), str(ranges[i + 1]))
            for i in range(0, len(ranges), 2)
        ]
        self.assertEqual(tagged, ["inyección", "capas"])
        font = inner.tag_cget(KEYWORD_TAG, "font")
        self.assertIn("bold", str(font))
        self.assertIn("Segoe UI", str(font))
        self.assertEqual(inner.tag_cget(KEYWORD_TAG, "foreground"), "")


if __name__ == "__main__":
    unittest.main()
