"""Inserta texto con palabras clave en negrita en un CTkTextbox."""

from __future__ import annotations

from infrastructure.services.keyword_marks import segments

KEYWORD_TAG = "clave"


def insert_marked(box, text: str) -> None:
    """Escribe ``text`` en ``box`` (ya habilitado) con las claves en negrita.

    El tag usa la familia y el tamaño de la caja, así que el color es el mismo.
    ``CTkTextbox.tag_config`` rechaza ``font``; se configura el Text interno con
    la fuente ya escalada.
    """
    family, size = box.cget("font")[:2]
    box._textbox.tag_configure(
        KEYWORD_TAG, font=box._apply_font_scaling((family, size, "bold"))
    )
    for chunk, bold in segments(text):
        box.insert("end-1c", chunk, KEYWORD_TAG if bold else ())

